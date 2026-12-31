import unittest
from unittest.mock import patch,Mock
from datetime import datetime,timedelta,timezone
from monitor import impulse as p,api_monitor as m
from monitor.market import lead_contracts

def assessment(ticker,d="UP",n=3,key="e",fundamental=None):
    f=fundamental or d
    strength=lambda x:n if x in ("UP","DOWN") else 0 if x=="NEUTRAL" else None
    return {"ticker":ticker,"fundamental":f,"daily":d,"combined":d,
            "fundamental_impact":strength(f),"daily_impact":strength(d),"combined_impact":strength(d),
            "fundamental_reason":"documented background","daily_reason":"verified event","combined_reason":"net effect",
            "impulse_event_key":key if d in ("UP","DOWN") else None,"event_keys":[key] if d in ("UP","DOWN") else []}
class ImpulseTests(unittest.TestCase):
    def setUp(self):
        self.t=datetime(2026,12,21,12,tzinfo=timezone.utc)
        self.at=self.t+timedelta(minutes=50)
        self.sym=lead_contracts(self.at)["YM=F"]
        self.events=[{"event_key":"e","fact_time":self.t.isoformat(),"fact_time_precision":"TIMESTAMP"}]
        self.aa=[assessment("A"),assessment("B"),assessment("C","NEUTRAL",0)]
        self.weights={"A":.3,"B":.25,"C":.45}
    def bars(self,early=100.3,later=100.3,skip=None):
        rows=[]
        for i in range(0,51,5):
            if i==skip:continue
            val=100 if i==0 else early if i<=15 else later
            rows.append({"symbol":self.sym,"bar_end":(self.t+timedelta(minutes=i)).isoformat(),"price":val})
        return rows
    def test_equal_breadth_different_strength(self):
        aa=[assessment("A","UP",1),assessment("B","DOWN",3),assessment("C","NEUTRAL",0)]
        w={"A":.4,"B":.4,"C":.2}
        scores=p.scores(aa,w)
        self.assertAlmostEqual(scores["combined"]["net"],.4/3-.4)
        self.assertTrue(p.supports("DOWN",scores))
        self.assertFalse(p.supports("UP",scores))
    def test_unknown_is_full_adverse_bound(self):
        aa=[assessment("A","UP",1),assessment("B","UNKNOWN",None)]
        w={"A":.7,"B":.3}
        scores=p.scores(aa,w)
        self.assertAlmostEqual(scores["combined"]["net"],.7/3)
        self.assertAlmostEqual(scores["combined"]["unknown_bound"],.3)
        self.assertFalse(p.supports("UP",scores))
    def test_validate_rejects_missing_invalid_and_invented_impacts(self):
        p.validate_scores(self.aa,self.events)
        for changes in ({"daily_impact":True},{"daily_impact":4},{"daily_impact":0},{"impulse_event_key":"fake"}):
            with self.subTest(changes=changes):
                with self.assertRaises(RuntimeError):p.validate_scores([{**self.aa[0],**changes}],self.events)
        with self.assertRaises(RuntimeError):p.validate_scores([{k:v for k,v in self.aa[0].items() if k!="combined_impact"}],self.events)
        with self.assertRaises(RuntimeError):p.validate_scores([{**self.aa[2],"daily_impact":1}],self.events)
    def test_absorption_requires_material_early_reaction_and_flat_followthrough(self):
        result=p.observe_reaction(self.bars(),self.t.isoformat(),self.at.isoformat(),self.sym,"UP")
        self.assertEqual(result["status"],"POSSIBLY_ABSORBED")
        self.assertEqual(result["factor"],.5)
        self.assertAlmostEqual(result["current_pct"],.3)
        self.assertEqual(p.observe_reaction(self.bars(later=100.6),self.t,self.at,self.sym,"UP")["status"],"CONTINUING_REACTION")
        self.assertEqual(p.observe_reaction(self.bars(early=100.05,later=100.08),self.t,self.at,self.sym,"UP")["status"],"NO_CLEAR_REACTION")
    def test_reversal_and_retracement(self):
        for later,expected in ((99.6,"OPPOSITE_REACTION"),(100.1,"RETRACED_REACTION")):
            self.assertEqual(p.observe_reaction(self.bars(later=later),self.t,self.at,self.sym,"UP")["status"],expected)
        self.assertEqual(p.observe_reaction(self.bars(early=99.7,later=99.7),self.t,self.at,self.sym,"DOWN")["status"],"POSSIBLY_ABSORBED")
    def test_missing_time_gaps_stale_future_contract(self):
        self.assertEqual(p.observe_reaction(self.bars(skip=5),self.t,self.at,self.sym,"UP")["status"],"NONCONTIGUOUS_BARS")
        self.assertEqual(p.observe_reaction(self.bars(),self.t,self.at+timedelta(minutes=26),self.sym,"UP")["status"],"STALE_OR_MISSING_PRICE")
        self.assertEqual(p.observe_reaction(self.bars(),self.t,self.at,"YM=F","UP")["status"],"UNAVAILABLE_CONTRACT")
        self.assertEqual(p.observe_reaction(self.bars(),self.t+timedelta(hours=1),self.at,self.sym,"UP")["status"],"UNAVAILABLE_EVENT_TIME")
        self.assertEqual(p.observe_reaction(self.bars(),self.t,self.t+timedelta(minutes=10),self.sym,"UP")["status"],"WAITING_POST_EVENT_BARS")
    def test_choose_dominant_and_avoid_overlap_or_date_only(self):
        chosen,status=p.choose_event(self.aa,self.weights,self.events,"UP")
        self.assertEqual(status,"OK")
        self.assertEqual(chosen["event_key"],"e")
        self.assertEqual(p.choose_event(self.aa,self.weights,[{**self.events[0],"fact_time_precision":"DATE"}],"UP")[1],"PUBLICATION_TIME_UNKNOWN")
        aa=[*self.aa[:2],assessment("C","DOWN",1,"other")]
        events=[*self.events,{"event_key":"other","fact_time":(self.t+timedelta(minutes=5)).isoformat(),"fact_time_precision":"TIMESTAMP"}]
        self.assertEqual(p.choose_event(aa,self.weights,events,"UP")[1],"OVERLAPPING_EVENTS")
        self.assertEqual(p.choose_event([assessment("A"),assessment("B","NEUTRAL"),assessment("C","NEUTRAL")],self.weights,self.events,"UP")[1],"NO_DOMINANT_INDEX_EVENT")
    def test_attenuation_changes_only_linked_same_direction_and_not_fundamental(self):
        raw=p.scores(self.aa,self.weights)
        adjusted=p.scores(self.aa,self.weights,"e",.5,"UP")
        self.assertAlmostEqual(adjusted["daily"]["net"],raw["daily"]["net"]/2)
        self.assertAlmostEqual(adjusted["combined"]["net"],raw["combined"]["net"]/2)
        self.assertEqual(adjusted["fundamental"],raw["fundamental"])
        aa=[{**self.aa[0],"combined":"DOWN"},*self.aa[1:]]
        self.assertAlmostEqual(p.scores(aa,self.weights,"e",.5,"UP")["combined"]["down"],.3)
    def signal(self):
        return {"id":"s","asof":self.t.isoformat(),"direction":"UP","risk":"LOW","strength":"STRONG",
                "evidence":{"methodology":p.VERSION,"assessments":self.aa,"index_weights":self.weights,"active_events":self.events}}
    def test_reaction_suspends_not_reverses_and_is_sticky(self):
        db=Mock();signal=self.signal();state={}
        def put(db,k,v):state.update(v)
        with patch.object(p,"load_reaction",return_value={"status":"OPPOSITE_REACTION","current_pct":-.4}),patch.object(p.sources,"state",side_effect=lambda *a:state),patch.object(p.sources,"put",side_effect=put):
            first=p.refresh(db,signal,self.at)
        self.assertEqual(first["effective_direction"],"NO_DATA")
        self.assertEqual(len(state["history"]),1)
        with patch.object(p,"load_reaction",return_value={"status":"CONTINUING_REACTION","current_pct":.6}),patch.object(p.sources,"state",side_effect=lambda *a:state),patch.object(p.sources,"put",side_effect=put):
            second=p.refresh(db,signal,self.at+timedelta(minutes=15))
            third=p.refresh(db,{**signal,"id":"s2","asof":(self.at+timedelta(minutes=30)).isoformat()},self.at+timedelta(minutes=30))
        self.assertEqual(second["effective_direction"],"NO_DATA")
        self.assertTrue(second["suspended_until_new_analysis"])
        self.assertEqual(third["effective_direction"],"UP")
    def test_legacy_not_fabricated_and_weak_after_absorption(self):
        db=Mock()
        self.assertEqual(p.reaction_state(db,{"id":"old","direction":"UP","evidence":{"methodology":"api_information_v1"}},self.at)["status"],"AWAITING_WEIGHTED_ANALYSIS")
        aa=[assessment("A"),assessment("B"),assessment("C","UNKNOWN",None)]
        sig={**self.signal(),"evidence":{**self.signal()["evidence"],"assessments":aa}}
        with patch.object(p,"load_reaction",return_value={"status":"POSSIBLY_ABSORBED","factor":.5}):
            state=p.reaction_state(db,sig,self.at)
        self.assertEqual(state["effective_direction"],"NO_DATA")
        self.assertGreater(state["raw_scores"]["combined"]["net"],state["raw_scores"]["combined"]["unknown_bound"])
        self.assertLess(state["adjusted_scores"]["combined"]["net"],state["adjusted_scores"]["combined"]["unknown_bound"])
    def test_market_observation_checks_unconfirmed_daily_pressure_without_promoting(self):
        aa=[assessment("A","DOWN"),assessment("B","DOWN"),assessment("C","UNKNOWN",None)]
        signal={**self.signal(),"direction":"NO_DATA","strength":"UNKNOWN","risk":"HIGH",
                "evidence":{**self.signal()["evidence"],"assessments":aa}}
        observed=p.observed_change(self.bars(later=100.4),self.t,self.at,self.sym)
        self.assertEqual(observed["status"],"OK")
        self.assertAlmostEqual(observed["pct"],.4)
        with patch.object(p,"load_reaction",return_value={"status":"NO_CLEAR_REACTION"}) as check:
            state=p.reaction_state(Mock(),signal,self.at,market={"last_hour":observed})
        check.assert_called_once()
        self.assertEqual(state["information_direction"],"DOWN")
        self.assertEqual(state["market_comparison"]["status"],"OPPOSITE")
        self.assertEqual(state["effective_direction"],"NO_DATA")
        aligned={**observed,"pct":-.4}
        with patch.object(p,"load_reaction",return_value={"status":"ALIGNED_REACTION"}):
            state=p.reaction_state(Mock(),signal,self.at,market={"last_hour":aligned})
        self.assertEqual(state["market_comparison"]["status"],"ALIGNED")
        self.assertEqual(state["effective_direction"],"NO_DATA")

    def test_aggregate_contradiction_even_without_unique_event(self):
        observation={"status":"OK","pct":-.4}
        with patch.object(p,"choose_event",return_value=(None,"OVERLAPPING_EVENTS")):
            state=p.reaction_state(Mock(),self.signal(),self.at,market={"last_hour":observation})
        self.assertEqual(state["status"],"OVERLAPPING_EVENTS")
        self.assertEqual(state["market_comparison"]["status"],"OPPOSITE")
        self.assertEqual(state["effective_direction"],"NO_DATA")
        self.assertEqual(state["risk"],"HIGH")

    def test_market_observation_only_uses_completed_fresh_same_contract_bars(self):
        bars=self.bars(later=100.4)
        self.assertEqual(p.observed_change(bars,self.t,self.at+timedelta(minutes=26),self.sym)["status"],"STALE_OR_MISSING_PRICE")
        self.assertEqual(p.observed_change(bars,self.t-timedelta(minutes=6),self.at,self.sym)["status"],"MISSING_BASELINE")
        self.assertEqual(p.observed_change(bars,self.t,self.at,"YM=F")["status"],"UNAVAILABLE_WINDOW")
        self.assertEqual(p.compare_market({"last_hour":{"status":"STALE_OR_MISSING_PRICE"}},"DOWN")["status"],"UNAVAILABLE")

    def test_revised_market_comparison_uses_combined_not_daily(self):
        aa=[{**a,"daily":"DOWN","daily_impact":1,"event_keys":["e"],"impulse_event_key":"e","combined":"UP","combined_impact":2} for a in self.aa]
        sig={**self.signal(),"evidence":{**self.signal()["evidence"],"assessments":aa,"scoring_method":p.scoring.METHOD}}
        with patch.object(p,"choose_event") as choose:
            result=p.reaction_state(Mock(),sig,self.at,market={"last_hour":{"status":"OK","pct":.4}})
        choose.assert_not_called()
        self.assertEqual(result["market_comparison"]["status"],"ALIGNED")
        self.assertEqual(result["market_comparison"]["direction"],"UP")
        self.assertEqual(result["effective_direction"],"UP")
    def test_current_policy_compares_price_to_daily_pressure_not_combined(self):
        aa=[{**a,"daily":"DOWN","daily_impact":1,"event_keys":["e"],"impulse_event_key":"e","combined":"UP","combined_impact":2} for a in self.aa]
        sig={**self.signal(),"direction":"NEUTRAL","asof":self.t.isoformat(),"evidence":{**self.signal()["evidence"],"assessments":aa,"scoring_method":p.scoring.METHOD,"signal_policy":p.scoring.SESSION_POLICY}}
        old={"information_direction":"DOWN","bias_since":self.t.isoformat(),"signal_policy":p.scoring.SESSION_POLICY}
        market={"bias_anchor":self.t.isoformat(),"since_bias":{"status":"OK","pct":-.12},"last_hour":{"status":"OK","pct":-.02}}
        with patch.object(p,"load_reaction",return_value={"status":"NO_CLEAR_REACTION"}):
            result=p.reaction_state(Mock(),sig,self.at+timedelta(hours=1),market,old)
        self.assertEqual(result["market_comparison"]["status"],"ALIGNED")
        self.assertEqual(result["market_comparison"]["direction"],"DOWN")
        self.assertEqual(result["information_direction"],"DOWN")
        self.assertEqual(result["raw_scores"],result["adjusted_scores"])
        self.assertEqual(p.bias_anchor(sig,old,self.at),self.t)
        self.assertEqual(p.information_direction({**sig,"evidence":{**sig["evidence"],"weighted_impact":{"daily":{"net":-.01,"unknown_bound":.05}}}}),None)
    def test_current_policy_does_not_reuse_old_combined_anchor(self):
        sig={**self.signal(),"asof":self.at.isoformat(),"evidence":{**self.signal()["evidence"],"signal_policy":p.scoring.SESSION_POLICY}}
        old={"information_direction":"UP","bias_since":self.t.isoformat(),"signal_policy":"documented_active_v1"}
        self.assertEqual(p.bias_anchor(sig,old,self.at),self.at)
    def test_revised_possible_absorption_does_not_invent_haircut(self):
        sig={**self.signal(),"evidence":{**self.signal()["evidence"],"scoring_method":p.scoring.METHOD}}
        with patch.object(p,"load_reaction",return_value={"status":"POSSIBLY_ABSORBED","factor":.5}):
            state=p.reaction_state(Mock(),sig,self.at,market={"last_hour":{"status":"OK","pct":.4}})
        self.assertEqual(state["raw_scores"],state["adjusted_scores"])
        self.assertEqual(state["effective_direction"],"UP")
    def test_cumulative_opposition_survives_aligned_hour(self):
        # A cumulative rise opposes a bearish bias even during a small correction.
        obs={"since_bias":{"status":"OK","pct":.32},"last_hour":{"status":"OK","pct":-.02}}
        r=p.compare_market(obs,"DOWN")
        self.assertEqual(r["status"],"OPPOSITE")
        self.assertEqual(r["window"],"since_bias")
        self.assertTrue(r["cumulative_opposition"])

    def test_recent_opposition_with_aligned_cumulative_reaction_is_mixed(self):
        r=p.compare_market({"since_bias":{"status":"OK","pct":.32},"last_hour":{"status":"OK","pct":-.02}},"UP")
        self.assertEqual(r["status"],"MIXED")
        self.assertFalse(r["material_opposition"])

    def test_new_documented_material_surprise_can_start_new_window(self):
        old={"information_direction":"UP","bias_since":self.t.isoformat(),"analysis_id":"old",
             "assessed_at":self.t.isoformat(),"signal_event_keys":["oldfact"]}
        event_at=self.t+timedelta(minutes=30)
        sig={**self.signal(),"asof":self.at.isoformat(),"evidence":{
             **self.signal()["evidence"],"signal_policy":"documented_active_v1","signal_basis":"ACTIVE",
             "signal_event_keys":["e"],"assessments":[{**a,"activity":"NEW_SURPRISE"} for a in self.aa],
             "active_events":[{"event_key":"e","fact_time":event_at.isoformat(),"fact_time_precision":"TIMESTAMP"}]}}
        self.assertEqual(p.bias_anchor(sig,old,self.at),event_at)
        # Repeated/carry-forward fact never restarts memory.
        self.assertEqual(p.bias_anchor(sig,{**old,"signal_event_keys":["e"]},self.at),self.t)

    def test_bias_anchor_persists_across_analysis_ids_not_days_or_signs(self):
        at=self.at+timedelta(hours=2)
        old={"information_direction":"UP","bias_since":self.t.isoformat()}
        sig={**self.signal(),"id":"new","asof":self.at.isoformat()}
        self.assertEqual(p.bias_anchor(sig,old,at),self.t)
        self.assertEqual(p.bias_anchor({**sig,"direction":"DOWN"},old,at),self.at)
        self.assertIsNone(p.bias_anchor(sig,old,at+timedelta(days=1)))

    def test_current_policy_suspends_even_nonmaterial_conflicting_cumulative_move(self):
        anchor=self.t
        sig={**self.signal(),"id":"new","asof":self.at.isoformat(),"evidence":{
            **self.signal()["evidence"],"signal_policy":"documented_active_v1","scoring_method":p.scoring.METHOD}}
        old={"information_direction":"UP","bias_since":anchor.isoformat()}
        market={"bias_anchor":anchor.isoformat(),"since_bias":{"status":"OK","pct":-.12},
                "last_hour":{"status":"OK","pct":.02}}
        with patch.object(p,"load_reaction",return_value={"status":"NO_CLEAR_REACTION"}):
            result=p.reaction_state(Mock(),sig,self.at+timedelta(hours=1),market,old)
        self.assertEqual(result["effective_direction"],"NO_DATA")
        self.assertEqual(result["market_comparison"]["window"],"since_bias")
        self.assertFalse(result["market_comparison"]["material_opposition"])

    def test_missing_cumulative_does_not_clear_previous_contradiction(self):
        anchor=self.t
        sig={**self.signal(),"id":"new","asof":self.at.isoformat(),"evidence":{
            **self.signal()["evidence"],"signal_policy":"documented_active_v1","scoring_method":p.scoring.METHOD}}
        old={"information_direction":"UP","bias_since":anchor.isoformat(),
             "market_comparison":{"status":"OPPOSITE","window":"since_bias","observation":{"status":"OK","pct":-.12,"symbol":"OANDA:US30USD"}}}
        market={"bias_anchor":anchor.isoformat(),"since_bias":{"status":"MISSING_BASELINE"},
                "last_hour":{"status":"OK","pct":.02}}
        with patch.object(p,"load_reaction",return_value={"status":"NO_CLEAR_REACTION"}):
            result=p.reaction_state(Mock(),sig,self.at+timedelta(hours=1),market,old)
        self.assertEqual(result["effective_direction"],"NO_DATA")
        self.assertTrue(result["market_comparison"]["carried_opposition"])

    def test_validation_all_30_and_weighted_output(self):
        tickers=[f"T{i:02}" for i in range(30)]
        fund={"roster":tickers,"rows":[{"ticker":x,"weight":1/30} for x in tickers]}
        aa=[assessment(x) for x in tickers]
        result={"assessments":aa,"direction":"UP","risk":"LOW","strength":"STRONG","headline":"test","reason":"test","fundamental_summary":"test","daily_summary":"test","invalidation":"test","change_event_keys":["e"]}
        rows,breadth,weighted=m.validate_analysis(result,fund,self.events)
        self.assertEqual(len(rows),30)
        self.assertAlmostEqual(weighted["combined"]["net"],1)
        self.assertTrue(p.supports("UP",weighted))
        with self.assertRaises(RuntimeError):m.validate_analysis({**result,"assessments":aa[:-1]},fund,self.events)
    def test_analysis_stores_no_data_when_proposed_direction_fails_guard(self):
        tickers=[f"T{i:02}" for i in range(30)]
        fund={"roster":tickers,"rows":[{"ticker":x,"weight":1/30} for x in tickers],"day":"2026-12-21","weight_date":"2026-12-18"}
        result={"assessments":[assessment(x,key="V0") for x in tickers],"direction":"DOWN","risk":"LOW","strength":"STRONG","headline":"test","reason":"test","fundamental_summary":"test","daily_summary":"test","invalidation":"test","change_event_keys":["V0"]}
        db=Mock();written=[]
        db.upsert.side_effect=lambda table,rows,**kw:written.extend(rows)
        db.get.side_effect=lambda table,params:[{"id":written[-1]["id"],"direction":written[-1]["direction"]}]
        with patch.object(m,"api_request",return_value=(result,set())),patch.object(m,"compact_fund_for_ai",return_value={}),patch.object(m,"stage_remaining",return_value=.60):
            record=m.analyze(db,fund,{},self.events,["e"],None,{},{},"hash")
        self.assertEqual(record["direction"],"NO_DATA")
        self.assertEqual(record["evidence"]["proposed_direction"],"DOWN")
        self.assertEqual(record["evidence"]["methodology"],p.VERSION)
        self.assertAlmostEqual(record["evidence"]["weighted_impact"]["combined"]["net"],1)
if __name__=="__main__":unittest.main()
