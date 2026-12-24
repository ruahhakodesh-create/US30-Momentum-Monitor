import base64
import unittest
from unittest.mock import Mock,patch
from datetime import datetime,timezone,timedelta
from monitor import sources,hourly_monitor as h,api_monitor as m,impulse
from monitor.market import lead_contracts

class FreeSourceRecovery(unittest.TestCase):
    def setUp(self):
        self.at=datetime(2026,12,24,9,tzinfo=timezone.utc)
        self.symbol=lead_contracts(self.at)["YM=F"]
        self.target="https://www.cnbc.com/2026/12/24/example.html"
        self.google="https://news.google.com/rss/articles/CBMiTest"

    def test_embedded_public_google_link(self):
        raw=self.target.encode()
        token=base64.urlsafe_b64encode(b"\x08\x13\x22"+bytes([len(raw)])+raw).decode().rstrip("=")
        self.assertEqual(sources.embedded_article_url("https://news.google.com/rss/articles/"+token),self.target)
        self.assertIsNone(sources.embedded_article_url(self.google))
        self.assertFalse(sources.allowed_article_url("https://www.cnbc.com@localhost/private"))
        self.assertFalse(sources.google_wrapper("https://news.google.com.evil.example/rss/articles/CBMi"))
        self.assertFalse(sources.allowed_article_url("https://www.cnbc.com:8443/path"))

    def test_public_google_redirect_does_not_follow_arbitrary_hosts(self):
        for url,expected in [(self.target,self.target),("https://127.0.0.1/secret",None),("http://www.cnbc.com/article",None)]:
            response=Mock(status_code=302,headers={"Location":url})
            with patch.object(sources.requests,"get") as get:
                get.return_value.__enter__.return_value=response
                self.assertEqual(sources.resolve_google_article(self.google),expected)
                self.assertFalse(get.call_args.kwargs["allow_redirects"])
                get.assert_called_once()

    def test_google_wrapper_is_eligible_for_attempt(self):
        row={"payload":{"url":self.google,"title":"Current material information","publisher":"CNBC"}}
        self.assertTrue(h.eligible_original(row))
        with patch.object(sources,"resolve_google_article",return_value=None):
            self.assertEqual(h.collect_docs(row,{},self.at),[])

    def test_fmp_point_is_fresh_and_correct_month(self):
        listing=[{"symbol":"YMUSD","exchange":"CBOT","currency":"USD","tradeMonth":"Mar"}]
        quote=[{"symbol":"YMUSD","price":50600,"timestamp":int((self.at-timedelta(minutes=2)).timestamp())}]
        mock=Mock();mock.key="test"
        mock.get.side_effect=[(listing,"OK"),(quote,"OK")]
        with patch.object(sources,"FMP",return_value=mock),patch.object(sources,"state",return_value={}):
            out,status=sources.fmp_ym_quote(Mock(),self.symbol,self.at)
        self.assertEqual(status,"OK")
        self.assertEqual(out["status"],"FMP_QUOTE")
        self.assertEqual(out["quote_kind"],"POINT")
        self.assertEqual(out["close"],50600)

    def test_fmp_rejects_wrong_contract_stale_or_entitlement(self):
        listing=[{"symbol":"YMUSD","exchange":"CBOT","currency":"USD","tradeMonth":"Jun"}]
        mock=Mock();mock.key="test";mock.get.return_value=(listing,"OK")
        with patch.object(sources,"FMP",return_value=mock),patch.object(sources,"state",return_value={}):
            self.assertEqual(sources.fmp_ym_quote(Mock(),self.symbol,self.at),(None,"CONTRACT_MONTH_MISMATCH"))
        mock.get.assert_called_once()
        listing[0]["tradeMonth"]="March"
        mock.get.side_effect=[(listing,"OK"),([{"symbol":"YMUSD","price":50600,"timestamp":int((self.at-timedelta(minutes=26)).timestamp())}],"OK")]
        with patch.object(sources,"FMP",return_value=mock),patch.object(sources,"state",return_value={}):
            self.assertEqual(sources.fmp_ym_quote(Mock(),self.symbol,self.at),(None,"STALE_QUOTE"))
        mock.get.side_effect=None;mock.get.return_value=(None,"ENTITLEMENT_OR_KEY_403")
        with patch.object(sources,"FMP",return_value=mock),patch.object(sources,"state",return_value={}),patch.object(sources,"put") as put:
            self.assertEqual(sources.fmp_ym_quote(Mock(),self.symbol,self.at),(None,"ENTITLEMENT_OR_KEY_403"))
            put.assert_called_once()

    def test_price_fallback_does_not_write_fake_bars(self):
        db=Mock();point={"status":"FMP_QUOTE","provider":"FMP","quote_kind":"POINT","bar_end":self.at.isoformat(),"close":50600}
        with patch.object(m,"now",return_value=self.at),patch.object(m,"collect_price_bars",return_value={"status":"STALE"}),patch.object(sources,"fmp_ym_quote",return_value=(point,"OK")),patch.object(m,"collect_events",return_value=(0,{})):
            out=m.collect_market(db)
        self.assertEqual(out["quote_provider"],"FMP")
        self.assertEqual(db.upsert.call_count,1)
        self.assertEqual(db.upsert.call_args.args[0],"market_snapshots")
        self.assertEqual(db.upsert.call_args.args[1][0]["payload"]["quotes"][self.symbol],point)

    def test_two_fmp_points_only_compare_without_fabricated_bars(self):
        db=Mock()
        def snap(t,price):
            return {"payload":{"quotes":{self.symbol:{"provider":"FMP","status":"FMP_QUOTE","quote_kind":"POINT","bar_end":t.isoformat(),"close":price}}}}
        db.get.side_effect=lambda table,params:[] if table=="api_price_bars" else [snap(self.at-timedelta(hours=1,minutes=1),50000),snap(self.at-timedelta(minutes=1),50100)]
        obs=impulse.market_context(db,self.at)["last_hour"]
        self.assertEqual(obs["status"],"OK")
        self.assertEqual(obs["observation_kind"],"POINT_QUOTES")
        self.assertAlmostEqual(obs["pct"],.2)
        db.get.side_effect=lambda table,params:[] if table=="api_price_bars" else [snap(self.at-timedelta(minutes=1),50100)]
        self.assertNotEqual(impulse.market_context(db,self.at)["last_hour"]["status"],"OK")

    def test_yahoo_metadata_last_trade_is_valid_only_for_fresh_exact_contract(self):
        meta={"symbol":self.symbol,"instrumentType":"FUTURE","exchangeName":"CBT","regularMarketPrice":50628,
              "regularMarketTime":(self.at-timedelta(minutes=10)).isoformat()}
        point=m.yahoo_point_quote(meta,self.symbol,self.at)
        self.assertEqual(point["status"],"YAHOO_QUOTE")
        self.assertEqual(point["close"],50628)
        self.assertEqual(point["quote_kind"],"POINT")
        # yfinance 1.8 exposes a HistoryMetadata object, not a plain dict.
        from types import SimpleNamespace
        self.assertEqual(m.yahoo_point_quote(SimpleNamespace(get=meta.get),self.symbol,self.at),point)
        for alteration in ({"symbol":"YM=F"},{"regularMarketTime":(self.at-timedelta(minutes=26)).isoformat()},
                           {"regularMarketTime":(self.at+timedelta(seconds=1)).isoformat()},
                           {"regularMarketPrice":None},{"instrumentType":"INDEX"}):
            self.assertIsNone(m.yahoo_point_quote({**meta,**alteration},self.symbol,self.at))
        self.assertEqual(m.yahoo_point_quote({**meta,"regularMarketTime":int((self.at-timedelta(minutes=10)).timestamp())},self.symbol,self.at),point)

    def test_yahoo_last_trade_never_inserted_as_bar(self):
        import pandas as pd
        db=Mock();ticker=Mock()
        ticker.history.return_value=pd.DataFrame({"Close":[50645.]},index=pd.DatetimeIndex([self.at-timedelta(hours=3)]))
        ticker.history_metadata={"symbol":self.symbol,"instrumentType":"FUTURE","exchangeName":"CBT","regularMarketPrice":50628,
                                 "regularMarketTime":pd.Timestamp(self.at-timedelta(minutes=10))}
        with patch("yfinance.Ticker",return_value=ticker):
            result=m.collect_price_bars(db,self.symbol,self.at)
        self.assertEqual(result["status"],"YAHOO_QUOTE")
        self.assertEqual(result["close"],50628)
        self.assertEqual(result["completed_bar_status"],"STALE")
        db.upsert.assert_called_once()
        self.assertEqual(db.upsert.call_args.args[0],"api_price_bars")
        self.assertEqual([x["price"] for x in db.upsert.call_args.args[1]],[50645.])

    def test_yahoo_point_avoids_fmp_fallback(self):
        point={"status":"YAHOO_QUOTE","provider":"Yahoo Finance","quote_kind":"POINT","bar_end":self.at.isoformat(),"close":50628}
        db=Mock()
        with patch.object(m,"now",return_value=self.at),patch.object(m,"collect_price_bars",return_value=point),patch.object(sources,"fmp_ym_quote") as fmp,patch.object(m,"collect_events",return_value=(0,{})):
            out=m.collect_market(db)
        fmp.assert_not_called()
        self.assertEqual(out["quote_status"],"YAHOO_QUOTE")
        self.assertEqual(db.upsert.call_args.args[1][0]["payload"]["quotes"][self.symbol]["quote_kind"],"POINT")

    def test_yahoo_points_compare_but_never_mix_providers(self):
        db=Mock()
        def snap(t,price,provider):
            return {"payload":{"quotes":{self.symbol:{"provider":provider,"status":"YAHOO_QUOTE" if provider=="Yahoo Finance" else "FMP_QUOTE",
                      "quote_kind":"POINT","bar_end":t.isoformat(),"close":price}}}}
        earlier=self.at-timedelta(hours=1,minutes=1);recent=self.at-timedelta(minutes=1)
        db.get.side_effect=lambda table,params:[] if table=="api_price_bars" else [snap(earlier,50000,"Yahoo Finance"),snap(recent,50100,"Yahoo Finance")]
        obs=impulse.market_context(db,self.at)["last_hour"]
        self.assertEqual(obs["source"],"Yahoo Finance")
        self.assertAlmostEqual(obs["pct"],.2)
        db.get.side_effect=lambda table,params:[] if table=="api_price_bars" else [snap(earlier,50000,"FMP"),snap(recent,50100,"Yahoo Finance")]
        self.assertNotEqual(impulse.market_context(db,self.at)["last_hour"]["status"],"OK")

if __name__=="__main__":unittest.main()
