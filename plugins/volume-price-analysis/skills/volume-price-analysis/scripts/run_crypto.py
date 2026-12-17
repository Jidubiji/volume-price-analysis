#!/usr/bin/env python3
"""Binance SPOT 24/7 BTCUSDT/ETHUSDT VPR analysis + position decision.

Usage: python run_crypto.py BTCUSDT --risk-budget-pct 0.5
Public Binance REST is used only when reachable in the user's runtime.
The data is single-venue spot market data, never a consolidated crypto tape.
"""
from __future__ import annotations
import argparse
import json
import sys
import time
from datetime import datetime, timezone, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import numpy as np
import pandas as pd
from vpr_engine import indicators, trend30, signals, _stall, _num
from trade_policy import recommend
from market_regime import classify_market

API='https://api.binance.com/api/v3/klines'
VERSION='1.3.0'
VALID={'BTCUSDT','ETHUSDT','SOLUSDT'}


def fetch_klines(symbol,interval,start_ms,end_ms):
    if symbol not in VALID:raise ValueError(f'unsupported spot symbol {symbol}; supported {sorted(VALID)}')
    out=[];cursor=start_ms
    while cursor<=end_ms:
        url=API+'?'+urlencode({'symbol':symbol,'interval':interval,'startTime':cursor,'endTime':end_ms,'limit':1000})
        req=Request(url,headers={'User-Agent':'vpr-analysis/1.2 research-client'})
        try:
            with urlopen(req,timeout=15) as resp: data=json.load(resp)
        except (HTTPError,URLError,TimeoutError) as exc:raise RuntimeError(f'Binance REST unavailable; cannot claim live crypto analysis: {exc}') from exc
        if not isinstance(data,list):raise RuntimeError('Binance API returned non-array, likely rate-limit/auth error')
        if not data:break
        out.extend(data)
        next_cursor=int(data[-1][0])+1
        if next_cursor<=cursor:raise RuntimeError('non-increasing pagination')
        cursor=next_cursor
        if len(data)<1000:break
        time.sleep(.03)
    return out


def parse_klines(rows,now_ms,expected_minutes):
    valid=[]
    for r in rows:
        if len(r)<8:raise ValueError('truncated Binance kline')
        start,finish=int(r[0]),int(r[6])
        if finish>now_ms:continue
        op,hi,lo,cl,vol=map(float,(r[1],r[2],r[3],r[4],r[5]))
        quote=float(r[7]); vwap=quote/vol if vol>0 else np.nan
        if not (0<lo<=min(op,cl)<=max(op,cl)<=hi and vol>=0):raise ValueError('bad OHLCV')
        valid.append((pd.Timestamp(start,unit='ms',tz='UTC'),op,hi,lo,cl,vol,vwap))
    if not valid:raise ValueError('no completed Binance klines')
    df=pd.DataFrame(valid,columns=['timestamp','open','high','low','close','volume','vwap']).set_index('timestamp').sort_index()
    if df.index.has_duplicates:raise ValueError('duplicate Binance bars')
    # Since BTC spot trades 24/7, do not ignore missing scheduled bars.
    delta=np.diff(df.index.asi8)/1e9/60
    missing=int(np.round(np.maximum(0,delta/expected_minutes-1).sum()))
    if missing>0:raise ValueError(f'missing {missing} crypto {expected_minutes}-minute bars: DATA_INVALID')
    return df


def crypto_5m_indicators(x):
    z=indicators(x,intraday=False)
    # Crypto 24x7 uses UTC-day anchored VWAP, NOT NYSE session VWAP.
    date=pd.Series(z.index.date,index=z.index)
    num=(z.vwap*z.volume).groupby(date).cumsum()
    den=z.volume.groupby(date).cumsum().replace(0,np.nan)
    z['session_vwap']=num/den
    slot=z.index.strftime('%H:%M')
    med=z.volume.groupby(slot).transform(lambda s:s.shift(1).rolling(20,min_periods=15).median())
    z['rvol']=z.volume/med.replace(0,np.nan)
    return z


def trend4_at_5m(x5,x4):
    idx=x4.index+pd.Timedelta(hours=4)
    slope=x4.ema20-x4.ema20.shift(3)
    basis=np.where((x4.ema20>x4.ema60)&(slope>0)&(x4.close>x4.ema20),'UP',
          np.where((x4.ema20<x4.ema60)&(slope<0)&(x4.close<x4.ema20),'DOWN','NEUTRAL'))
    s=pd.Series(basis,index=idx)
    s.iloc[:63]='UNKNOWN'
    return s.reindex(x5.index+pd.Timedelta(minutes=5),method='ffill').fillna('UNKNOWN').set_axis(x5.index)


