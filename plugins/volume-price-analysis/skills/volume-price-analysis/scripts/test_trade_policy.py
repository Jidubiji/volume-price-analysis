import unittest
from trade_policy import recommend

base={'asset_class':'CRYPTO_SPOT','last_price':64959,'timeframe_daily':{
'state':'日线下行结构保留','close':64883,'ema20':73138,'atr20':2686},
 'timeframe_4h':{'trend':'DOWN','ema20':65790},'timeframe_5m':{'state':'T8 向上反转确认（仅5分钟）'},
 'levels':{'prior_20_day_low':62006}}
class TestPolicy(unittest.TestCase):
 def test_crypto_bearish_trade_only_no_5m_promotion(self):
  x=recommend(base)
  self.assertEqual(x['target_pct_of_planned_max'],{'min':30,'max':50,'unit':'% of USER-DEFINED planned maximum allocation'})
  self.assertIn('禁止仅凭5分钟',x['suggested_action'])
  self.assertEqual(x['tactical_timeframe'],'4小时')
 def test_stock_bullish(self):
  x=recommend({'asset_class':'EQUITY','last_price':100,'timeframe_daily':{'state':'日线上行结构保留','atr20':2,'ema20':98},'timeframe_30m':{'trend':'UP','ema20':99},'levels':{'prior_20_day_low':95}},planned_max_weight_pct=10,current_weight_pct=4)
  self.assertEqual((x['target_pct_of_planned_max']['min'],x['target_pct_of_planned_max']['max']),(70,90))
  self.assertIn('加仓',x['suggested_action'])
 def test_risk_cap_calculation(self):
  x=recommend(base,planned_max_weight_pct=25,current_weight_pct=20,risk_budget_pct=0.5,execution_slippage_pct=.25)
  self.assertTrue(x['risk_based_max_weight_pct_of_total_portfolio']<11)
  self.assertTrue(x['risk_cap_binding'])
  self.assertIn('分批减仓',x['suggested_action'])
 def test_missing_portfolio_no_fake_weight(self):
  x=recommend(base)
  self.assertIsNone(x['current_exposure_pct_of_planned_max'])
  self.assertIsNone(x['risk_based_max_pct_of_planned_max'] if 'risk_based_max_pct_of_planned_max' in x else None)
 def test_data_invalid(self):
  self.assertEqual(recommend({'status':'DATA_INVALID'})['status'],'INSUFFICIENT')
 def test_invalid_budget(self):
  with self.assertRaises(ValueError):recommend(base,risk_budget_pct=10)
 def test_bearish_no_support(self):
  x=recommend({**base,'levels':{},'timeframe_daily':{'state':'日线向下结构确认','close':64900}})
  self.assertIsNone(x['invalidation_reference'])
 def test_risk_weight_varies_with_stop_distance(self):
  a=recommend(base,risk_budget_pct=.5)['risk_based_max_weight_pct_of_total_portfolio']
  b=recommend(base,risk_budget_pct=1)['risk_based_max_weight_pct_of_total_portfolio']
  self.assertAlmostEqual(b,2*a,delta=.02)
if __name__=='__main__':unittest.main()
