"""Bridge tests: provider schema, direct symbol-only path, security and date correctness."""
import io
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
import pandas as pd
from fetch_massive import _request_json, MarketDataError, fetch_aggregates
from run_ticker import analyze_ticker


class BridgeTests(unittest.TestCase):
    def test_reject_untrusted_pagination(self):
        with self.assertRaisesRegex(MarketDataError,'Untrusted'):
            _request_json('https://not-massive.example/mcp?key=something','dummy')

    def test_fetch_symbol_only_uses_api_key_header_and_deduplicates(self):
        seen=[]
        class FakeResponse(io.BytesIO):
            def __enter__(self):return self
            def __exit__(self,*args):self.close()
        def fake_open(req, timeout=25):
            seen.append(req)
            timestamp=1762992000000
            bars=[{'t':timestamp,'o':60.,'h':61.,'l':59.,'c':60.2,'v':1000,'vw':60.3}]
            return FakeResponse(json.dumps({'status':'OK','results':bars}).encode())
        data=fetch_aggregates('INTC',date(2026,11,17),api_key='test-secret',opener=fake_open)
        self.assertEqual(data['ticker'],'INTC')
        self.assertEqual(len(data['intraday']['results']),1)
        self.assertTrue(all(r.headers.get('Authorization')=='Bearer test-secret' for r in seen))
        self.assertTrue(all('test-secret' not in r.full_url for r in seen))
        self.assertGreater(len(seen),1)

    def test_no_csv_symbol_to_analysis_with_injected_provider(self):
        # Use the existing deterministic synthetic fixture but send realistic Massive JSON.
        from test_vpr import VprTests
        VprTests.setUpClass()
        try:
            i=pd.read_csv(VprTests.intra_path)
            d=pd.read_csv(VprTests.daily_path)
            ib=[]
            for r in i.itertuples(index=False):
                ib.append({'t':int(pd.Timestamp(r.timestamp).timestamp()*1000),'o':r.open,'h':r.high,'l':r.low,'c':r.close,'v':r.volume,'vw':r.vwap})
            db=[]
            for r in d.itertuples(index=False):
                db.append({'t':int(pd.Timestamp(r.date+'T00:00:00Z').timestamp()*1000),'o':r.open,'h':r.high,'l':r.low,'c':r.close,'v':r.volume})
            fake=lambda ticker,asof:{'ticker':ticker,'provider':'Fake Massive OHLCV fixture','adjusted':True,
                'intraday':{'results':ib},'daily':{'results':db}}
            result=analyze_ticker('INTC','2026-11-17T12:00:00Z',fake)
            self.assertIn('timeframe_5m',result)
            self.assertIn('timeframe_30m',result)
            self.assertIn('timeframe_daily',result)
            self.assertIsNotNone(result['timeframe_5m']['latest']['rvol'])
            self.assertEqual(result['timeframe_daily']['last_date'],'2026-11-16')
        finally:
            VprTests.tearDownClass()

if __name__=='__main__':unittest.main()
