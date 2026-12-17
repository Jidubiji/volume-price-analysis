"""VPR V1.3 deterministic market environment classification.

Separate regime (bull/bear/range) from localized trend events and conditional
portfolio actions. Uses only fully completed OHLC bars. Raw OHLC are required;
ADX and normalized trends are not a confidence probability or a backtest.
"""
from __future__ import annotations
import math
import numpy as np
import pandas as pd

VERSION='1.3.0'

def _n(x):
    try:
        n=float(x)
        return round(n,6) if math.isfinite(n) else None
    except (ValueError,TypeError):
        return None


def adx14(df):
    """Wilder-style ADX14 with exponential Wilder smoothing; no future bars.

    The smoothing warm-up is excluded from market decisions by requiring 70 bars.
    """
    high=df['high'].astype(float);low=df['low'].astype(float);close=df['close'].astype(float)
    up=high.diff(); down=-low.diff()
    p_dm=pd.Series(np.where((up>down)&(up>0),up,0),index=df.index).astype(float)
    m_dm=pd.Series(np.where((down>up)&(down>0),down,0),index=df.index).astype(float)
    prev=close.shift(1)
    tr=pd.concat([high-low,(high-prev).abs(),(low-prev).abs()],axis=1).max(axis=1)
    smooth_tr=tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean().replace(0,np.nan)
    p_di=100*p_dm.ewm(alpha=1/14,adjust=False,min_periods=14).mean()/smooth_tr
    m_di=100*m_dm.ewm(alpha=1/14,adjust=False,min_periods=14).mean()/smooth_tr
    denom=p_di+m_di
    dx=100*(p_di-m_di).abs()/denom.replace(0,np.nan)
    dx=dx.mask((denom==0)&smooth_tr.notna(),0.0)
    return dx.ewm(alpha=1/14,adjust=False,min_periods=14).mean()


def classify_market(df, *, timeframe='daily', window=20):
    """Determine a single exhaustive regime LONG, SHORT, RANGE or DATA_PARTIAL.

    LONG/SHORT refer to MARKET DIRECTION, never authorization to short a spot asset.
    Ties or insufficient trend strength become RANGE; all levels are pre-signal.
    No future candle data is referenced. Caller supplies ONLY completed candles.
    """
    out={'timeframe':timeframe,'method':'ADX14 + EMA20/60 slope + ATR20 normalized spread/price',
         'thresholds_unvalidated':True}
    if df is None or len(df)<70:
        return {**out,'regime':'DATA_PARTIAL','label':'数据不足','reason':'至少70根已完成K线','range':None}
    if not set(['open','high','low','close']).issubset(df.columns):
        return {**out,'regime':'DATA_PARTIAL','label':'数据不足','reason':'OHLC字段缺失','range':None}
    if not df.index.is_monotonic_increasing or df.index.has_duplicates:
        return {**out,'regime':'DATA_INVALID','label':'数据异常','reason':'时间戳无序或重复','range':None}
    c=df.close.astype(float); h=df.high.astype(float); l=df.low.astype(float)
    # Parameters frozen for V1.3; prior history available at each calculation point.
    e20=c.ewm(span=20,adjust=False).mean()
    e60=c.ewm(span=60,adjust=False).mean()
    prev=c.shift(1)
    tr=pd.concat([h-l,(h-prev).abs(),(l-prev).abs()],axis=1).max(axis=1)
    atr=tr.rolling(20,min_periods=20).mean().iloc[-1]
    adx=adx14(df).iloc[-1]
    price=float(c.iloc[-1]);em20=float(e20.iloc[-1]);em60=float(e60.iloc[-1]);
    if not np.isfinite(atr) or atr<=0 or not np.isfinite(adx) or any(not np.isfinite(z) for z in (price,em20,em60)):
        return {**out,'regime':'DATA_PARTIAL','label':'数据不足','reason':'ATR/ADX或价格不可用','range':None}
    slope=(em20-float(e20.iloc[-4]))/atr
    spread=(em20-em60)/atr
    price_vs=(price-em20)/atr
    # Require more than an EMA crossover: actual directional movement (ADX),
    # a meaningful EMA spread/slope, and price not deeply against the fast trend.
    long_ = adx>=20 and spread>=.25 and slope>=.08 and price_vs>=-.25
    short = adx>=20 and spread<=-.25 and slope<=-.08 and price_vs<=.25
    regime='LONG' if long_ else 'SHORT' if short else 'RANGE'
    label={'LONG':'多头行情','SHORT':'空头行情','RANGE':'震荡行情'}[regime]
    strength='强' if adx>=25 else ('中' if adx>=20 else '弱')
    bias='偏多' if spread>.25 and slope>0 else '偏空' if spread<-.25 and slope<0 else '中性'
    # Prior completed bars only: exclude the last bar for breakout/invalidations.
    prior=df.iloc[-(window+1):-1]
    lo=float(prior.low.min());hi=float(prior.high.max())
    width=hi-lo
    position=(price-lo)/width if width>0 else None
    location=('下沿附近' if position is not None and position<=.2 else
              '上沿附近' if position is not None and position>=.8 else '区间中部')
    out.update({'regime':regime,'label':label,'strength':strength,'bias':bias,'adx14':_n(adx),
                'ema20':_n(em20),'ema60':_n(em60),'atr20':_n(atr),
                'ema_spread_atr':_n(spread),'ema20_slope_3_atr':_n(slope),
                'close_vs_ema20_atr':_n(price_vs),
                'close':_n(price),
                'range':{'lookback_bars':window,'prior_high':_n(hi),'prior_low':_n(lo),
                         'range_position':_n(position),'location':location,
                         'up_break_trigger':_n(hi+.15*atr),'down_break_trigger':_n(lo-.15*atr)},
                'interpretation':('多头环境，但仅代表本周期趋势方向' if regime=='LONG' else
                                  '空头环境，但现货交易不等于可以做空' if regime=='SHORT' else
                                  '缺乏足够同向趋势证据；可能处于横盘或趋势转换期')})
    return out
