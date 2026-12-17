#!/usr/bin/env python3
"""One-command, no CSV workflow: MASSIVE_API_KEY=... python run_ticker.py INTC."""
import argparse
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import pandas as pd
from fetch_massive import fetch_aggregates,MarketDataError
from vpr_engine import load_intraday,load_daily,analyze,VERSION
from trade_policy import recommend


def analyze_ticker(ticker,as_of=None,fetcher=fetch_aggregates):
    cutoff=pd.Timestamp(as_of) if as_of is not None else pd.Timestamp(datetime.now(timezone.utc))
    if cutoff.tzinfo is None:raise ValueError('as_of must include a time zone')
    ny=cutoff.tz_convert(ZoneInfo('America/New_York'))
    raws=fetcher(ticker,ny.date())
    with tempfile.TemporaryDirectory(prefix='vpr_') as d:
        five=Path(d,'five.json');five.write_text(json.dumps(raws['intraday']),encoding='utf-8')
        daily=Path(d,'daily.json');daily.write_text(json.dumps(raws['daily']),encoding='utf-8')
        intraday=load_intraday(five,cutoff)
        day=load_daily(daily,cutoff)
        result=analyze(ticker,intraday,day)
    result['data_provider']=raws['provider']
    result['data_adjusted']=raws['adjusted']
    result['requested_as_of_et']=ny.isoformat()
    if 'data_as_of_ny' in result:
        last=pd.Timestamp(result['data_as_of_ny'])
        lag=(ny-last).total_seconds()/60 - 5
        result['last_bar_lag_minutes_approx']=round(max(0,lag),2)
        # If during NY regular session, a lag > 30 minutes cannot honestly be labeled live.
        in_regular=ny.weekday()<5 and (ny.hour*60+ny.minute)>=570 and (ny.hour*60+ny.minute)<960
        if in_regular and lag>30:
            result.setdefault('missing_metrics',[]).append('DELAYED_DATA: 5-minute bars more than 30m behind current NY regular session')
            result['live_status']='DELAYED_NOT_LIVE'
        elif lag>5*24*60:
            result.setdefault('missing_metrics',[]).append('STALE_DATA: latest bar older than 5 calendar days; check entitlement and holidays')
            result['live_status']='STALE'
        else:
            result['live_status']='HISTORICAL_OR_RECENT_UNVERIFIED'
    return result


def main(argv=None):
    p=argparse.ArgumentParser(description='Automatic Massive to deterministic VPR stock analysis')
    p.add_argument('ticker',help='US stock or ETF symbol, e.g. INTC')
    p.add_argument('--as-of',help='ISO datetime with explicit UTC offset')
    p.add_argument('--planned-max-weight-pct',type=float,help='Full intended allocation as percent of total portfolio')
    p.add_argument('--current-weight-pct',type=float,help='Actual holding as percent of total portfolio')
    p.add_argument('--risk-budget-pct',type=float,default=.5,help='Portfolio risk budget percent (default .5)')
    p.add_argument('--slippage-pct',type=float,default=.25,help='Estimated execution slippage percent')
    p.add_argument('--output',help='Save analysis JSON to file')
    args=p.parse_args(argv)
    try:
        result=analyze_ticker(args.ticker,args.as_of)
        if result.get('trade_plan') is not None:
            result['trade_plan']=recommend(result,planned_max_weight_pct=args.planned_max_weight_pct,
               current_weight_pct=args.current_weight_pct,risk_budget_pct=args.risk_budget_pct,
               execution_slippage_pct=args.slippage_pct)
    except (MarketDataError,ValueError,KeyError) as exc:
        result={'ticker':args.ticker.upper(),'version':VERSION,'status':'DATA_INVALID','error':str(exc)}
    answer=json.dumps(result,ensure_ascii=False,indent=2)
    if args.output:
        Path(args.output).write_text(answer,encoding='utf-8')
    print(answer)
    return 0 if result.get('status') not in ('DATA_INVALID','DATA_PARTIAL') else 2

if __name__=='__main__':sys.exit(main())