def validate_crypto_cross(minute5,hour4,day):
    """Compare closing prices for completed overlapping native Binance intervals.
    Prevent mixing different exchanges, adjusted histories, or unrelated synthetic samples.
    """
    for start,row in hour4.tail(10).iterrows():
        end=start+pd.Timedelta(hours=4)
        if minute5.index.min()>start or minute5.index.max()<end-pd.Timedelta(minutes=5):continue
        subset=minute5.loc[(minute5.index>=start)&(minute5.index<end)]
        if len(subset)!=48:continue
        if abs(subset.close.iloc[-1]-row.close)/max(row.close,1e-9)>.001:
            raise ValueError(f'5m/4h Binance spot close disagreement at {start}: DATA_INVALID')
    for start,row in day.tail(5).iterrows():
        end=start+pd.Timedelta(days=1)
        if minute5.index.min()>start or minute5.index.max()<end-pd.Timedelta(minutes=5):continue
        subset=minute5.loc[(minute5.index>=start)&(minute5.index<end)]
        if len(subset)!=288:continue
        if abs(subset.close.iloc[-1]-row.close)/max(row.close,1e-9)>.001:
            raise ValueError(f'5m/1d Binance spot close disagreement at {start}: DATA_INVALID')


def analyze_crypto(symbol,minute5,hour4,day,*,planned_max_weight_pct=None,current_weight_pct=None,
                   risk_budget_pct=.5,execution_slippage_pct=.25):
    if len(minute5)<15*288 or len(hour4)<70 or len(day)<70:
        return {'status':'DATA_PARTIAL','symbol':symbol,'reason':'5m needs >=15 24h sessions; 4h needs >=70 bars; 1d needs >=70'}
    validate_crypto_cross(minute5,hour4,day)
    x=crypto_5m_indicators(minute5)
    h=indicators(hour4,intraday=False)
    d=indicators(day,intraday=False)
    trend=trend30(h)
    recent=signals(x,trend4_at_5m(x,h),lookback=30)
    recent=sorted(recent,key=lambda e:e.get('confirm_index') or e['index'],reverse=True)
    main=recent[0] if recent else None
    if main and main['code'] in ('R1','R3'): state='T4 向下反转确认（仅5分钟）' if main['status']=='confirmed' else 'T3 向下反转观察'
    elif main and main['code'] in ('R2','R4'):state='T8 向上反转确认（仅5分钟）' if main['status']=='confirmed' else 'T7 向上反转观察'
    elif trend=='UP':state='T2 上涨衰竭' if _stall(x,'UP') else 'T1 上涨延续（4小时趋势结构）'
    elif trend=='DOWN':state='T6 下跌衰竭' if _stall(x,'DOWN') else 'T5 下跌延续（4小时趋势结构）'
    else:state='T9 震荡/方向不明'
    for e in recent:
        e.pop('index',None);e.pop('confirm_index',None)
    last=d.iloc[-1]; hl=h.iloc[-1]; ml=x.iloc[-1]
    if last.close<last.ema50 and d.ema20.iloc[-1]<d.ema20.iloc[-4]: daily_state='日线下行结构保留'
    elif last.close>last.ema50 and d.ema20.iloc[-1]>d.ema20.iloc[-4]:daily_state='日线上行结构保留'
    else:daily_state='日线中性或整理'
    result={'version':VERSION,'asset_class':'CRYPTO_SPOT','ticker':symbol,'status':'OK',
            'data_provider':'Binance SPOT, single exchange, 24/7 UTC',
            'data_as_of_utc':(minute5.index[-1]+pd.Timedelta(minutes=5)).isoformat(),
            'last_price':_num(ml.close),'data_quality':{'five_minute_bars':len(x),'four_hour_bars':len(h),'daily_bars':len(d),
                 'rvol_basis':'previous 20 UTC days, same 5m slot; min 15',
                 'vwap_basis':'Binance spot UTC-day anchored volume-weighted price, not global BTC VWAP'},
            'timeframe_5m':{'state':state,'latest':{'close':_num(ml.close),'rvol':_num(ml.rvol),
                  'atr20':_num(ml.atr20),'clv':_num(ml.clv),'session_vwap':_num(ml.session_vwap)},
                  'new_or_recent_events':recent[:12]},
            'timeframe_4h':{'trend':trend,'state':{'UP':'4小时上涨趋势','DOWN':'4小时下跌趋势','NEUTRAL':'4小时震荡','UNKNOWN':'未知'}[trend],
                 'close':_num(hl.close),'ema20':_num(hl.ema20),'ema60':_num(hl.ema60),'atr20':_num(hl.atr20),
                 'prior_6_high':_num(h.high.iloc[-7:-1].max()),'prior_6_low':_num(h.low.iloc[-7:-1].min())},
            'timeframe_daily':{'state':daily_state,'close':_num(last.close),'ema20':_num(last.ema20),'ema50':_num(last.ema50),
                 'atr20':_num(last.atr20),'last_date':str(d.index[-1].date())},
            'levels':{'prior_20_day_low':_num(day.low.iloc[-20:].min()),'prior_20_day_high':_num(day.high.iloc[-20:].max())},
            'interpretation':'5分钟仅用于战术，不得取代4小时/日线；BTC现货成交量仅为Binance单交易所，且无股票开盘收盘概念'}
    if pd.isna(ml.rvol):
        result['status']='DATA_PARTIAL'
        result['missing_metrics']=['RVOL requires 15+ same UTC time slots']
    result['market_regime']={'daily':classify_market(day,timeframe='daily'),
        '4h':classify_market(hour4,timeframe='4h',window=18),
        '5m':classify_market(minute5,timeframe='5m',window=24)}
    result['trade_plan']=recommend(result,planned_max_weight_pct=planned_max_weight_pct,
        current_weight_pct=current_weight_pct,risk_budget_pct=risk_budget_pct,
        execution_slippage_pct=execution_slippage_pct)
    return result


