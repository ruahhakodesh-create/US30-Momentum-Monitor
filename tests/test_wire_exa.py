import unittest
from unittest.mock import patch,Mock
from datetime import datetime,timezone,timedelta
from monitor import wire_exa as w, api_monitor as m

class WireExaTests(unittest.TestCase):
    def setUp(self):
        self.at=datetime(2026,12,21,10,tzinfo=timezone.utc)
        self.row={"event_key":"abc","published_at":self.at.isoformat(),"payload":{"title":"Microsoft issues new guidance","theme":"company_MSFT","priority":"H"}}
        self.db=Mock()
        self.state={}
    def test_wire_filters_roster_and_duplicates_and_future(self):
        raw=b'''<?xml version="1.0"?><rss version="2.0"><channel><title>Press</title><link>https://www.globenewswire.com</link><description>Press</description>
        <item><title>Microsoft issues guidance</title><link>https://www.globenewswire.com/news-release/1?ref=x</link><pubDate>Mon, 21 Dec 2026 09:00:00 GMT</pubDate><description>Body not retained</description></item>
        <item><title>Microsoft issues guidance</title><link>https://www.globenewswire.com/news-release/1?ref=y</link><pubDate>Mon, 21 Dec 2026 09:00:00 GMT</pubDate></item>
        <item><title>Cat food sales</title><link>https://www.globenewswire.com/news-release/2</link><pubDate>Mon, 21 Dec 2026 09:00:00 GMT</pubDate></item>
        <item><title>Microsoft old item</title><link>https://www.globenewswire.com/news-release/3</link><pubDate>Thu, 17 Dec 2026 09:00:00 GMT</pubDate></item>
        <item><title>Microsoft future</title><link>https://www.globenewswire.com/news-release/4</link><pubDate>Mon, 21 Dec 2026 11:00:00 GMT</pubDate></item>
        <item><title>Microsoft spoof</title><link>https://globenewswire.com.evil.example/news-release/5</link><pubDate>Mon, 21 Dec 2026 09:00:00 GMT</pubDate></item>
        </channel></rss>'''
        rows,meta=w.parse_wire(raw,"globenewswire.com",["MSFT","CAT"],self.at)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["payload"]["matched_tickers"],["MSFT"])
        self.assertEqual(rows[0]["payload"]["snippet"],"")
        self.assertEqual(rows[0]["payload"]["source_type"],"DISCOVERY_VERIFY_ORIGINAL")
    def test_missing_key_and_daily_cap_never_call_exa(self):
        with patch.dict("os.environ",{"EXA_API_KEY":""}),patch.object(w.requests,"post") as post:
            self.assertEqual(w.exa_search(self.db,self.row,self.at),[])
            post.assert_not_called()
        calls=[{"at":self.at.isoformat(),"event":str(i)} for i in range(50)]
        with patch.dict("os.environ",{"EXA_API_KEY":"synthetic"}),patch.object(w,"exa_usage",return_value={"calls":calls}),patch.object(w.requests,"post") as post:
            self.assertEqual(w.exa_search(self.db,self.row,self.at),[])
            post.assert_not_called()
    def test_exa_reserves_before_call_and_filters_wrong_dates(self):
        response=Mock(status_code=200)
        response.json.return_value={"costDollars":{"total":.004},"results":[
           {"url":"https://www.microsoft.com/news","title":"Microsoft report","publishedDate":"2026-12-21T09:00:00Z","highlights":["December 21, 2026. Microsoft announces a material update to its financial guidance. This release contains specific figures for the new reporting period."]},
           {"url":"https://example.com/old","title":"Old","publishedDate":"2026-11-01T09:00:00Z","highlights":["x"*120]}]}
        def put(db,k,v):self.state[k]=v
        def post(*args,**kwargs):
            self.assertEqual(self.state[w.EXA_KEY]["calls"][0]["status"],"ATTEMPTED")
            self.assertEqual(kwargs["json"]["type"],"lite")
            self.assertEqual(kwargs["json"]["numResults"],5)
            self.assertEqual(kwargs["headers"]["x-api-key"],"synthetic")
            return response
        with patch.dict("os.environ",{"EXA_API_KEY":"synthetic"}),patch.object(w.sources,"state",side_effect=lambda db,k:self.state.get(k,{})),patch.object(w.sources,"put",side_effect=put),patch.object(w.requests,"post",side_effect=post) as call:
            docs=w.exa_search(self.db,self.row,self.at)
            self.assertEqual(len(docs),1)
            self.assertEqual(w.exa_search(self.db,self.row,self.at),[])
            self.assertEqual(call.call_count,1)
    def test_shadow_never_enters_market_events(self):
        roster=list(w.ALIASES)
        def fake(name,config,roster,at):
            row={"id":name,"published_at":at.isoformat(),"first_seen":at.isoformat(),"payload":{"matched_tickers":["MSFT"],"title":"Microsoft news","url":"https://example.com","feed":name}}
            return [row],{"status":"OK","matched_tickers":["MSFT"]}
        self.db.get.return_value=[]
        with patch.object(w,"poll_one",side_effect=fake),patch.object(w.sources,"state",return_value={}),patch.object(w.sources,"put"),patch.object(w.sources,"upsert_events") as upsert:
            w.collect_wires(self.db,roster)
        self.assertEqual({r["id"] for r in upsert.call_args.args[1]},{"wire_gn_earnings","wire_gn_press"})
    def test_denied_and_empty_feed_backoff_preserves_diagnostics(self):
        previous={"health":{n:{"status":"HTTP_403" if n.startswith("wire_gn") else "EMPTY_FEED","last_poll_at":self.at.isoformat()} for n in w.FEEDS},"totals":{n:{"polls":1,"successful_polls":0} for n in w.FEEDS}}
        with patch.object(w,"now",return_value=self.at+timedelta(minutes=15)),patch.object(w.sources,"state",return_value=previous),patch.object(w.sources,"put") as put,patch.object(w.sources,"upsert_events"),patch.object(w,"poll_one") as poll:
            health=w.collect_wires(self.db,list(w.ALIASES))
            poll.assert_not_called()
            self.assertTrue(all(x["cached"] for x in health.values()))
            self.assertTrue(all(x["polls"]==1 for x in put.call_args.args[2]["totals"].values()))
    def test_exa_verifier_requires_exact_quote_and_date(self):
        doc={"url":"https://www.microsoft.com/news","provider_publication":"2026-12-21T09:00:00Z","excerpt":"December 21, 2026. Microsoft announces a material update to its financial guidance."}
        item={"id":"0","fact":"Microsoft updated guidance","published_at":"2026-12-21","date_quote":"December 21, 2026","fact_quote":"Microsoft announces a material update to its financial guidance","url":doc["url"],"relevance":"guidance","affected":["MSFT"]}
        with patch.dict("os.environ",{"EXA_API_KEY":"synthetic"}),patch.object(w,"exa_search",return_value=[doc]),patch.object(m,"now",return_value=self.at),patch.object(m,"api_request",return_value=({"items":[item]},set())),patch.object(m,"save_reviews") as save:
            rows=m.verify_exa_batch(self.db,[self.row],[],{})
            self.assertEqual(rows[0]["status"],"verified")
            self.assertEqual(rows[0]["payload"]["fact_time_precision"],"DATE")
            save.assert_called_once()
        with patch.dict("os.environ",{"EXA_API_KEY":"synthetic"}),patch.object(w,"exa_search",return_value=[doc]),patch.object(m,"now",return_value=self.at),patch.object(m,"api_request",return_value=({"items":[{**item,"fact_quote":"invented sentence not in document"}]},set())),patch.object(m,"save_reviews") as save:
            self.assertEqual(m.verify_exa_batch(self.db,[self.row],[],{}),[])
            save.assert_not_called()
if __name__=="__main__":unittest.main()
