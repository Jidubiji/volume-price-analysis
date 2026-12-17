#!/usr/bin/env python3
"""Massive US-equity aggregate adapter for VPR.

Uses an API key from the process environment. No keys stored in files or logs.
Only https://api.massive.com is trusted for next_url pagination.
"""
from __future__ import annotations
import json
import os
import re
import time
from datetime import date, timedelta
from urllib.parse import urlencode, urlparse, urlunparse
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

BASE = 'https://api.massive.com'
SYMBOL = re.compile(r'^[A-Z][A-Z0-9.\-]{0,11}$')

class MarketDataError(RuntimeError):
    pass


def _request_json(url, api_key, opener=urlopen, attempts=3):
    p=urlparse(url)
    if p.scheme!='https' or p.hostname not in ('api.massive.com',) or p.port is not None:
        raise MarketDataError('Untrusted aggregate pagination URL')
    req=Request(url, headers={'Authorization':f'Bearer {api_key}', 'Accept':'application/json','User-Agent':'vpr-volume-price-analysis/1.1'})
    for attempt in range(attempts):
        try:
            with opener(req,timeout=25) as response:
                data=json.load(response)
            if not isinstance(data,dict): raise MarketDataError('Unexpected response schema')
            if data.get('status') in ('ERROR','NOT_AUTHORIZED') or data.get('error'):
                raise MarketDataError(f"Massive API rejected request: {data.get('status')}; {data.get('error') or data.get('message')}")
            return data
        except HTTPError as exc:
            if exc.code in (429,500,502,503,504) and attempt < attempts-1:
                delay=min(10, 2**attempt)
                try: delay=min(10,max(1,float(exc.headers.get('Retry-After',delay))))
                except (ValueError,TypeError):pass
                time.sleep(delay)
                continue
            status={401:'API key missing or invalid',403:'No entitlement for requested historical data',429:'API quota exceeded'}.get(exc.code,f'HTTP {exc.code}')
            raise MarketDataError(f'Massive market data error: {status}') from None
        except (URLError,TimeoutError) as exc:
            if attempt<attempts-1:
                time.sleep(1+attempt);continue
            raise MarketDataError(f'Massive connection failed: {type(exc).__name__}') from None
    raise MarketDataError('Massive API failed')


def _iter_window(ticker, unit, start, end, api_key, opener=urlopen):
    from urllib.parse import quote
    url=(f'{BASE}/v2/aggs/ticker/{quote(ticker,safe="")}/range/'
         f'{5 if unit=="minute" else 1}/{unit}/{start.isoformat()}/{end.isoformat()}?'
         +urlencode({'adjusted':'true','sort':'asc','limit':'50000'}))
    pages=0
    while url:
        pages+=1
        if pages>30: raise MarketDataError('Unexpected excessive pagination; stop instead of truncating')
        obj=_request_json(url,api_key,opener=opener)
        result=obj.get('results',[])
        if not isinstance(result,list):raise MarketDataError('Invalid results[] array')
        for bar in result:
            if not isinstance(bar,dict) or not {'t','o','h','l','c','v'}.issubset(bar):
                raise MarketDataError('Incomplete aggregate bar')
            yield bar
        url=obj.get('next_url')


def fetch_aggregates(ticker:str, asof:date, api_key:str|None=None, *, opener=urlopen, days_intraday=56, days_daily=240):
    ticker=ticker.strip().upper()
    if not SYMBOL.fullmatch(ticker):raise MarketDataError('Invalid US-equity ticker symbol')
    api_key=api_key or os.environ.get('MASSIVE_API_KEY') or os.environ.get('POLYGON_API_KEY')
    if not api_key:raise MarketDataError('MASSIVE_API_KEY is not configured; never paste API credentials into chat')
    if days_intraday<35 or days_daily<130:raise MarketDataError('Insufficient requested historical lookback')
    start=asof-timedelta(days=days_intraday)
    minute={}
    cursor=start
    while cursor<=asof:
        finish=min(asof,cursor+timedelta(days=13))
        for bar in _iter_window(ticker,'minute',cursor,finish,api_key,opener):
            if bar['t'] in minute and minute[bar['t']]!=bar:
                raise MarketDataError('Contradictory duplicate 5-minute bars')
            minute[bar['t']]=bar
        cursor=finish+timedelta(days=1)
    day={}
    for bar in _iter_window(ticker,'day',asof-timedelta(days=days_daily),asof,api_key,opener):
        if bar['t'] in day and day[bar['t']]!=bar:
            raise MarketDataError('Contradictory duplicate daily bars')
        day[bar['t']]=bar
    if not minute or not day:raise MarketDataError('No eligible price bars returned for symbol or entitlement')
    return {'ticker':ticker,'provider':'Massive REST','adjusted':True,
            'intraday':{'results':[minute[k] for k in sorted(minute)]},
            'daily':{'results':[day[k] for k in sorted(day)]}}
