import unittest
from datetime import datetime,timezone
import numpy as np
import pandas as pd
from run_crypto import parse_klines,crypto_5m_indicators,analyze_crypto,trend4_at_5m
from vpr_engine import indicators

class TestCrypto(unittest.TestCase):
 @staticmethod
 def fake(start,freq,qty,p0=75000,drift=-.6):
  ts=pd.date_range(start,periods=qty,freq=freq,tz='UTC')
  opens=p0+drift*np.arange(qty)
  closes=opens+drift*.2
  return pd.DataFrame({'open':opens,'high':opens+4,'low':closes-4,'close':closes,'volume':np.ones(qty)*100,'vwap':(opens+closes)/2},index=ts)
 def test_utc_slot_rvol_no_future(self):
  v=self.fake('2026-10-10', '5min',28*288)
  x=crypto_5m_indicators(v)
  self.assertTrue(np.isnan(x.rvol.iloc[0]))
  self.assertAlmostEqual(x.rvol.iloc[-1],1,places=5)
  v.iloc[-1,v.columns.get_loc('volume')]=500
  self.assertAlmostEqual(crypto_5m_indicators(v).rvol.iloc[-1],5,places=5)
 def test_complete_only_and_gap_detection(self):
  def row(t):return [int(t.timestamp()*1000),'100','110','90','105','3',int(t.timestamp()*1000)+299999,'315','1','1','1','0']
  st=pd.Timestamp('2026-11-17T00:00:00Z')
  rs=[row(st),row(st+pd.Timedelta(minutes=5)),row(st+pd.Timedelta(minutes=10))]
  df=parse_klines(rs,int((st+pd.Timedelta(minutes=11)).timestamp()*1000),5)
  self.assertEqual(len(df),2)
  with self.assertRaisesRegex(ValueError,'missing'):
   parse_klines([rs[0],rs[2]],int((st+pd.Timedelta(minutes=15)).timestamp()*1000),5)
 def test_crypto_workflow_has_risk_plan(self):
  f=self.fake('2026-10-09','5min',30*288)
  def compress_bars(df,freq):
   grp=df.resample(freq,label='left',closed='left')
   out=grp.agg({'open':'first','high':'max','low':'min','close':'last','volume':'sum','vwap':'mean'})
   return out.dropna()
  hh=compress_bars(f,'4h'); dd=compress_bars(f,'1d')
  pre_h=self.fake('2026-08-15','4h',90*6,p0=105000,drift=-38).loc[lambda x:x.index<hh.index[0]]
  pre_d=self.fake('2026-06-01','1d',170,p0=95000,drift=-140).loc[lambda x:x.index<dd.index[0]]
  h=pd.concat([pre_h,hh]);d=pd.concat([pre_d,dd])
  result=analyze_crypto('BTCUSDT',f,h,d,planned_max_weight_pct=20,current_weight_pct=15)
  self.assertEqual(result['status'],'OK')
  self.assertIn('trade_plan',result)
  self.assertEqual(result['trade_plan']['tactical_timeframe'],'4小时')
  self.assertIn('UTC-day',result['data_quality']['vwap_basis'])
  self.assertGreater(result['data_quality']['five_minute_bars'],8000)
 def test_mismatched_4h_fails_closed(self):
  from run_crypto import validate_crypto_cross
  st=pd.Timestamp('2026-11-01T00:00:00Z')
  f=self.fake(str(st),'5min',48)
  h=pd.DataFrame({'open':[100],'high':[101],'low':[99],'close':[100],'volume':[200], 'vwap':[100]}, index=pd.DatetimeIndex([st]))
  with self.assertRaisesRegex(ValueError,'disagreement'):
   validate_crypto_cross(f,h,h)
if __name__=='__main__':unittest.main()
