#!/usr/bin/env python3
"""VPR V1.0: reproducible OHLCV multi-timeframe trend diagnostics.

CSV inputs: intraday: timestamp,open,high,low,close,volume,vwap
            daily: date,open,high,low,close,volume
Timezone of intraday timestamp must be explicit UTC offset/Z, or Unix milliseconds.
All alerts refer to COMPLETED bars; outputs are not forecasts or win probabilities.
Dependencies: pandas>=2.0, numpy>=1.24.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

NY = ZoneInfo("America/New_York")
VERSION = "1.3.0"
OHLCV = ["open", "high", "low", "close", "volume"]


def _num(x):
    if x is None or pd.isna(x) or not np.isfinite(float(x)):
        return None
    return round(float(x), 5)


def load_intraday(path, as_of=None):
    raw = _read_csv_or_massive_json(path)
    if "timestamp" not in raw and "t" in raw:
        raw = raw.rename(columns={"t": "timestamp"})
    raw = raw.rename(columns={"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume", "vw": "vwap"})
    needed = ["timestamp", *OHLCV]
    if not set(needed).issubset(raw.columns):
        raise ValueError(f"intraday missing columns {sorted(set(needed)-set(raw.columns))}")
    if pd.api.types.is_numeric_dtype(raw.timestamp):
        ts = pd.to_datetime(raw.timestamp, unit="ms", utc=True, errors="coerce")
    else:
        # Explicit timezone is mandatory; treating an unzoned timestamp as UTC is unsafe.
        if raw.timestamp.astype(str).str.match(r"^\d{4}-\d\d-\d\d[T ]\d\d:\d\d").any():
            if not raw.timestamp.astype(str).str.contains(r"(?:Z|[+\-]\d\d:\d\d)$", regex=True).all():
                raise ValueError("intraday timestamps must carry Z or numeric UTC offsets")
        ts = pd.to_datetime(raw.timestamp, utc=True, errors="coerce")
    if ts.isna().any():
        raise ValueError("unparseable intraday timestamp")
    raw = raw.assign(timestamp=ts.dt.tz_convert(NY)).set_index("timestamp").sort_index()
    if raw.index.has_duplicates:
        raise ValueError("duplicate intraday timestamps; do not silently overwrite bars")
    _validate_prices(raw)
    if "vwap" in raw:
        raw["vwap"] = pd.to_numeric(raw["vwap"], errors="coerce")
    localtime = raw.index.hour*60 + raw.index.minute
    raw = raw.loc[(localtime >= 570) & (localtime < 960) & (raw.index.dayofweek < 5)]
    if as_of is None:
        as_of = datetime.now(timezone.utc)
    cutoff = pd.Timestamp(as_of)
    if cutoff.tz is None:
        raise ValueError("as_of must be timezone-aware")
    # Timestamps are bar open times; no look-ahead via currently forming bars.
    raw = raw.loc[(raw.index + pd.Timedelta(minutes=5)) <= cutoff.tz_convert(NY)]
    if raw.empty:
        raise ValueError("no completed regular-session 5-minute bars")
    return raw


def load_daily(path, as_of=None):
    raw = _read_csv_or_massive_json(path)
    raw = raw.rename(columns={"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume", "t": "date"})
    if "date" not in raw and "timestamp" in raw:
        raw = raw.rename(columns={"timestamp": "date"})
    needed = ["date", *OHLCV]
    if not set(needed).issubset(raw.columns):
        raise ValueError(f"daily missing columns {sorted(set(needed)-set(raw.columns))}")
    if pd.api.types.is_numeric_dtype(raw.date):
        # Massive daily aggregate t denotes the *trading date* at UTC midnight.
        # Converting midnight UTC to New York would shift the date backward.
        dt = pd.to_datetime(raw.date, unit="ms", utc=True).dt.date
    else:
        dt = pd.to_datetime(raw.date, errors="coerce").dt.date
    if pd.isna(dt).any():
        raise ValueError("unparseable daily date")
    raw = raw.assign(date=dt).set_index("date").sort_index()
    if raw.index.has_duplicates:
        raise ValueError("duplicate daily dates")
    _validate_prices(raw)
    if as_of is not None:
        t = pd.Timestamp(as_of).tz_convert(NY)
        # Current trading day's daily bar is usually still forming until 16:00 ET.
        if (t.hour, t.minute) < (16, 0):
            raw = raw.loc[raw.index < t.date()]
        else:
            raw = raw.loc[raw.index <= t.date()]
    return raw


def _read_csv_or_massive_json(path):
    path = Path(path)
    if path.suffix.lower() == ".json":
        obj = json.loads(path.read_text(encoding="utf-8"))
        records = obj.get("results", obj) if isinstance(obj, dict) else obj
        if not isinstance(records, list):
            raise ValueError("JSON must contain a results[] array")
        return pd.DataFrame(records)
    return pd.read_csv(path)


def _validate_prices(df):
    for x in OHLCV:
        df[x] = pd.to_numeric(df[x], errors="coerce")
    if df[OHLCV].isna().any().any():
        raise ValueError("non-numeric/missing OHLCV; fetch complete data")
    if ((df[["open", "high", "low", "close"]] <= 0).any(axis=1) | (df.volume < 0)).any():
        raise ValueError("nonpositive price or negative volume")
    if ((df.high < df[["open", "close", "low"]].max(axis=1)) | (df.low > df[["open", "close", "high"]].min(axis=1))).any():
        raise ValueError("inconsistent OHLC bars")


def to_30m(df5):
    df = df5.copy()
    time_min = df.index.hour * 60 + df.index.minute
    df["slot30"] = (time_min - 570) // 30
    df["session"] = df.index.date
    out = []
    for (_, _), group in df.groupby(["session", "slot30"], sort=True):
        if len(group) != 6:
            continue  # do not manufacture incomplete 30-minute bars
        if not np.all(np.diff(group.index.asi8) == 5*60*1e9):
            continue
        row = {"timestamp": group.index[0], "open": group.open.iloc[0], "high": group.high.max(),
               "low": group.low.min(), "close": group.close.iloc[-1], "volume": group.volume.sum()}
        if "vwap" in group and group.vwap.notna().all() and row["volume"] > 0:
            row["vwap"] = float((group.vwap * group.volume).sum() / row["volume"])
        out.append(row)
    if not out:
        return pd.DataFrame(columns=OHLCV)
    return pd.DataFrame(out).set_index("timestamp").sort_index()


def indicators(df, intraday=True, rvol=False):
    x = df.copy()
    x["ema20"] = x.close.ewm(span=20, adjust=False, min_periods=20).mean()
    x["ema60"] = x.close.ewm(span=60, adjust=False, min_periods=60).mean()
    x["ema50"] = x.close.ewm(span=50, adjust=False, min_periods=50).mean()
    prev_close = x.close.shift(1)
    if intraday:
        prev_close = prev_close.where(pd.Series(x.index.date, index=x.index) == pd.Series(x.index.date, index=x.index).shift())
    tr = pd.concat([x.high-x.low, (x.high-prev_close).abs(), (x.low-prev_close).abs()], axis=1).max(axis=1)
    x["atr20"] = tr.rolling(20, min_periods=20).mean()
    rng = x.high - x.low
    x["clv"] = np.where(rng > 0, (2*x.close-x.high-x.low)/rng, 0.)
    x["body_eff"] = np.where(rng > 0, (x.close-x.open).abs()/rng, 0.)
    if intraday:
        dates = pd.Series(x.index.date, index=x.index)
        if "vwap" in x:
            numerator = (x.vwap*x.volume).groupby(dates).cumsum()
            denominator = x.volume.groupby(dates).cumsum()
            x["session_vwap"] = numerator / denominator.replace(0, np.nan)
            # All vwap values in that session up to current bar must be complete.
            valid = x.vwap.notna().groupby(dates).cummin().astype(bool)
            x.loc[~valid, "session_vwap"] = np.nan
        else:
            x["session_vwap"] = np.nan
        if rvol:
            slot = x.index.strftime("%H:%M")
            med = x.volume.groupby(slot).transform(lambda s:s.shift(1).rolling(20,min_periods=15).median())
            x["rvol"] = x.volume / med.replace(0,np.nan)
        else:
            x["rvol"] = np.nan
    else:
        x["session_vwap"] = np.nan
        x["rvol"] = np.nan
    return x


def trend30(x):
    if len(x) < 63 or not pd.notna(x.ema60.iloc[-1]) or not pd.notna(x.ema20.iloc[-4]):
        return "UNKNOWN"
    a = x.iloc[-1]
    slope = a.ema20 - x.ema20.iloc[-4]
    if a.ema20 > a.ema60 and slope > 0 and a.close > a.ema20:
        return "UP"
    if a.ema20 < a.ema60 and slope < 0 and a.close < a.ema20:
        return "DOWN"
    return "NEUTRAL"


def _last_swing(df, end, kind):
    # Uses only pivots already confirmed by two bars on the RIGHT at `end`.
    if end < 7:
        return None
    data = df.low if kind == "low" else df.high
    for j in range(end-2, 1, -1):
        s = data.iloc[j-2:j+3]
        extreme = s.min() if kind == "low" else s.max()
        if data.iloc[j] == extreme and (s == extreme).sum() == 1:
            return float(data.iloc[j])
    return None


def _event(code, i, series, level=None, window=6, direction=None):
    return {"code":code,"index":int(i),"time":series.index[i].isoformat(),"level":_num(level),
            "window":int(window),"direction":direction,"status":"candidate","confirm_index":None,
            "confirm_time":None,"invalid_level":None}


def _confirm(event, df, j, invalid=None):
    event["status"] = "confirmed"
    event["confirm_index"] = int(j)
    event["confirm_time"] = df.index[j].isoformat()
    event["invalid_level"] = _num(invalid)


def _vwap_side(df, j, direction):
    if j < 1 or not pd.notna(df.session_vwap.iloc[j]) or not pd.notna(df.session_vwap.iloc[j-1]):
        return False
    a, b = df.iloc[j], df.iloc[j-1]
    if direction == "down":
        return a.close < a.session_vwap and b.close < b.session_vwap
    return a.close > a.session_vwap and b.close > b.session_vwap


def signals(df, trend_by_bar, lookback=30):
    events = []
    if len(df) < 65:
        return events
    # Only output new or recently confirmed signals. Every signal uses its own past history.
    begin = max(25, len(df)-lookback-12)
    for i in range(begin, len(df)):
        a = df.iloc[i]
        base_trend = trend_by_bar.iloc[i]
        atr = df.atr20.iloc[i-1]  # fixed using only bars complete BEFORE candidate
        if not pd.notna(atr) or atr <= 0:
            continue
        high12 = df.high.iloc[i-12:i].max()
        low12 = df.low.iloc[i-12:i].min()
        high24 = df.high.iloc[i-24:i].max()
        low24 = df.low.iloc[i-24:i].min()
        h6 = df.high.iloc[i-6:i].max()
        l6 = df.low.iloc[i-6:i].min()
        v = a.rvol
        # C1/C3: high directional-volume breakout, confirmed by two consecutive future closed bars.
        for code, direction, ok, level in [
            ("C1","up", base_trend=="UP" and pd.notna(v) and v>=1.8 and a.clv>=.5 and a.body_eff>=.6 and a.close>=high12+.15*atr, high12),
            ("C3","down",base_trend=="DOWN" and pd.notna(v) and v>=1.8 and a.clv<=-.5 and a.body_eff>=.6 and a.close<=low12-.15*atr,low12)]:
            if not ok: continue
            ev = _event(code,i,df,level,3,direction)
            for j in range(i+2,min(i+4,len(df))):
                if (df.close.iloc[j-1] > level and df.close.iloc[j]>level) if direction=="up" else (df.close.iloc[j-1]<level and df.close.iloc[j]<level):
                    _confirm(ev, df, j, level - .1*atr if direction=="up" else level+.1*atr)
                    break
            _expire(ev,len(df)); events.append(ev)
        # C2/C4: a 2-6-bar lower-volume pullback / rebound, then higher-volume impulse.
        if pd.notna(v) and v>=1.2:
            for code, direction in [("C2","up"),("C4","down")]:
                if (direction=="up" and base_trend!="UP") or (direction=="down" and base_trend!="DOWN"):
                    continue
                for n in range(2,7):
                    if i-n-1<0: continue
                    seg = df.iloc[i-n:i]
                    prior = df.iloc[i-n-1]
                    if seg.rvol.isna().any() or seg.rvol.median()>.85: continue
                    support = _last_swing(df, i-n, "low") if direction=="up" else _last_swing(df,i-n,"high")
                    if support is None: continue
                    if direction=="up":
                        pullback=(seg.low.min()<prior.close and seg.close.iloc[-1]<prior.close)
                        safe=seg.low.min()>=support
                        impulse=(a.close>seg.high.max()+.1*atr and a.clv>=.5)
                        level=seg.high.max()
                    else:
                        pullback=(seg.high.max()>prior.close and seg.close.iloc[-1]>prior.close)
                        safe=seg.high.max()<=support
                        impulse=(a.close<seg.low.min()-.1*atr and a.clv<=-.5)
                        level=seg.low.min()
                    if pullback and safe and impulse:
                        ev=_event(code,i,df,level,0,direction)
                        _confirm(ev,df,i,support)
                        events.append(ev)
                        break
        # R1/R2: new price extreme, volume spike, return within prior range.
        for code, direction, ok, level, trigger in [
            ("R1","down", base_trend=="UP" and pd.notna(v) and v>=2 and a.high>=high24+.1*atr and a.clv<=0 and a.close<high24,high24,l6-.1*atr),
            ("R2","up",base_trend=="DOWN" and pd.notna(v) and v>=2 and a.low<=low24-.1*atr and a.clv>=0 and a.close>low24,low24,h6+.1*atr)]:
            if not ok:continue
            ev = _event(code,i,df,level,6,direction)
            for j in range(i+1,min(i+7,len(df))):
                broke = (df.close.iloc[j]<trigger if direction=="down" else df.close.iloc[j]>trigger)
                if broke and _vwap_side(df,j,direction):
                    _confirm(ev,df,j,level);break
            _expire(ev,len(df)); events.append(ev)
        # R3/R4: false breakout, re-entry within 3, failed retest within next 6.
        for code,direction,ok,level in [
            ("R3","down",base_trend=="UP" and pd.notna(v) and v>=1.5 and a.close>=high12+.15*atr,high12),
            ("R4","up",base_trend=="DOWN" and pd.notna(v) and v>=1.5 and a.close<=low12-.15*atr,low12)]:
            if not ok:continue
            ev=_event(code,i,df,level,9,direction)
            reentry=None
            for j in range(i+1,min(i+4,len(df))):
                if (df.close.iloc[j]<level-.05*atr if direction=="down" else df.close.iloc[j]>level+.05*atr):
                    reentry=j;break
            if reentry is not None:
                for j in range(reentry+1,min(reentry+7,len(df))):
                    failed=(df.high.iloc[j]>=level-.05*atr and df.close.iloc[j]<level) if direction=="down" else (df.low.iloc[j]<=level+.05*atr and df.close.iloc[j]>level)
                    if failed:
                        _confirm(ev,df,j,level);break
            _expire(ev,len(df));events.append(ev)
    # Display only recent signals; older signals are not declared current.
    return [e for e in events if (e["status"]=="confirmed" and e["confirm_index"]>=len(df)-10)
            or (e["status"]=="candidate" and e["index"]>=len(df)-10)]


def _expire(ev, length):
    if ev["status"]=="candidate" and length - 1 >= ev["index"] + ev["window"]:
        ev["status"]="expired"


def _stall(df, direction):
    if len(df)<25: return False
    last=df.iloc[-1]
    if pd.isna(last.atr20) or last.atr20<=0: return False
    recent=df.iloc[-3:]
    if recent.rvol.isna().any() or recent.rvol.median()<1.5:return False
    if abs(recent.close.iloc[-1]-recent.close.iloc[0]) > .5*last.atr20:return False
    if direction=="UP":
        return abs(last.close-df.high.iloc[-25:-1].max()) <= .5*last.atr20
    if direction=="DOWN":
        return abs(last.close-df.low.iloc[-25:-1].min()) <= .5*last.atr20
    return False


def daily_state(daily):
    x=indicators(daily, intraday=False)
    if len(x)<70:
        return {"state":"DATA_PARTIAL","reason":"need >=70 completed daily bars"}
    a,b=x.iloc[-1],x.iloc[-2]
    prev20lo=x.close.iloc[-22:-2].min()
    prev20hi=x.close.iloc[-22:-2].max()
    down=(a.close<a.ema50 and b.close<b.ema50 and min(a.close,b.close)<prev20lo)
    up=(a.close>a.ema50 and b.close>b.ema50 and max(a.close,b.close)>prev20hi)
    if down: state="日线向下结构确认"
    elif up: state="日线向上结构确认"
    elif a.close>a.ema50 and a.ema20>x.ema20.iloc[-4]: state="日线上行结构保留"
    elif a.close<a.ema50 and a.ema20<x.ema20.iloc[-4]:state="日线下行结构保留"
    else:state="日线中性或整理"
    return {"state":state,"last_date":str(x.index[-1]),"close":_num(a.close),
            "ema20":_num(a.ema20),"ema50":_num(a.ema50),"atr20":_num(a.atr20),
            "prior_20_close_low":_num(prev20lo),"prior_20_close_high":_num(prev20hi)}


def state30(df30):
    x=indicators(df30,intraday=True)
    trend=trend30(x)
    if trend=="UNKNOWN":
        return {"state":"DATA_PARTIAL","trend":"UNKNOWN","reason":"need >=63 full 30-minute bars"}
    a=x.iloc[-1]
    state={"UP":"30分钟上涨趋势","DOWN":"30分钟下跌趋势","NEUTRAL":"30分钟震荡或转换"}[trend]
    # 2 consecutive closes on the opposite side of the same *prior* 6-bar boundary.
    if len(x)>=12 and pd.notna(x.atr20.iloc[-3]):
        low = x.low.iloc[-8:-2].min(); high=x.high.iloc[-8:-2].max()
        ref_atr = x.atr20.iloc[-3]
        if x.close.iloc[-1]<low-.15*ref_atr and x.close.iloc[-2]<low-.15*ref_atr:
            state="30分钟向下结构破坏"
        elif x.close.iloc[-1]>high+.15*ref_atr and x.close.iloc[-2]>high+.15*ref_atr:
            state="30分钟向上结构突破"
    return {"state":state,"trend":trend,"as_of":x.index[-1].isoformat(),
            "close":_num(a.close),"ema20":_num(a.ema20),"ema60":_num(a.ema60),"atr20":_num(a.atr20)}


def _trend_at_5m(df5, df30):
    if len(df30) < 60:
        return pd.Series("UNKNOWN", index=df5.index)
    x = indicators(df30, intraday=True)
    slope = x.ema20 - x.ema20.shift(3)
    basis = np.where((x.ema20 > x.ema60) & (slope > 0) & (x.close > x.ema20), "UP",
                     np.where((x.ema20 < x.ema60) & (slope < 0) & (x.close < x.ema20), "DOWN", "NEUTRAL"))
    basis = pd.Series(basis, index=x.index + pd.Timedelta(minutes=30))
    basis.iloc[:63] = "UNKNOWN"
    # Completed 30m values only. A 10:00-10:30 30m bar is unavailable until 10:30.
    return basis.reindex(df5.index + pd.Timedelta(minutes=5), method="ffill").fillna("UNKNOWN").set_axis(df5.index)


def _score_event(ev,df,trend,state30_label):
    # Score is a checklist of verifiable evidence, NEVER a probability.
    i=ev["index"];a=df.iloc[i]
    vol=(pd.notna(a.rvol) and a.rvol >= (2.0 if ev["code"] in ["R1","R2"] else 1.8 if ev["code"] in ["C1","C3"] else 1.2))
    direction=ev["direction"]
    if ev["code"] in ("R3","R4"):
        vol = pd.notna(a.rvol) and a.rvol>=1.5
    if ev["code"] in ("C2","C4"):
        vol = pd.notna(a.rvol) and a.rvol>=1.2
    # At the trigger, VWAP may be missing: do not award points/totalize if unknown.
    vw = a.session_vwap
    out={"structure":30,"volume":15 if vol else 0,
         "vwap": None if pd.isna(vw) else (15 if (a.close>=vw if direction=="up" else a.close<=vw) else 0),
         "trend_30m":20 if ((ev["code"] in ("C1","C2") and trend=="UP") or (ev["code"] in ("C3","C4") and trend=="DOWN")) else 0,
         "confirmation":20 if ev["status"]=="confirmed" else 0}
    # For reversal, initial trend alignment is not proof of higher-timeframe reversal.
    if ev["code"].startswith("R"):
        reversal_30m = ("向下结构破坏" in state30_label) if direction=="down" else ("向上结构突破" in state30_label)
        out["trend_30m"]=20 if reversal_30m else 0
    out["score"] = None if any(v is None for v in out.values()) else sum(out.values())
    return out


def _validate_cross_timeframes(df5, daily):
    """Fail closed on conflicting adjusted/unadjusted providers and stale intraday."""
    daily_map = daily.close.to_dict()
    for day, g in list(df5.groupby(df5.index.date))[-8:]:
        # Only cross-check a completed full regular session; half days need a calendar.
        if len(g) >= 78 and day in daily_map:
            p5, pdaily = float(g.close.iloc[-1]), float(daily_map[day])
            if abs(p5 - pdaily) / max(pdaily, 1e-9) > 0.015:
                raise ValueError(f"daily/5-minute close disagree on {day}: {p5:.4f} vs {pdaily:.4f}; verify split adjustment, sources and market sessions")
    if df5.index[-1].date() < daily.index[-1]:
        return ["Intraday history is older than daily; refresh 5-minute data before latest multi-timeframe conclusion"]
    return []


def analyze(ticker, df5, daily):
    from market_regime import classify_market
    if len(df5)<200 or len(daily)<70:
        return {"version":VERSION,"ticker":ticker,"status":"DATA_PARTIAL", "reason":"requires >=200 completed 5-minute bars and >=70 daily bars for partial diagnosis; RVOL needs 15-20 prior same-time sessions"}
    freshness_warnings = _validate_cross_timeframes(df5,daily)
    df30=to_30m(df5)
    t30=state30(df30)
    x=indicators(df5,intraday=True,rvol=True)
    base=t30.get("trend","UNKNOWN")
    d=daily_state(daily)
    trend_by_bar = _trend_at_5m(x, df30)
    ev=signals(x,trend_by_bar)
    # Favor a recent confirmed reversal, then reversal candidate, then continuation event.
    order=lambda e:(e["confirm_index"] if e["confirm_index"] is not None else e["index"], e["code"].startswith("R"),e["status"]=="confirmed")
    relevant=sorted(ev,key=order,reverse=True)
    main=relevant[0] if relevant else None
    if main and main["code"] in ("R1","R3"):
        state="T4 向下反转确认（仅5分钟）" if main["status"]=="confirmed" else "T3 向下反转观察"
    elif main and main["code"] in ("R2","R4"):
        state="T8 向上反转确认（仅5分钟）" if main["status"]=="confirmed" else "T7 向上反转观察"
    elif base=="UP": state="T2 上涨衰竭" if _stall(x,"UP") else "T1 上涨延续（趋势结构，非新触发C信号）"
    elif base=="DOWN":state="T6 下跌衰竭" if _stall(x,"DOWN") else "T5 下跌延续（趋势结构，非新触发C信号）"
    elif base=="UNKNOWN":state="DATA_PARTIAL"
    else:state="T9 震荡/方向不明"
    # Explicitly refrain from declaring T1/T5 when historical same-slot RVOL cannot be computed.
    a=x.iloc[-1]
    missing=[]
    if pd.isna(a.rvol):missing.append("RVOL (need >=15 previous sessions at same time slot)")
    missing.extend(freshness_warnings)
    if pd.isna(a.session_vwap):missing.append("VWAP (true per-bar VWAP required)")
    if freshness_warnings or (missing and state.startswith(("T1","T5"))):
        state="DATA_PARTIAL（方向仅基于30分钟趋势结构）"
    for item in relevant:
        item["evidence"]=_score_event(item,x,trend_by_bar.iloc[item["index"]],t30["state"])
        item.pop("index",None);item.pop("confirm_index",None)
    result = {"version":VERSION,"ticker":ticker.upper(),"asset_class":"EQUITY","data_as_of_ny":x.index[-1].isoformat(),
            "data_quality":{"intraday_bars":len(df5),"sessions":len(set(df5.index.date)),"daily_bars":len(daily),"incomplete_or_unchecked_exchange_holidays":"Exchange calendar not validated; RTH clock filter used"},
            "timeframe_5m":{"state":state,"trend30_basis":base,
                            "latest":{"close":_num(a.close),"rvol":_num(a.rvol),"atr20":_num(a.atr20),
                                      "clv":_num(a.clv),"body_eff":_num(a.body_eff),
                                      "session_vwap":_num(a.session_vwap),"ema20":_num(a.ema20),"ema60":_num(a.ema60)},
                            "new_or_recent_events":relevant[:12]},
            "timeframe_30m":t30,"timeframe_daily":d,"missing_metrics":missing,
            "interpretation":"5分钟局部信号不能直接推断3—6个月中期趋势；所有分数是证据清单，不是胜率；未进行历史回测。"}
    if len(daily)>=21:
        result['levels']={'prior_20_day_low':_num(daily.low.iloc[-21:-1].min()),
                          'prior_20_day_high':_num(daily.high.iloc[-21:-1].max())}
    result['market_regime']={'daily':classify_market(daily,timeframe='daily'),
         '30m':classify_market(df30,timeframe='30m',window=26),
         '5m':classify_market(df5,timeframe='5m',window=24)}
    from trade_policy import recommend
    result['trade_plan']=recommend(result)
    return result


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--ticker",required=True)
    ap.add_argument("--intraday",required=True)
    ap.add_argument("--daily",required=True)
    ap.add_argument("--as-of", help="UTC ISO timestamp, default current UTC; excludes currently forming 5m bars")
    ap.add_argument("--output",help="optional output JSON path")
    args=ap.parse_args()
    as_of=pd.Timestamp(args.as_of) if args.as_of else datetime.now(timezone.utc)
    if pd.Timestamp(as_of).tz is None:
        ap.error("--as-of requires explicit timezone")
    try:
        df5=load_intraday(args.intraday,as_of)
        day=load_daily(args.daily,as_of)
        result=analyze(args.ticker,df5,day)
    except (ValueError,KeyError) as e:
        result={"ticker":args.ticker,"version":VERSION,"status":"DATA_INVALID","error":str(e)}
    txt=json.dumps(result,ensure_ascii=False,indent=2)
    if args.output:Path(args.output).write_text(txt,encoding="utf-8")
    print(txt)

if __name__=="__main__":
    main()