def main(argv=None):
    ap=argparse.ArgumentParser(description='Binance spot 24/7 VPR trend & risk-based position plan')
    ap.add_argument('symbol',choices=sorted(VALID))
    ap.add_argument('--as-of',help='ISO timestamp with timezone, default current UTC')
    ap.add_argument('--planned-max-weight-pct',type=float,default=None)
    ap.add_argument('--current-weight-pct',type=float,default=None)
    ap.add_argument('--risk-budget-pct',type=float,default=.5)
    ap.add_argument('--slippage-pct',type=float,default=.25)
    ap.add_argument('--output')
    args=ap.parse_args(argv)
    try:
        now=pd.Timestamp(args.as_of) if args.as_of else pd.Timestamp(datetime.now(timezone.utc))
        if now.tzinfo is None:raise ValueError('as_of must have a timezone')
        end=int(now.timestamp()*1000)
        start5=end-28*86400000
        start4=end-65*86400000
        startd=end-190*86400000
        f=parse_klines(fetch_klines(args.symbol,'5m',start5,end),end,5)
        h=parse_klines(fetch_klines(args.symbol,'4h',start4,end),end,240)
        d=parse_klines(fetch_klines(args.symbol,'1d',startd,end),end,1440)
        # 24/7 market: no exchange holiday excuses for stale bars.
        if end - int((f.index[-1]+pd.Timedelta(minutes=5)).timestamp()*1000) > 20*60*1000:
            raise ValueError('STALE_DATA: last completed 5-minute crypto bar is over 20 minutes old')
        if end - int((h.index[-1]+pd.Timedelta(hours=4)).timestamp()*1000) > 8*60*60*1000:
            raise ValueError('STALE_DATA: last completed 4h bar is over 8h old')
        if end - int((d.index[-1]+pd.Timedelta(days=1)).timestamp()*1000) > 48*60*60*1000:
            raise ValueError('STALE_DATA: last completed daily bar is over 48h old')
        answer=analyze_crypto(args.symbol,f,h,d,planned_max_weight_pct=args.planned_max_weight_pct,
             current_weight_pct=args.current_weight_pct,risk_budget_pct=args.risk_budget_pct,
             execution_slippage_pct=args.slippage_pct)
    except (ValueError,RuntimeError) as exc:answer={'status':'DATA_INVALID','ticker':args.symbol,'error':str(exc)}
    encoded=json.dumps(answer,indent=2,ensure_ascii=False)
    if args.output:
        from pathlib import Path
        Path(args.output).write_text(encoded,encoding='utf-8')
    print(encoded)
    return 0 if answer.get('status')=='OK' else 2

if __name__=='__main__':sys.exit(main())
