import unittest
from unittest.mock import Mock,patch
from datetime import datetime,timezone,timedelta
from monitor import hourly_monitor as h

class HourlyTests(unittest.TestCase):
    def setUp(self):
        self.at=datetime(2026,12,23,9,0,tzinfo=timezone.utc)
        self.roster=[f"T{i:02}" for i in range(30)]
        self.fund={"day":"2026-12-22","roster":self.roster,"rows":[{"ticker":t,"weight":1/30,"eps_trend":[{"current":2}]} for t in self.roster]}
        self.policy={"companies":{t:{"transport":"COVERED"} for t in self.roster}}
        self.docs=[{"id":"D0","key":"real","text":"The central bank increased the capital requirement for the institution.","url":"https://example.com/doc","time":self.at.isoformat(),"precision":"TIMESTAMP"}]
        self.result={"direction":"DOWN","risk":"HIGH","strength":"MODERATE","headline":"Test","reason":"Test","fundamental_summary":"Test","daily_summary":"Test","invalidation":"Test",
                     "facts":[{"id":"D0","fact":"Wymogi wzrosły.","quote":"increased the capital requirement for the institution"}],
                     "rows":{t:{"f":1,"d":-3,"c":-2,"fr":"Test","dr":"Test","cr":"Test","evidence":["D0"],"impulse":"D0","basis":"VERIFIED_IMPULSE","blockers":[]} for t in self.roster}}
    def test_exact_hour_and_weekend(self):
        state={"activation":{"enabled":True}}
        db=Mock()
        with patch.object(h.m,"control",side_effect=lambda db,k:state.get(k)),patch.object(h.m,"set_control",side_effect=lambda db,k,v:state.update({k:v})):
            self.assertTrue(h.claim(db,self.at))
            self.assertFalse(h.claim(db,self.at+timedelta(minutes=15)))
            self.assertTrue(h.claim(db,self.at+timedelta(hours=1)))
            self.assertFalse(h.claim(db,self.at+timedelta(days=3)))
            self.assertFalse(h.claim(db,self.at+timedelta(hours=12)))
    def test_original_quote_required_and_all_30_retained(self):
        out,w,impact,events,missing=h.normalize(self.result,self.fund,self.docs,[],self.policy)
        self.assertEqual(out["direction"],"DOWN")
        self.assertEqual(len(events),1)
        self.assertEqual(len(out["assessments"]),30)
        self.result["facts"][0]["quote"]="invented proof that does not occur in the source"
        out,w,impact,events,missing=h.normalize(self.result,self.fund,self.docs,[],self.policy)
        self.assertEqual(out["direction"],"NO_DATA")
        self.assertEqual(len(events),0)
        self.assertEqual(len(missing),30)
    def test_one_missing_row_does_not_destroy_all_assessments(self):
        del self.result["rows"][self.roster[0]]
        out,*_=h.normalize(self.result,self.fund,self.docs,[],self.policy)
        self.assertEqual(len(out["assessments"]),30)
        self.assertEqual(out["assessments"][0]["daily"],"UNKNOWN")
    def test_schema_reference_choices_and_all_tickers(self):
        form=h.schema(self.roster,self.docs,[])
        self.assertTrue(form["strict"])
        self.assertEqual(form["schema"]["properties"]["rows"]["required"],self.roster)
        self.assertEqual(form["schema"]["$defs"]["row"]["properties"]["evidence"]["items"]["enum"],["D0"])
    def test_compact_packet_and_material_title_selection(self):
        rows=h.fundamentals(self.fund)
        self.assertEqual(len(rows),30)
        self.assertNotIn("info",rows[0])
        self.assertEqual(rows[0]["eps"][0][1],2)
        self.assertTrue(h.trusted_report({"payload":{"publisher":"Reuters","title":"Congress passes restrictions on chip exports","url":"https://news.google.com/rss/articles/test"}}))
        self.assertFalse(h.material_candidate({"payload":{"title":"Five stocks to buy right now"}}))
        self.assertTrue(h.material_candidate({"payload":{"title":"Congress passes restrictions on chip exports"}}))
        self.assertTrue(h.material_candidate({"payload":{"title":"Company announcement","source_type":"OFFICIAL"}}))
if __name__=="__main__":unittest.main()
