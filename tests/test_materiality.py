import unittest
from unittest.mock import patch, Mock
from contextlib import ExitStack
from monitor import api_monitor as m
from monitor import materiality

class MaterialityTests(unittest.TestCase):
    def setUp(self):
        clock=patch.object(m.analysis_window,'is_open',return_value=True)
        clock.start();self.addCleanup(clock.stop)
        self.db=Mock()
        self.db.call.return_value=.20
        self.state={}
        self.fund={"rows":[{"ticker":"AAPL","weight":1.0}]}
        self.prev={"id":"signal-1","direction":"NO_DATA","reason":"Unresolved oil supply","evidence":{}}
        self.a={"event_key":"a","verified_fact":"New verified company fact"}
        self.b={"event_key":"b","verified_fact":"New verified material update"}
        self.block={"event_key":"c","status":"unverified","payload":{"title":"Oil supply","priority":"H"}}
        self.hold={"action":"HOLD","basis":"NO_MATERIAL_CHANGE","reason":"No material change","evidence_keys":[],"blocking_keys":["c"]}
    def provider(self,verdict):
        def answer(db,model,stage,prompt,payload,*args):
            ev={x["id"]:x for x in payload["verified_facts"]}
            # Fixture facts have stable keys a,b,c; map through their
            # sorted ordering, matching the production alias assignment.
            keys=sorted(verdict.get("evidence_keys",[]))
            # For these fixtures, a is E0, b is E1; a sole c is E0.
            lookup={k:f"E{i}" for i,k in enumerate(sorted(set(keys)|({"a"} if len(ev)>len(keys) else set())))}
            ids=[lookup[k] for k in keys]
            return ({**{k:v for k,v in verdict.items() if k not in ("evidence_keys","blocking_keys")},
                     "evidence_ids":ids,"blocking_ids":["B0"] if verdict.get("blocking_keys") else []},set())
        return answer
    def gate(self,active,new,reviews,verdict,delta=None):
        with patch.object(m,"control",side_effect=lambda db,k:self.state.get(k)),patch.object(m,"set_control",side_effect=lambda db,k,v:self.state.update({k:v})),patch.object(m,"api_request",side_effect=self.provider(verdict)) as api:
            result,state,cached=m.materiality_gate(self.db,self.fund,self.prev,active,new,reviews,delta or {},"fp",{})
        return result,state,cached,api.call_count
    def test_hold_cached_and_accumulates_verified_facts(self):
        v,s,c,n=self.gate([self.a],[self.a],[self.block],self.hold)
        self.assertEqual((v["action"],c,n),("HOLD",False,1))
        v,s,c,n=self.gate([self.a],[],[self.block],self.hold)
        self.assertEqual((v["action"],c,n),("HOLD",True,0))
        up={"action":"ANALYZE","basis":"NEW_EVIDENCE","reason":"Combined material change","evidence_keys":["a","b"],"blocking_keys":["c"]}
        v,s,c,n=self.gate([self.a,self.b],[self.b],[self.block],up)
        self.assertEqual((v["action"],c,n),("ANALYZE",False,1))
        self.assertEqual(s["held_keys"],["a","b"])
        v,s,c,n=self.gate([self.a,self.b],[self.b],[self.block],up)
        self.assertEqual((v["action"],c,n),("ANALYZE",True,0))
    def test_blocker_resolution_requires_explicit_review(self):
        self.gate([self.a],[self.a],[self.block],self.hold)
        self.assertEqual(materiality.resolved_blockers(["c"],[]),[])
        self.assertEqual(materiality.resolved_blockers(["c"],[{**self.block,"status":"duplicate"}]),[])
        confirmed={**self.block,"status":"irrelevant"}
        up={"action":"ANALYZE","basis":"BLOCKER_RESOLVED","reason":"Blocking report ruled out","evidence_keys":["a"],"blocking_keys":[]}
        v,s,c,n=self.gate([self.a],[],[confirmed],up)
        self.assertEqual(v["basis"],"BLOCKER_RESOLVED")
        self.assertEqual(s["resolved_blockers"],[{"event_key":"c","status":"irrelevant"}])
        v,s,c,n=self.gate([self.a],[],[confirmed],up)
        self.assertTrue(c);self.assertEqual(n,0)
    def test_false_escalation_is_rejected(self):
        for basis in ("NO_MATERIAL_CHANGE","NEW_EVIDENCE","FUNDAMENTAL_CHANGE","BLOCKER_RESOLVED"):
            with self.assertRaises(RuntimeError):
                materiality.validate_verdict({"action":"ANALYZE","basis":basis,"reason":"x","evidence_keys":[],"blocking_keys":[]},set(),set())
        with self.assertRaises(RuntimeError):
            materiality.validate_verdict({**self.hold,"blocking_keys":["invented"]},set(),{"c"})
    def test_initial_no_data_can_track_blockers_without_sol(self):
        v,s,c,n=self.gate([self.a],[],[self.block],self.hold)
        self.assertEqual((v["action"],n),("HOLD",1))
        self.assertEqual(s["blocking_keys"],["c"])
    def test_run_monitor_hold_does_not_call_sol_or_roster(self):
        self.state={"activation":{"enabled":True}}
        fund={"day":m.now().astimezone(m.NY).date().isoformat(),"rows":[{"ticker":"AAPL","weight":1.0}]}
        row={"event_key":"a","status":"verified","published_at":m.stamp(),"payload":{"verified_fact":"minor verified development","affected":["AAPL"]}}
        verdict={**self.hold,"blocking_keys":[]}
        self.db.get.return_value=[]
        self.db.rpc.return_value=1
        with ExitStack() as st:
            st.enter_context(patch.object(m,"get_fundamentals",return_value=fund))
            st.enter_context(patch.object(m,"control",side_effect=lambda db,k:self.state.get(k)))
            st.enter_context(patch.object(m,"set_control",side_effect=lambda db,k,v:self.state.update({k:v})))
            st.enter_context(patch.object(m.sources,"state",return_value={}))
            st.enter_context(patch.object(m.macro_watch,"reserved_budget",return_value=0))
            st.enter_context(patch.object(m,"latest",side_effect=lambda db,table,*a: self.prev if table=="api_signals" else {"summary":{"feed_health":{"x":"OK"}}} if table=="api_monitor_runs" else None))
            st.enter_context(patch.object(m,"collect_candidates",return_value=([],[row])))
            st.enter_context(patch.object(m,"resolve_verified_groups",side_effect=lambda db,rs:rs))
            mark=st.enter_context(patch.object(m,"mark_processed"))
            api=st.enter_context(patch.object(m,"api_request",side_effect=self.provider(verdict)))
            sol=st.enter_context(patch.object(m,"analyze"))
            roster=st.enter_context(patch.object(m,"verify_roster"))
            status,report=m.run_monitor(self.db,"market",collect=False)
        self.assertEqual(report["analysis"],"MATERIALITY_HOLD",report)
        sol.assert_not_called();roster.assert_not_called()
        self.assertEqual(api.call_count,1)
        self.assertEqual(api.call_args.args[2],"materiality_gate")
        self.assertEqual(mark.call_args.args[1],["a"])
        self.assertEqual(self.state["materiality_gate"]["held_keys"],["a"])
        self.assertFalse(any(c.args[0]=="api_signals" for c in self.db.upsert.call_args_list))
    def test_budget_recovery_reaches_gate_and_sol_with_0555_remaining(self):
        # Reproduce the production failure: $0.555220 remaining, stale BLS
        # calendar, earlier Sol reservation $0.50609, one unresolved blocker.
        self.state={"activation":{"enabled":True},
                    "materiality_gate":{"previous_id":"signal-1","blocking_keys":["c"],"held_keys":[]}}
        fund={"day":m.now().astimezone(m.NY).date().isoformat(),"rows":[{"ticker":"AAPL","weight":1.0}]}
        row={**self.block,"published_at":m.stamp(),"event_id":"id-c","payload":{**self.block["payload"],"source_type":"NEWS","feed":"test"}}
        updated={**row,"status":"verified","payload":{**row["payload"],"verified_fact":"Material confirmed update","affected":["AAPL"]}}
        verdict={"action":"ANALYZE","basis":"NEW_EVIDENCE","reason":"Material confirmed update","evidence_keys":["c"],"blocking_keys":[]}
        self.db.rpc.return_value=.555220
        self.db.get.return_value=[{"reserve_usd":.50609}]
        with ExitStack() as st:
            st.enter_context(patch.object(m,"get_fundamentals",return_value=fund))
            st.enter_context(patch.object(m,"control",side_effect=lambda db,k:self.state.get(k)))
            st.enter_context(patch.object(m,"set_control",side_effect=lambda db,k,v:self.state.update({k:v})))
            st.enter_context(patch.object(m.sources,"state",side_effect=lambda db,k:{"health":{"BLS":"STALE_MIRROR"},"entries":[]} if k==m.macro_watch.CAL_KEY else {}))
            st.enter_context(patch.object(m,"latest",side_effect=lambda db,table,*a: self.prev if table=="api_signals" else {"summary":{"feed_health":{"x":"OK"}}} if table=="api_monitor_runs" else None))
            st.enter_context(patch.object(m,"collect_candidates",return_value=([],[row])))
            st.enter_context(patch.object(m,"resolve_verified_groups",side_effect=lambda db,rs:rs))
            st.enter_context(patch.object(m,"save_reviews"))
            st.enter_context(patch.object(m,"mark_processed"))
            st.enter_context(patch.object(m.sources,"official_direct_evidence",return_value=[]))
            verify=st.enter_context(patch.object(m,"verify_batch",return_value=[updated]))
            gate=st.enter_context(patch.object(m,"api_request",side_effect=self.provider(verdict)))
            sol=st.enter_context(patch.object(m,"analyze",return_value={"id":"signal-2","direction":"UP","evidence":{"processed_keys":["c"]}}))
            st.enter_context(patch.object(m,"verify_roster",return_value={}))
            status,report=m.run_monitor(self.db,"market",collect=False)
        self.assertEqual(report.get("analysis"),"COMPLETED",report)
        self.assertEqual(report.get("macro_budget_reserve"),0)
        self.assertEqual(verify.call_args.args[1][0]["event_key"],"c")
        self.assertTrue(verify.call_args.args[1][0]["payload"]["blocker_retry"])
        self.assertEqual(gate.call_args.args[2],"materiality_gate")
        sol.assert_called_once()
    def test_cached_analysis_has_priority_over_backlog_and_budget_refusal_not_retry(self):
        self.state={"activation":{"enabled":True},
                    "materiality_gate":{"previous_id":"signal-1","verdict":{"action":"ANALYZE"},"sol_attempts":0}}
        fund={"day":m.now().astimezone(m.NY).date().isoformat(),"rows":[{"ticker":"AAPL","weight":1.0}]}
        row={"event_key":"a","status":"verified","published_at":m.stamp(),"payload":{"verified_fact":"Material confirmed update","affected":["AAPL"]}}
        pending={"event_key":"b","published_at":m.stamp(),"payload":{"title":"Headline"}}
        verdict={"action":"ANALYZE","basis":"NEW_EVIDENCE","reason":"Confirmed","evidence_keys":["a"],"blocking_keys":[]}
        self.db.get.return_value=[]
        self.db.rpc.return_value=.6
        with ExitStack() as st:
            st.enter_context(patch.object(m,"get_fundamentals",return_value=fund))
            st.enter_context(patch.object(m,"control",side_effect=lambda db,k:self.state.get(k)))
            save=st.enter_context(patch.object(m,"set_control",side_effect=lambda db,k,v:self.state.update({k:v})))
            st.enter_context(patch.object(m.sources,"state",return_value={}))
            st.enter_context(patch.object(m.macro_watch,"reserved_budget",return_value=0))
            st.enter_context(patch.object(m,"latest",side_effect=lambda db,table,*a: self.prev if table=="api_signals" else {"summary":{"feed_health":{"x":"OK"}}} if table=="api_monitor_runs" else None))
            st.enter_context(patch.object(m,"collect_candidates",return_value=([pending],[row])))
            st.enter_context(patch.object(m,"resolve_verified_groups",side_effect=lambda db,rs:rs))
            st.enter_context(patch.object(m,"mark_processed"))
            classify=st.enter_context(patch.object(m,"classify"))
            triage=st.enter_context(patch.object(m,"triage_candidates"))
            verify=st.enter_context(patch.object(m,"verify_batch"))
            gate=st.enter_context(patch.object(m,"materiality_gate",return_value=(verdict,{"held_keys":["a"],"input_hash":"g","sol_attempts":0},True)))
            roster=st.enter_context(patch.object(m,"verify_roster",return_value={}))
            sol=st.enter_context(patch.object(m,"analyze",side_effect=RuntimeError("API budget exhausted (global or stage allowance: analysis)")))
            status,report=m.run_monitor(self.db,"market",collect=False)
        self.assertEqual(status,"BUDGET_LIMIT",report)
        self.assertEqual(report["analysis"],"BUDGET_DEFERRED")
        self.assertEqual(report["unreviewed"],1)
        classify.assert_not_called();triage.assert_not_called();verify.assert_not_called()
        sol.assert_called_once();gate.assert_called_once()
        self.assertFalse(any(c.args[1]=="materiality_gate" for c in save.call_args_list))
    def test_classification_cap_does_not_veto_verified_analysis(self):
        self.state={"activation":{"enabled":True}}
        fund={"day":m.now().astimezone(m.NY).date().isoformat(),"rows":[{"ticker":"AAPL","weight":1.0}]}
        row={"event_key":"a","status":"verified","published_at":m.stamp(),"payload":{"verified_fact":"Material confirmed update","affected":["AAPL"]}}
        pending={"event_key":"b","published_at":m.stamp(),"payload":{"title":"Headline"}}
        verdict={"action":"ANALYZE","basis":"NEW_EVIDENCE","reason":"Confirmed","evidence_keys":["a"],"blocking_keys":[]}
        self.db.get.return_value=[];self.db.rpc.return_value=.7
        with ExitStack() as st:
            st.enter_context(patch.object(m,"get_fundamentals",return_value=fund))
            st.enter_context(patch.object(m,"control",side_effect=lambda db,k:self.state.get(k)))
            st.enter_context(patch.object(m,"set_control",side_effect=lambda db,k,v:self.state.update({k:v})))
            st.enter_context(patch.object(m.sources,"state",return_value={}))
            st.enter_context(patch.object(m.macro_watch,"reserved_budget",return_value=0))
            st.enter_context(patch.object(m,"latest",side_effect=lambda db,table,*a: self.prev if table=="api_signals" else {"summary":{"feed_health":{"x":"OK"}}} if table=="api_monitor_runs" else None))
            st.enter_context(patch.object(m,"collect_candidates",return_value=([pending],[row])))
            st.enter_context(patch.object(m,"resolve_verified_groups",side_effect=lambda db,rs:rs))
            st.enter_context(patch.object(m,"mark_processed"))
            st.enter_context(patch.object(m,"triage_candidates",return_value=([],{"selection_deferred":1},["API budget exhausted (global or stage allowance: triage)"])))
            st.enter_context(patch.object(m,"api_request",side_effect=self.provider(verdict)))
            st.enter_context(patch.object(m,"verify_roster",return_value={}))
            sol=st.enter_context(patch.object(m,"analyze",return_value={"id":"signal-2","direction":"UP","evidence":{"processed_keys":["a"]}}))
            status,report=m.run_monitor(self.db,"market",collect=False)
        self.assertEqual(report.get("analysis"),"COMPLETED",report)
        self.assertEqual(status,"PARTIAL")
        self.assertTrue(report["budget_deferred"])
        sol.assert_called_once()
    def test_reserve_protects_sol_but_not_entire_luna_budget(self):
        self.assertAlmostEqual(m.protected_budget(m.LUNA,.6,False),.5)
        self.assertAlmostEqual(m.protected_budget(m.SOL,.6,False),.6)
        self.assertEqual(m.protected_budget(m.LUNA,0,False),0)
        self.assertEqual(m.protected_budget(m.SOL,.6,True),0)
    def test_hard_budget_rejection_never_contacts_provider(self):
        self.db.call.return_value=None
        with patch.object(m.requests,"post") as post:
            with self.assertRaisesRegex(RuntimeError,"API budget exhausted"):
                m.api_request(self.db,m.LUNA,"test","JSON",{},100)
            post.assert_not_called()
    def test_short_ids_decode_and_discard_only_optional_invalid_blocker(self):
        raw={"action":"ANALYZE","basis":"NEW_EVIDENCE","reason":"Confirmed","evidence_ids":["E0"],"blocking_ids":["B0","invented","E0"]}
        verdict=materiality.decode_verdict(raw,{"E0":"real-event"},{"B0":"real-blocker"},{"real-event"})
        self.assertEqual(verdict["evidence_keys"],["real-event"])
        self.assertEqual(verdict["blocking_keys"],["real-blocker"])
        self.assertEqual(verdict["discarded_blocker_ids"],2)
        with self.assertRaisesRegex(RuntimeError,"unsupported evidence ID"):
            materiality.decode_verdict({**raw,"evidence_ids":["E9"]},{"E0":"real-event"},{"B0":"real-blocker"},{"real-event"})
    def test_provider_schema_only_allows_current_evidence(self):
        fmt=materiality.response_format(["E2"],["B0"])
        self.assertTrue(fmt["strict"])
        self.assertEqual(fmt["schema"]["properties"]["evidence_ids"]["items"]["enum"],["E2"])
        self.assertEqual(fmt["schema"]["properties"]["blocking_ids"]["items"]["enum"],["B0"])
    def test_bad_escalation_is_not_hold_and_retries_only_twice(self):
        raw={"action":"ANALYZE","basis":"NEW_EVIDENCE","reason":"Bad reference","evidence_ids":["E99"],"blocking_ids":[]}
        with patch.object(m,"control",side_effect=lambda db,k:self.state.get(k)),patch.object(m,"set_control",side_effect=lambda db,k,v:self.state.update({k:v})),patch.object(m,"api_request",return_value=(raw,set())) as api:
            for i in range(3):
                verdict,state,cached=m.materiality_gate(self.db,self.fund,self.prev,[self.a],[self.a],[self.block],{},"fp",{})
                self.assertIsNone(verdict)
                self.assertEqual(state["held_keys"],["a"])
                self.assertTrue(state["validation_failure"])
            self.assertEqual(api.call_count,2)
    def test_hold_with_bad_optional_blocker_does_not_abort_pipeline(self):
        raw={"action":"HOLD","basis":"NO_MATERIAL_CHANGE","reason":"No material change","evidence_ids":[],"blocking_ids":["not-present"]}
        verdict=materiality.decode_verdict(raw,{}, {},set())
        self.assertEqual(verdict["action"],"HOLD")
        self.assertEqual(verdict["blocking_keys"],[])
        self.assertEqual(verdict["discarded_blocker_ids"],1)
if __name__=="__main__":unittest.main()
