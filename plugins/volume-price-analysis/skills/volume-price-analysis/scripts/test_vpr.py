"""Run: python -m unittest test_vpr.py from this directory.
Synthetic OHLCV tests only; no claim of trading profitability."""
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
from vpr_engine import load_intraday, load_daily, indicators, to_30m, analyze, _trend_at_5m


class VprTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng=np.random.default_rng(314159)
        ny=ZoneInfo('America/New_York')
        cls.tmp=tempfile.TemporaryDirectory()
        dates=pd.bdate_range('2026-08-03','2026-11-16')
        rows=[]; price=35.0
        for d in dates:
            start=datetime.combine(d.date(), time(9,30),ny)
            for k in range(78):
                t=start+timedelta(minutes=k*5)
                o=price;c=max(1,o+.005+rng.normal(0,.022))
                h=max(o,c)+.015;l=min(o,c)-.015
                v=15000+(k<3)*10000+int(rng.integers(0,5000))
                rows.append((t.isoformat(),o,h,l,c,v,(o+c)/2))
                price=c
        intraday=pd.DataFrame(rows,columns=['timestamp','open','high','low','close','volume','vwap'])
        cls.intra_path=Path(cls.tmp.name,'intra.csv');intraday.to_csv(cls.intra_path,index=False)
        ds=[]
        pre=pd.bdate_range('2026-04-01','2026-07-31')
        for d in pre:
            ds.append((str(d.date()),35.,35.04,34.96,35.,1000000))
        intraday['date']=pd.to_datetime(intraday.timestamp,utc=True).dt.tz_convert(ny).dt.date
        for d,g in intraday.groupby('date'):
            ds.append((str(d),float(g.open.iloc[0]),float(g.high.max()),float(g.low.min()),float(g.close.iloc[-1]),float(g.volume.sum())))
        cls.daily_path=Path(cls.tmp.name,'daily.csv')
        pd.DataFrame(ds,columns=['date','open','high','low','close','volume']).to_csv(cls.daily_path,index=False)
        cls.as_of='2026-11-17T12:00:00Z'

    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()

    def test_data_loading_and_multitimeframe(self):
        df5=load_intraday(self.intra_path,pd.Timestamp(self.as_of))
        daily=load_daily(self.daily_path,pd.Timestamp(self.as_of))
        self.assertGreater(len(df5),1000)
        result=analyze('TEST',df5,daily)
        self.assertIn('timeframe_5m',result)
        self.assertIn('timeframe_30m',result)
        self.assertIn('timeframe_daily',result)
        self.assertIsNotNone(result['timeframe_5m']['latest']['rvol'])
        self.assertIsNotNone(result['timeframe_5m']['latest']['session_vwap'])

    def test_same_time_rvol_does_not_include_current_volume(self):
        df5=load_intraday(self.intra_path,pd.Timestamp(self.as_of))
        x=indicators(df5,intraday=True,rvol=True)
        self.assertTrue(pd.isna(x.rvol.iloc[0]))
        self.assertTrue(pd.notna(x.rvol.iloc[-1]))
        x2=x.copy();x2.iloc[-1,x2.columns.get_loc('volume')]=x.volume.iloc[-1]*10
        x2=indicators(x2[ ['open','high','low','close','volume','vwap']],intraday=True,rvol=True)
        self.assertAlmostEqual(x2.rvol.iloc[-1]/x.rvol.iloc[-1],10,places=4)

    def test_last_bar_in_progress_excluded(self):
        df5=load_intraday(self.intra_path,pd.Timestamp('2026-11-16T10:02:00-05:00'))
        self.assertEqual(df5.index[-1].strftime('%H:%M'), '09:55')

    def test_no_future_30m_state(self):
        df5=load_intraday(self.intra_path,pd.Timestamp(self.as_of))
        b0=_trend_at_5m(df5,to_30m(df5))
        trunc=df5.iloc[:-40]
        b1=_trend_at_5m(trunc,to_30m(trunc))
        self.assertEqual(b0.loc[trunc.index[-1]],b1.iloc[-1])

    def test_cross_timeframe_mismatch_fails_closed(self):
        df5=load_intraday(self.intra_path,pd.Timestamp(self.as_of))
        daily=load_daily(self.daily_path,pd.Timestamp(self.as_of))
        daily.loc[daily.index[-1],'close']*=1.5
        with self.assertRaisesRegex(ValueError,'disagree'):
            analyze('TEST',df5,daily)

    def test_missing_real_vwap_does_not_get_proxy(self):
        df5=load_intraday(self.intra_path,pd.Timestamp(self.as_of))
        daily=load_daily(self.daily_path,pd.Timestamp(self.as_of))
        d=df5.drop(columns='vwap')
        result=analyze('TEST',d,daily)
        self.assertIn('VWAP',str(result['missing_metrics']))
        self.assertIsNone(result['timeframe_5m']['latest']['session_vwap'])

    def test_massive_daily_utc_midnight_keeps_correct_trading_date(self):
        # Massive aggregate daily bar timestamps are midnight UTC, not New York local date.
        import json
        stamp=int(pd.Timestamp('2026-11-13T00:00:00Z').timestamp()*1000)
        q=Path(self.tmp.name,'daily_massive.json')
        q.write_text(json.dumps({'results':[{'t':stamp,'o':60.0,'h':61.0,'l':59.0,'c':60.2,'v':1000000}]}))
        daily=load_daily(q,pd.Timestamp('2026-11-17T12:00:00Z'))
        self.assertEqual(str(daily.index[0]),'2026-11-13')

    def test_unzoned_time_rejected(self):
        df=pd.read_csv(self.intra_path).head(100)
        df['timestamp']=df.timestamp.str.replace(r'(?:[+\-]\d\d:\d\d)$','',regex=True)
        file=Path(self.tmp.name,'bad.csv');df.to_csv(file,index=False)
        with self.assertRaisesRegex(ValueError,'offset'):
            load_intraday(file,pd.Timestamp(self.as_of))

if __name__=='__main__':unittest.main()
