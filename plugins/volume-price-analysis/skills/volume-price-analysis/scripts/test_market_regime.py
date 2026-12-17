import unittest
import numpy as np
import pandas as pd
from market_regime import classify_market
from trade_policy import recommend


def bars(kind='range', n=250):
    t=np.arange(n)
    if kind=='up': c=100+t*.3+.7*np.sin(t/2)
    elif kind=='down':c=200-t*.3+.7*np.sin(t/2)
    elif kind=='range':c=100+1.8*np.sin(t/2.3)
    elif kind=='flat':c=100+np.zeros(n)
    o=np.r_[c[0],c[:-1]]
    return pd.DataFrame({'open':o,'high':np.maximum(c,o)+.2,'low':np.minimum(c,o)-.2,'close':c,
                         'volume':1000},index=pd.date_range('2026-01-01',periods=n,freq='h',tz='UTC'))

class TestMarketRegime(unittest.TestCase):
    def test_all_three_states(self):
        for kind,expected in [('up','LONG'),('down','SHORT'),('range','RANGE'),('flat','RANGE')]:
            with self.subTest(kind=kind):self.assertEqual(classify_market(bars(kind))['regime'],expected)
    def test_no_lookahead(self):
        x=bars('up')
        a=classify_market(x)
        altered=pd.concat([x,bars('down',n=1).set_axis([x.index[-1]+pd.Timedelta(hours=1)])])
        b=classify_market(altered.iloc[:-1])
        self.assertEqual(a,b)
    def test_previous_20_bars_only(self):
        x=bars('range'); y=x.copy();y.loc[y.index[-1],'high']=125;y.loc[y.index[-1],'close']=100
        self.assertEqual(classify_market(x)['range']['prior_high'],classify_market(y)['range']['prior_high'])
    def test_data_partial(self):
        self.assertEqual(classify_market(bars('up',30))['regime'],'DATA_PARTIAL')
    def test_downtrend_is_not_short_order(self):
        down=classify_market(bars('down'))
        data={'asset_class':'CRYPTO_SPOT','status':'OK','last_price':125,'timeframe_daily':{'state':'日线上行结构保留','atr20':1},
              'timeframe_4h':{'trend':'UP'}, 'market_regime':{'daily':down,'4h':down},'levels':{'prior_20_day_low':100}}
        v=recommend(data)
        self.assertEqual(v['daily_direction'],'DOWN')
        self.assertEqual(v['market_regime']['daily'],'空头行情')
        self.assertIn('现货减仓',v['three_scenario_playbook']['BEAR']['action'])
    def test_range_exposes_trading_levels_and_scenarios(self):
        ra=classify_market(bars('range'));data={'asset_class':'CRYPTO_SPOT','status':'OK','last_price':ra['close'],
           'timeframe_daily':{'state':'日线下行结构保留','atr20':ra['atr20']}, 'timeframe_4h':{'trend':'DOWN'},
           'market_regime':{'daily':ra,'4h':ra},'levels':{'prior_20_day_low':ra['range']['prior_low']}}
        v=recommend(data)
        self.assertEqual(v['daily_direction'],'NEUTRAL')
        self.assertEqual(v['market_regime']['daily'],'震荡行情')
        self.assertEqual(set(v['three_scenario_playbook']),{'BULL','BEAR','RANGE'})
        self.assertGreater(v['range_trade_plan']['upper_bound'],v['range_trade_plan']['lower_bound'])
    def test_no_fake_regime_on_bad_data(self):
        x={'status':'OK','timeframe_daily':{},'market_regime':{'daily':{'regime':'DATA_PARTIAL'},'4h':{'regime':'RANGE'}}}
        self.assertEqual(recommend(x)['status'],'INSUFFICIENT')
if __name__=='__main__':unittest.main()
