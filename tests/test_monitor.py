import unittest
from datetime import datetime,timezone
import pandas as pd
from monitor.common import clean,technical
from monitor.daily import extract_excerpt
from monitor.market import summarize_bars,read_feed,collect_events,lead_contracts,roll_overlap,protect_roll_quotes,evaluate,HEALTHY_SOURCE_STATES,dated_symbol
from unittest.mock import patch,Mock
import requests
class MonitorTests(unittest.TestCase):
    def test_missing(self):
        self.assertIsNone(clean(float("nan")))
        self.assertIsNone(clean(pd.NA))
    def test_rsi(self):
        c=pd.Series(range(100,160),dtype=float)
        h=pd.DataFrame({"Close":c,"High":c+1,"Low":c-1,"Volume":100})
        self.assertAlmostEqual(technical(h)["rsi14"],100)
        self.assertAlmostEqual(technical(h)["volume_ratio20"],1)
    def test_completed_bar(self):
        idx=pd.date_range("2026-12-11 13:00",periods=5,freq="5min",tz="UTC")
        h=pd.DataFrame({"Close":[100,101,102,103,999]},index=idx)
        out=summarize_bars(h,datetime(2026,12,11,13,22,tzinfo=timezone.utc))
        self.assertEqual(out["close"],103)
        self.assertEqual(out["age_min"],2)
    def test_excerpts(self):
        e=extract_excerpt("<html><p>Our CET1 capital ratio was 14.5% and guidance is $2.50.</p></html>")
        self.assertTrue(any("14.5%" in x["text"] for x in e))

    def test_roll_reference(self):
        at=datetime(2026,12,14,10,tzinfo=timezone.utc)
        self.assertTrue(roll_overlap(at,at))
        self.assertEqual(lead_contracts(at)["YM=F"],"YMH27.CBT")
        self.assertTrue(dated_symbol("YMH27.CBT"))
        q={"YM=F":{"status":"OK","return_15m_pct":0.8},"YMH27.CBT":{"status":"OK","return_15m_pct":0.05}}
        self.assertTrue(protect_roll_quotes(q,{"YM=F":"YMH27.CBT"},at))
        self.assertIsNone(q["YM=F"]["return_15m_pct"])
        self.assertEqual(q["YM=F"]["raw_returns_unverified"]["return_15m_pct"],0.8)
        self.assertEqual(q["YMH27.CBT"]["return_15m_pct"],0.05)
    def test_nonroll_window(self):
        at=datetime(2027,1,7,10,tzinfo=timezone.utc)
        self.assertFalse(roll_overlap(at,at))
        self.assertEqual(lead_contracts(at)["YM=F"],"YMH27.CBT")
    def test_continuous_outcome_excluded(self):
        at=datetime(2026,12,14,12,tzinfo=timezone.utc)
        db=Mock()
        db.get.return_value=[{"id":"test","asof":"2026-12-14T09:00:00Z","target_at":"2026-12-14T11:00:00Z","baseline_symbol":"YM=F","baseline_price":49000}]
        self.assertEqual(evaluate(db,{},at),1)
        result=db.call.call_args.kwargs["json"]["outcome"]
        self.assertEqual(result["status"],"NO_COMPARABLE_OBSERVATION")
        self.assertEqual(result["reason"],"CONTINUOUS_CONTRACT_ROLL_WINDOW")
    def test_fixed_contract_outcome(self):
        at=datetime(2026,12,14,12,tzinfo=timezone.utc)
        db=Mock()
        db.get.return_value=[{"id":"test","asof":"2026-12-14T09:00:00Z","target_at":"2026-12-14T11:00:00Z","baseline_symbol":"YMH27.CBT","baseline_price":49000}]
        h=pd.DataFrame({"Close":[49050]},index=pd.DatetimeIndex(["2026-12-14T10:55:00Z"]))
        self.assertEqual(evaluate(db,{"YMH27.CBT":h},at),1)
        self.assertEqual(db.call.call_args.kwargs["json"]["outcome"]["status"],"OBSERVED")
    @patch("monitor.market.requests.get")
    def test_old_fed_feed_is_healthy(self,get):
        res=Mock(status_code=200)
        res.content=b'<rss version="2.0"><channel><title>Fed</title><link>https://www.federalreserve.gov/</link><description>News</description><item><title>Old release</title><link>https://www.federalreserve.gov/old</link><pubDate>Fri, 11 Dec 2026 16:00:00 GMT</pubDate></item></channel></rss>'
        get.return_value=res
        rows,status=read_feed("fed","https://www.federalreserve.gov/feed",datetime(2026,12,14,12,tzinfo=timezone.utc),official=True)
        self.assertEqual(rows,[])
        self.assertEqual(status["status"],"NO_RECENT_ITEMS")
        self.assertIn(status["status"],HEALTHY_SOURCE_STATES)
    @patch("monitor.market.requests.get")
    def test_http_code_retained(self,get):
        res=requests.Response();res.status_code=403
        get.return_value=res
        _,status=read_feed("bls","https://www.bls.gov/feed/bls_latest.rss",datetime(2026,12,14,12,tzinfo=timezone.utc),official=True)
        self.assertEqual(status["http_status"],403)
        self.assertEqual(status["status"],"HTTP_ERROR")
    def test_google_rate_limit_pacing_and_retry_after(self):
        from monitor import market
        gate=market.GoogleFeedGate();clock=[100.0]
        res1=Mock(status_code=429,headers={"Retry-After":"3"});res2=Mock(status_code=200)
        def sleep(seconds):clock[0]+=seconds
        with patch.object(market.time,"monotonic",side_effect=lambda:clock[0]),patch.object(market.time,"sleep",side_effect=sleep) as pause,patch.object(market.requests,"get",side_effect=[res1,res2,res2]) as get:
            self.assertEqual(gate.get("https://news.google.com/rss/search"),(res2,1))
            self.assertEqual(gate.get("https://news.google.com/rss/search"),(res2,0))
        self.assertEqual([x.args[0] for x in pause.call_args_list],[3.0,1.5])
        self.assertEqual(get.call_count,3)
    def test_google_long_retry_after_defers_only_google_requests(self):
        from monitor import market
        gate=market.GoogleFeedGate();limited=requests.Response();limited.status_code=429;limited.headers["Retry-After"]="120"
        blocked=requests.Response();blocked.status_code=403
        with patch.object(market,"_GOOGLE_FEEDS",gate),patch.object(market.requests,"get",side_effect=[limited,blocked]) as get:
            at=datetime(2026,12,14,12,tzinfo=timezone.utc)
            self.assertEqual(read_feed("x","https://news.google.com/rss/search",at)[1]["http_status"],429)
            self.assertEqual(read_feed("y","https://news.google.com/rss/search",at)[1]["status"],"RATE_LIMIT_DEFERRED")
            self.assertEqual(read_feed("other","https://example.com/rss",at)[1]["http_status"],403)
            self.assertEqual(get.call_count,2)
    @patch("monitor.market.DIRECT_FEEDS",{})
    @patch("monitor.market.QUERIES",{})
    @patch("monitor.market.FEEDS",{"bls":"https://www.bls.gov/feed/bls_latest.rss"})
    @patch("monitor.market.read_feed")
    def test_bls_mirror_fallback(self,read):
        from monitor.common import now
        read.side_effect=[([],{"status":"HTTP_ERROR","http_status":403}),([],{"status":"NO_RECENT_ITEMS","latest_published_at":now().isoformat()})]
        _,status=collect_events(Mock())
        self.assertEqual(status["bls"]["fallback"],"OFFICIAL_MIRROR")
        self.assertEqual(status["bls"]["primary"]["http_status"],403)


    @patch("monitor.market.DIRECT_FEEDS",{})
    @patch("monitor.market.QUERIES",{})
    @patch("monitor.market.FEEDS",{"bls":"https://www.bls.gov/feed/bls_latest.rss"})
    @patch("monitor.market.read_feed")
    def test_bls_stale_mirror_not_healthy(self,read):
        read.side_effect=[([],{"status":"HTTP_ERROR","http_status":403}),
                          ([],{"status":"NO_RECENT_ITEMS","latest_published_at":"2020-01-01T00:00:00Z"}),
                          ([],{"status":"NO_RESULTS"})]
        _,status=collect_events(Mock())
        self.assertEqual(status["bls"]["status"],"DISCOVERY_FALLBACK")
        self.assertNotIn(status["bls"]["status"],HEALTHY_SOURCE_STATES)

if __name__=="__main__":unittest.main()
