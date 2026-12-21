import unittest
from monitor.api_monitor import digest, norm_title, event_key, fundamental_values, weights_for, validate_analysis, fund_delta

from monitor import impulse

class ApiMonitorTests(unittest.TestCase):
    def fund(self):
        return {"roster":[f"T{i:02}" for i in range(30)],"rows":[{"ticker":f"T{i:02}","weight":1/30} for i in range(30)]}
    def result(self,d="UP"):
        return {"direction":d,"strength":"MODERATE","risk":"LOW","headline":"fact","reason":"reason",
                "fundamental_summary":"background","daily_summary":"today","invalidation":"new fact",
                "change_event_keys":["abc"],"assessments":[{"ticker":f"T{i:02}","fundamental":"DOWN","daily":"UP","combined":"UP",
                "fundamental_impact":2,"daily_impact":3,"combined_impact":3,"impulse_event_key":"abc",
                "fundamental_reason":"background","daily_reason":"verified event","combined_reason":"current outweighs background","event_keys":["abc"]} for i in range(30)]}
    def test_title_dedup(self):
        self.assertEqual(norm_title("Fed cuts rates - Reuters","Reuters"),norm_title("FED CUTS RATES!","AP"))
        self.assertEqual(event_key({"id":"1","payload":{"title":"Same headline - Reuters","publisher":"Reuters"}}),
                         event_key({"id":"2","payload":{"title":"Same headline","publisher":"AP"}}))
    def test_fundamental_fingerprint_ignores_price(self):
        x={"ticker":"X","weight":.1,"eps_trend":[{"_row":"0q","current":2,"7daysAgo":1}]}
        y={**x,"weight":.2,"eps_trend":[{"_row":"0q","current":2,"7daysAgo":3}]}
        a=fundamental_values({"rows":[x]}); b=fundamental_values({"rows":[y]})
        self.assertEqual(digest(a),digest(b))
        self.assertEqual(fund_delta(a,b),{})
    def test_daily_may_reverse_fundamental(self):
        aa,w,impact=validate_analysis(self.result(),self.fund(),[{"event_key":"abc"}])
        self.assertAlmostEqual(w["fundamental"]["net"],-1)
        self.assertAlmostEqual(w["daily"]["net"],1)
        self.assertAlmostEqual(w["combined"]["net"],1)
        self.assertAlmostEqual(impact["fundamental"]["net"],-2/3)
        self.assertTrue(impulse.supports("UP",impact))
    def test_reject_incomplete(self):
        a=self.result();a["assessments"].pop()
        with self.assertRaises(RuntimeError):validate_analysis(a,self.fund(),[{"event_key":"abc"}])
    def test_reject_unverified_direction(self):
        a=self.result();a["assessments"][0]["event_keys"]=[]
        with self.assertRaises(RuntimeError):validate_analysis(a,self.fund(),[{"event_key":"abc"}])
    def test_reject_fundamental_as_daily_signal(self):
        a=self.result()
        for row in a["assessments"]:row.update(daily="NEUTRAL",daily_impact=0,event_keys=[],impulse_event_key=None)
        _,_,impact=validate_analysis(a,self.fund(),[{"event_key":"abc"}])
        self.assertFalse(impulse.supports("UP",impact))
    def test_reject_wrong_weighted_direction(self):
        _,_,impact=validate_analysis(self.result("DOWN"),self.fund(),[{"event_key":"abc"}])
        self.assertFalse(impulse.supports("DOWN",impact))
    def test_unknown_weight_is_not_neutral(self):
        a=self.result()
        for row in a["assessments"][:20]:row.update(daily="UNKNOWN",combined="UNKNOWN",daily_impact=None,combined_impact=None,event_keys=[],impulse_event_key=None)
        _,_,impact=validate_analysis(a,self.fund(),[{"event_key":"abc"}])
        self.assertFalse(impulse.supports("UP",impact))




class SearchFormattingTests(unittest.TestCase):
    def test_search_prose_is_structured_in_separate_call(self):
        from unittest.mock import patch, Mock
        from monitor.api_monitor import api_request, LUNA
        db=Mock()
        db.call.side_effect=lambda method,path,**kwargs:"test-call" if method=="POST" else None
        first=Mock(ok=True)
        first.json.return_value={"status":"completed","usage":{"input_tokens":100,"output_tokens":30},
            "output":[{"type":"web_search_call","action":{"sources":[{"url":"https://www.sec.gov/example"}]}},
                      {"type":"message","content":[{"type":"output_text","text":"Here is the report: **fact** [citation]."}]}]}
        second=Mock(ok=True)
        second.json.return_value={"status":"completed","usage":{"input_tokens":100,"output_tokens":30},
            "output":[{"type":"message","content":[{"type":"output_text","text":'{"ok":true}'}]}]}
        with patch("monitor.analysis_window.is_open",return_value=True),patch.dict("os.environ",{"OPENAI_API_KEY":"synthetic"}),patch("monitor.api_monitor.requests.post",side_effect=[first,second]) as post:
            result,sources=api_request(db,LUNA,"test_search","Return JSON with ok.",{},1000,1)
        self.assertEqual(result,{"ok":True})
        self.assertEqual(sources,{"https://www.sec.gov/example"})
        self.assertNotIn("text",post.call_args_list[0].kwargs["json"])
        self.assertEqual(post.call_args_list[1].kwargs["json"]["text"]["format"]["type"],"json_object")
        self.assertNotIn("tools",post.call_args_list[1].kwargs["json"])

if __name__=="__main__":unittest.main()
