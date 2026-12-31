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
        self.assertEqual(h.MAX_OUTPUT,16000)
        self.assertEqual(h.INCREMENTAL_MAX_OUTPUT,14000)
    def test_all_new_and_changed_information_reaches_model(self):
        d={**self.docs[0],"aliases":[]}
        head={"id":"H1","title":"Anything from a source","url":"https://example.com/head","aliases":[]}
        data={"session_start":self.at.isoformat(),"companies":{"rows":[{"ticker":t,"weight":1/30} for t in self.roster]},"documents":[d],"headline_only":[head]}
        full,ds,hs,cur,n=h.incremental_packet(data,[d],[head],None,{})
        self.assertEqual(full,data);self.assertEqual(n,0)
        cur["id"]="old"
        prior={"id":"old","asof":self.at.isoformat(),"direction":"NO_DATA","risk":"HIGH","headline":"Test","reason":"Test","evidence":{"assessments":[{"ticker":t,"fundamental":"UP","fundamental_impact":1,"fundamental_reason":"Wzrost EPS","daily":"DOWN","daily_impact":3,"combined":"DOWN","combined_impact":2,"daily_reason":"PRIOR_DAILY_SENTINEL"} for t in self.roster],"active_events":[{"event_key":d["key"]}]}}
        fresh={**head,"id":"H2","title":"New source report"}
        pack,ds,hs,cur,n=h.incremental_packet(data,[d],[head,fresh],prior,cur)
        self.assertEqual(ds,[d]);self.assertEqual(hs,[fresh]);self.assertEqual(n,1)
        self.assertTrue(pack["companies"]["unchanged"])
        self.assertEqual(pack["companies"]["rows"][0],{"ticker":self.roster[0],"weight":1/30,"f":1,"fr":"Wzrost EPS"})
        self.assertNotIn("previous_complete_analysis",pack)
        self.assertNotIn("PRIOR_DAILY_SENTINEL",str(pack))
        self.assertNotIn("combined_impact",str(pack))
        self.assertNotIn("daily_impact",str(pack))
        self.assertNotIn("NO_DATA",str(pack))
        self.assertEqual(pack["source_packet_mode"],"INCREMENTAL")
        full,ds,hs,cur,n=h.incremental_packet(data,[d],[head,fresh],prior,{**cur,"id":"old"},True)
        self.assertEqual(hs,[head,fresh]);self.assertEqual(n,0)
    def test_retains_earlier_citations_even_after_latest_model_drops_them(self):
        d={**self.docs[0],"aliases":[]}
        counter={**d,"id":"D1","key":"earlier-counterfact","text":"Countervailing material source text"}
        unreferenced={**d,"id":"D2","key":"uncited","text":"Earlier unreferenced source"}
        data={"session_start":self.at.isoformat(),"companies":h.fundamentals(self.fund)}
        prev={"id":"old","evidence":{"assessments":[{"ticker":t,"daily":"DOWN","fundamental":"UP","fundamental_impact":1,"fundamental_reason":"EPS"} for t in self.roster],"active_events":[{"event_key":"real"}]}}
        _,_,_,cursor,_=h.incremental_packet(data,[d,counter,unreferenced],[],None,{})
        cursor=h.retain_sources({**cursor,"id":"old","version":h.LEGACY_PACKET_VERSION},[{"evidence":{"active_events":[{"event_key":"earlier-counterfact"}]}}])
        fresh={**unreferenced,"id":"D3","key":"new","text":"New complete source"}
        packet,selected,_,state,reused=h.incremental_packet(data,[d,counter,unreferenced,fresh],[],prev,cursor)
        self.assertEqual([x["id"] for x in selected],["D0","D1","D3"])
        self.assertEqual(reused,1)
        self.assertEqual(state["retained_doc_keys"],["earlier-counterfact","real"])
        self.assertNotIn("previous_complete_analysis",packet)
        next_day={**data,"session_start":(self.at+timedelta(days=1)).isoformat()}
        _,ds,_,new_state,_=h.incremental_packet(next_day,[d,counter,unreferenced,fresh],[],prev,cursor)
        self.assertEqual(len(ds),4)
        self.assertNotIn("retained_doc_keys",new_state)

    def test_comparison_is_local_and_tracks_changed_grades(self):
        out,_,impact,_,_=h.normalize(self.result,self.fund,self.docs,[],self.policy)
        prev={"asof":self.at.isoformat(),"evidence":{"signal_policy":h.SIGNAL_POLICY,"weight_date":"2026-12-22","weighted_impact":{"daily":{"net":-.5}},"assessments":[{**a} for a in out["assessments"]]}}
        prior_row=prev["evidence"]["assessments"][0];prior_row.update(daily="NEUTRAL",daily_impact=0)
        change=h.pressure_change(prev,out,impact,"2026-12-22")
        self.assertEqual(change["changed_tickers"],[self.roster[0]])
        self.assertAlmostEqual(change["delta"],impact["daily"]["net"]+.5)
        self.assertFalse(change["weights_changed"])
        self.assertTrue(h.pressure_change(prev,out,impact,"2026-12-23")["weights_changed"])
        self.assertEqual(prior_row["daily"],"NEUTRAL")
        self.assertIsNone(h.pressure_change(None,out,impact,"2026-12-23"))

    def test_compact_schema_restores_unchanged_fundamentals_without_model_echo(self):
        fields=h.schema(self.roster,self.docs,[],True)["schema"]["$defs"]["row"]["required"]
        self.assertNotIn("f",fields);self.assertNotIn("fr",fields)
        self.assertTrue(all(k in fields for k in ("d","c","dr","cr","evidence","impulse","activity","basis","blockers")))
        full=h.schema(self.roster,self.docs,[])["schema"]["$defs"]["row"]["required"]
        self.assertIn("f",full);self.assertIn("fr",full)
        companies={"unchanged":True,"rows":[{"ticker":t,"f":1,"fr":"EPS +5%"} for t in self.roster]}
        for row in self.result["rows"].values():row.pop("f");row.pop("fr")
        result=h.restore_unchanged_fundamentals(self.result,companies)
        out,w,impact,events,missing=h.normalize(result,self.fund,self.docs,[],self.policy)
        self.assertEqual(len(out["assessments"]),30)
        self.assertEqual(out["direction"],"DOWN")
        self.assertTrue(all(a["fundamental_reason"]=="EPS +5%" for a in out["assessments"]))

    def test_output_budget_uses_exact_input_and_never_undersizes(self):
        # Actual 18:02 ledger: input 106502, former response exhausted 10k.
        from monitor import api_billing
        n=106502;limit=h.INCREMENTAL_MAX_OUTPUT
        body={"max_output_tokens":limit,"input":"unchanged source evidence"}
        prepared=(body,True,n,"provider_exact",api_billing.reserve(h.MODEL,n,limit,uncached=True))
        self.assertEqual(h.fit_output_budget(prepared,.75),prepared)
        # Fit an existing tighter reservation without dropping any input.
        fitted=h.fit_output_budget(prepared,.35000)
        self.assertGreaterEqual(fitted[0]["max_output_tokens"],h.MIN_SAFE_OUTPUT)
        self.assertLess(fitted[0]["max_output_tokens"],limit)
        self.assertEqual(fitted[0]["input"],body["input"])
        self.assertLessEqual(fitted[-1],.35)
        self.assertGreater(api_billing.reserve(h.MODEL,n,fitted[0]["max_output_tokens"]+1,uncached=True),.35)
        self.assertIsNone(h.fit_output_budget(prepared,.30))

if __name__=="__main__":unittest.main()
