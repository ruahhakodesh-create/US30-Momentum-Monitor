import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, Mock
from monitor import sources
from monitor.api_monitor import fundamental_values, compact_fund_for_ai

class SourceTests(unittest.TestCase):
    def setUp(self):
        self.at=datetime(2026,12,20,20,tzinfo=timezone.utc)
    def test_date_only_precision(self):
        val,precision,idx=sources.publication("December 19, 2026")
        self.assertEqual((val,precision),("2026-12-19","DATE"))
        self.assertEqual(idx.hour,0)
        row=sources.event("ir_X","A new official release","https://example.com/news/a",sources.publication(val),self.at,official=True)
        self.assertEqual(row["payload"]["publication_precision"],"DATE")
        self.assertIsNone(sources.metrics([row],{},self.at)["newest_sample_age_min"])
    def test_reject_future_and_unknown_date(self):
        self.assertIsNone(sources.event("x","Test","https://example.com",sources.publication("2026-12-25"),self.at))
        self.assertIsNone(sources.publication("today"))
    def test_yahoo_nested_news(self):
        items=[{"content":{"title":"Official company earnings release","canonicalUrl":{"url":"https://example.com/news"},"pubDate":"2026-12-20T19:00:00Z","provider":{"displayName":"Reuters"}}}]
        row=sources.yahoo_rows("AAPL",items,self.at)[0]
        self.assertEqual(row["payload"]["publisher"],"Reuters")
        self.assertEqual(row["payload"]["source_type"],"DISCOVERY_VERIFY_ORIGINAL")
    def test_html_listing_uses_local_date(self):
        html='<article><time datetime="2026-12-20">December 20, 2026</time><a href="/news/release-a">Company announces important financial results</a></article><article><a href="/news/release-b">Company has another press release without date</a></article>'
        rows,meta=sources.extract_listing("ir_AAPL","https://example.com/news",html,self.at,"company_AAPL")
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["payload"]["publication_time"],"2026-12-20")
        self.assertEqual(meta["status"],"OK")
    def test_official_trade_policy_prioritizes_decision_not_headline_opinion(self):
        at=self.at
        page="https://www.whitehouse.gov/presidential-actions/"
        html='<article><h2><a href="/presidential-actions/2026/12/adjusting-imports-of-anthracite-coal-into-the-united-states/">ADJUSTING IMPORTS OF ANTHRACITE COAL INTO THE UNITED STATES</a></h2><time datetime="2026-12-20">December 20, 2026</time></article>'
        rows,meta=sources.extract_listing("official_white_house_actions",page,html,at,"official_white_house_actions")
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["payload"]["publication_precision"],"DATE")
        self.assertTrue(sources.priority_trade_policy(rows[0]))
        for source,url,title,expected in [
            ("OFFICIAL","https://chinaselectcommittee.house.gov/media/press-releases/house-passes-export-control-legislation","House Passes Export Control Legislation",True),
            ("OFFICIAL","https://chinaselectcommittee.house.gov/media/press-releases/floor-remarks","Chairman’s Floor Remarks on Export Control Legislation",False),
            ("DISCOVERY_VERIFY_ORIGINAL","https://chinaselectcommittee.house.gov/media/press-releases/house-passes-export-control-legislation","House Passes Export Control Legislation",False),
            ("OFFICIAL","https://unrelated.example/media/press-releases/bill","House Passes Export Control Legislation",False)]:
            row={"payload":{"feed":"official_house_china","source_type":source,"url":url,"title":title}}
            self.assertEqual(sources.priority_trade_policy(row),expected)
    def test_calendar_no_lookahead(self):
        row={"country":"US","event":"GDP QoQ","date":"2026-12-21 13:30:00","impact":"High","unit":"%","previous":1,"estimate":2,"actual":None}
        first=sources.merge_calendar({},[row],self.at)
        value=next(iter(first.values()))
        self.assertEqual(value["pre_release_estimate"],2)
        after=self.at+timedelta(days=1)
        revised={**row,"actual":3,"estimate":99}
        second=sources.merge_calendar(first,[revised],after)
        self.assertEqual(next(iter(second.values()))["pre_release_estimate"],2)
        self.assertEqual(next(iter(second.values()))["vendor_actual"],3)
        new=sources.merge_calendar({},[revised],after)
        self.assertNotIn("pre_release_estimate",next(iter(new.values())))
    def test_calendar_timezone(self):
        raw="BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART;TZID=America/New_York:20261221T083000\nSUMMARY:Consumer Price Index\nEND:VEVENT\nEND:VCALENDAR"
        row=sources.parse_bls_calendar(raw,self.at)[0]
        self.assertEqual(row["scheduled_at"],"2026-12-21T08:30:00-05:00")
        self.assertIsNone(row["consensus"])
    def test_fmp_missing_key_does_not_make_requests(self):
        db=Mock();db.get.return_value=[]
        with patch.dict("os.environ",{"FMP_API_KEY":""}),patch("monitor.sources.requests.get") as get:
            result=sources.fmp_daily(db,["AAPL"])
        self.assertEqual(result["AAPL"]["status"]["analyst-estimates"],"MISSING_KEY")
        get.assert_not_called()
    def test_fmp_limit(self):
        db=Mock();db.get.return_value=[{"payload":{"calls":[self.at.isoformat()]*200}}]
        with patch.dict("os.environ",{"FMP_API_KEY":"synthetic"}),patch("monitor.sources.now",return_value=self.at),patch("monitor.sources.requests.get") as get:
            self.assertEqual(sources.FMP(db).get("analyst-estimates",{"symbol":"AAPL"}),(None,"LOCAL_QUOTA_GUARD"))
        get.assert_not_called()
    def test_fmp_fingerprint_ignores_retrieval_date(self):
        a={"ticker":"X","weight":1,"fmp":{"retrieved_at":"x","status":{"x":"OK"},"data":{"analyst-estimates":[{"date":"2027-01-01","epsAvg":2}]}}}
        b={**a,"fmp":{**a["fmp"],"retrieved_at":"y"}}
        self.assertEqual(fundamental_values({"rows":[a]}),fundamental_values({"rows":[b]}))
        self.assertEqual(compact_fund_for_ai({"rows":[a]})["rows"][0]["fmp"]["data"],a["fmp"]["data"])
    def test_direct_publisher_requires_original_dated_article(self):
        title="Company announces important financial results"
        row={"payload":{"url":"https://www.reuters.com/business/company-test","title":title,"theme":"company_AAPL"}}
        html=('<meta property="article:published_time" content="2026-12-20T19:00:00Z"><h1>'+title+'</h1><article><p>'+("Synthetic test sentence for the source extractor, not a financial claim. "*6)+'</p></article>').encode()
        response=Mock(status_code=200);response.iter_content.return_value=[html]
        with patch.object(sources.requests,"get") as get:
            get.return_value.__enter__.return_value=response
            docs=sources.publisher_direct_evidence(row,self.at)
            self.assertEqual(len(docs),1)
            self.assertEqual(docs[0]["origin"],"DIRECT_PUBLISHER")
            self.assertIn("2026-12-20",docs[0]["excerpt"])
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            response.iter_content.return_value=[html.replace(b"2026-12-20",b"2026-12-25")]
            self.assertEqual(sources.publisher_direct_evidence(row,self.at),[])
            get.reset_mock()
            self.assertEqual(sources.publisher_direct_evidence({"payload":{**row["payload"],"url":"https://unknown.example/article"}},self.at),[])
            get.assert_not_called()
    def test_roster_has_configured_issuers(self):
        from monitor.common import BASELINE
        self.assertEqual(set(sources.IR),set(BASELINE))

if __name__=="__main__":unittest.main()
