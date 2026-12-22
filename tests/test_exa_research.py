import unittest
from unittest.mock import patch,Mock
from datetime import datetime,timezone,timedelta
from monitor import exa_research as w, api_monitor as m

class ExaTests(unittest.TestCase):
    def setUp(self):
        self.at=datetime(2026,12,21,10,tzinfo=timezone.utc)
        self.row={"event_key":"abc","published_at":self.at.isoformat(),"payload":{"title":"Microsoft issues new guidance","theme":"company_MSFT","priority":"M"}}
        self.db=Mock()
        self.state={}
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
            outcome={}
            self.assertEqual(w.exa_search(self.db,self.row,self.at,outcome=outcome,reuse_documents=True),docs)
            self.assertTrue(outcome["cached"])
            self.assertEqual(call.call_count,1)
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
    def test_exa_first_for_medium_priority_and_fallback_only_for_unresolved(self):
        second={**self.row,"event_key":"def","payload":{**self.row["payload"],"title":"Another medium-priority event"}}
        doc={"url":"https://www.microsoft.com/news","provider_publication":"2026-12-21T09:00:00Z","excerpt":"December 21, 2026. Microsoft announces a material update to its financial guidance."}
        item={"id":"0","fact":"Microsoft updated guidance","published_at":"2026-12-21","date_quote":"December 21, 2026","fact_quote":"Microsoft announces a material update to its financial guidance","url":doc["url"],"relevance":"guidance","affected":["MSFT"]}
        native={"event_key":"def","status":"unverified","fact":"","published_at":None,"relevance":"","affected":[],"sources":[]}
        with patch.dict("os.environ",{"EXA_API_KEY":"synthetic"}),patch.object(w,"exa_search",side_effect=[[doc],[]]) as search,patch.object(m,"now",return_value=self.at),patch.object(m,"api_request",side_effect=[({"items":[item]},set()),({"items":[native]},set())]) as ai,patch.object(m,"save_reviews"):
            rows=m.verify_batch(self.db,[self.row,second],[],{},_direct={"abc":[],"def":[]})
        self.assertEqual([r["status"] for r in rows],["verified","unverified"])
        self.assertEqual(search.call_count,2)
        self.assertEqual([c.args[2] for c in ai.call_args_list],["verify_exa","verify"])
        self.assertEqual([r["event_key"] for r in ai.call_args_list[1].args[4]["events"]],["def"])
    def test_exa_success_avoids_native_search(self):
        doc={"url":"https://www.microsoft.com/news","provider_publication":"2026-12-21T09:00:00Z","excerpt":"December 21, 2026. Microsoft announces a material update to its financial guidance."}
        item={"id":"0","fact":"Microsoft updated guidance","published_at":"2026-12-21","date_quote":"December 21, 2026","fact_quote":"Microsoft announces a material update to its financial guidance","url":doc["url"],"relevance":"guidance","affected":["MSFT"]}
        with patch.dict("os.environ",{"EXA_API_KEY":"synthetic"}),patch.object(w,"exa_search",return_value=[doc]),patch.object(m,"now",return_value=self.at),patch.object(m,"api_request",return_value=({"items":[item]},set())) as ai,patch.object(m,"save_reviews"):
            rows=m.verify_batch(self.db,[self.row],[],{},_direct={"abc":[]})
        self.assertEqual(rows[0]["payload"]["verification_origin"],"EXA_LUNA")
        self.assertEqual(ai.call_count,1)
        self.assertEqual(ai.call_args.args[2],"verify_exa")
if __name__=="__main__":unittest.main()
