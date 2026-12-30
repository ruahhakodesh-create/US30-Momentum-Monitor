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
        self.result={"direction":"DOWN","risk":"HIGH","strength":"MODERATE","signal_basis":"ACTIVE","signal_evidence":["D0"],"headline":"Test","reason":"Test","fundamental_summary":"Test","daily_summary":"Test","invalidation":"Test",
                     "facts":[{"id":"D0","fact":"Wymogi wzrosły.","quote":"increased the capital requirement for the institution"}],
                     "rows":{t:{"f":1,"d":-3,"c":-2,"fr":"Test","dr":"Test","cr":"Test","evidence":["D0"],"impulse":"D0","basis":"VERIFIED_IMPULSE","activity":"NEW_SURPRISE","blockers":[]} for t in self.roster}}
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
    def test_background_is_pressure_not_active_intraday_signal(self):
        for row in self.result["rows"].values():
            row.update(f=2,d=0,c=0,basis="NO_MATERIAL_IMPULSE",activity="NO_MATERIAL_IMPULSE",impulse=None,evidence=[])
        self.result.update(direction="NEUTRAL",signal_basis="PRESSURE_ONLY",signal_evidence=[])
        out,w,impact,events,missing=h.normalize(self.result,self.fund,self.docs,[],self.policy)
        self.assertEqual(out["direction"],"NEUTRAL")
        self.assertEqual(out["known_direction"],"UP")
        self.assertEqual(out["information_direction"],"NEUTRAL")
        self.assertIn("Bieżąca presja informacyjna: neutralna",out["headline"])
        self.assertIn("tło fundamentalne: wzrostowe",out["headline"])
        self.assertIn("brak materialnego aktywnego impulsu",out["headline"])
        self.assertEqual(impact["daily"]["net"],0)
        self.assertGreater(impact["combined"]["net"],0)
    def test_background_cannot_override_current_documented_pressure(self):
        for row in self.result["rows"].values():row.update(f=3,d=-1,c=2)
        out,w,impact,events,missing=h.normalize(self.result,self.fund,self.docs,[],self.policy)
        self.assertEqual(out["direction"],"DOWN")
        self.assertEqual(out["information_direction"],"DOWN")
        self.assertEqual(out["known_direction"],"UP")
        self.assertIn("Bieżąca presja informacyjna: spadkowa",out["headline"])
        self.assertLess(impact["daily"]["net"],0)
        self.assertGreater(impact["combined"]["net"],0)
    def test_weak_pressure_does_not_generate_active_direction(self):
        self.result["strength"]="WEAK"
        out,_,impact,_,_=h.normalize(self.result,self.fund,self.docs,[],self.policy)
        self.assertLess(impact["combined"]["net"],0)
        self.assertEqual(out["direction"],"NEUTRAL")
        self.assertEqual(out["signal_basis"],"PRESSURE_ONLY")
        self.assertEqual(out["information_direction"],"DOWN")

    def test_known_fact_cannot_keep_directional_daily_score(self):
        for row in self.result["rows"].values():row["activity"]="KNOWN_NO_INCREMENT"
        out,_,impact,_,_=h.normalize(self.result,self.fund,self.docs,[],self.policy)
        self.assertEqual(out["direction"],"NO_DATA")
        self.assertAlmostEqual(impact["daily"]["unknown_bound"],1)
        for row in self.result["rows"].values():
            row.update(d=0,c=1,basis="NO_MATERIAL_IMPULSE",impulse=None)
        self.result.update(direction="NEUTRAL",signal_basis="PRESSURE_ONLY",signal_evidence=[])
        out,_,impact,_,_=h.normalize(self.result,self.fund,self.docs,[],self.policy)
        self.assertEqual(out["direction"],"NEUTRAL")
        self.assertAlmostEqual(impact["daily"]["net"],0)
        self.assertGreater(impact["fundamental"]["net"],0)

    def test_active_verdict_requires_matching_verified_evidence(self):
        self.result["signal_evidence"]=["D999"]
        out,*_=h.normalize(self.result,self.fund,self.docs,[],self.policy)
        self.assertEqual(out["direction"],"NO_DATA")
        self.assertEqual(out["signal_basis"],"INCONSISTENT_VERDICT")
        self.assertEqual(out["information_direction"],"DOWN")

    def test_inconsistent_combined_grade_does_not_invent_new_score(self):
        for row in self.result["rows"].values():row.update(f=3,d=-2,c=-1)
        out,w,impact,events,missing=h.normalize(self.result,self.fund,self.docs,[],self.policy)
        self.assertEqual(out["direction"],"DOWN")
        self.assertEqual(out["information_direction"],"DOWN")
        self.assertAlmostEqual(impact["combined"]["unknown_bound"],1)
        self.assertAlmostEqual(impact["daily"]["unknown_bound"],0)
        self.assertEqual(len(missing),30)
        self.assertEqual(out["assessments"][0]["scoring_consistency"],"INCONSISTENT")
    def test_new_method_requires_three_independent_reasons(self):
        form=h.schema(self.roster,self.docs,[])
        props=form["schema"]["$defs"]["row"]["required"]
        self.assertTrue(all(k in props for k in ("fr","dr","cr")))
        self.result["rows"][self.roster[0]]["dr"]=""
        out,*_=h.normalize(self.result,self.fund,self.docs,[],self.policy)
        self.assertEqual(out["assessments"][0]["daily"],"UNKNOWN")
    def test_schema_reference_choices_and_all_tickers(self):
        form=h.schema(self.roster,self.docs,[])
        self.assertTrue(form["strict"])
        self.assertEqual(form["schema"]["properties"]["rows"]["required"],self.roster)
        self.assertEqual(form["schema"]["$defs"]["row"]["properties"]["evidence"]["items"]["type"],"string")
    def test_complete_packet_does_not_filter_titles_or_financial_fields(self):
        pack=h.fundamentals(self.fund)
        self.assertEqual(len(pack["rows"]),30)
        self.assertEqual(pack["rows"][0]["eps_trend"][0], [2])
        self.assertTrue(h.material_candidate({"payload":{"title":"Five stocks to buy right now"}}))
        self.assertTrue(h.material_candidate({"payload":{"title":"Congress passes restrictions on chip exports"}}))
        self.assertTrue(h.trusted_report({"payload":{"publisher":"Reuters","title":"Congress passes restrictions on chip exports","url":"https://news.google.com/rss/articles/test"}}))
        row={"id":"a","published_at":self.at.isoformat(),"payload":{"title":"A new event without keywords","publisher":"Reuters","url":"https://example.com/a","snippet":"Details from the source","theme":"a"}}
        duplicate={**row,"id":"b","payload":{**row["payload"],"theme":"b"}}
        other={**row,"id":"c","payload":{**row["payload"],"publisher":"AP News"}}
        self.assertEqual(len(h.sorted_rows([row,duplicate,other])),2)
        self.assertEqual(sorted(len(r["aliases"]) for r in h.sorted_rows([row,duplicate,other])),[1,2])
    def test_tabular_packet_preserves_all_source_fields(self):
        rows=[{**self.docs[0],"aliases":[]},{"id":"H2","title":"Full headline","snippet":"Full snippet","aliases":[{"publisher":"Reuters","feed":"world","theme":"macro","time":"2026-12-23"}]}]
        packed=h.pack_news(rows)
        self.assertEqual(len(packed["rows"]),len(rows))
        for original, row in zip(rows,packed["rows"]):
            decoded=dict(zip(packed["columns"],row))
            self.assertEqual({k:decoded[k] for k in h.compact_news(original)},h.compact_news(original))
        self.assertEqual(h.MAX_OUTPUT,12000)
        self.assertGreater(h.INCREMENTAL_MAX_OUTPUT,6000)
    def test_all_new_and_changed_information_reaches_model(self):
        d={**self.docs[0],"aliases":[]}
        head={"id":"H1","title":"Anything from a source","url":"https://example.com/head","aliases":[]}
        data={"session_start":self.at.isoformat(),"companies":{"rows":[{"ticker":t,"weight":1/30} for t in self.roster]},"documents":[d],"headline_only":[head]}
        full,ds,hs,cur,n=h.incremental_packet(data,[d],[head],None,{})
        self.assertEqual(full,data);self.assertEqual(n,0)
        cur["id"]="old"
        prior={"id":"old","asof":self.at.isoformat(),"direction":"NO_DATA","risk":"HIGH","headline":"Test","reason":"Test","evidence":{"assessments":[{"ticker":t} for t in self.roster],"active_events":[{"event_key":d["key"]}]}}
        fresh={**head,"id":"H2","title":"New source report"}
        pack,ds,hs,cur,n=h.incremental_packet(data,[d],[head,fresh],prior,cur)
        self.assertEqual(ds,[d]);self.assertEqual(hs,[fresh]);self.assertEqual(n,1)
        self.assertTrue(pack["companies"]["unchanged"])
        full,ds,hs,cur,n=h.incremental_packet(data,[d],[head,fresh],prior,{**cur,"id":"old"},True)
        self.assertEqual(hs,[head,fresh]);self.assertEqual(n,0)
if __name__=="__main__":unittest.main()
