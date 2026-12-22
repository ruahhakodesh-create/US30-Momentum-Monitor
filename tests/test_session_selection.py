import unittest
from contextlib import ExitStack
from unittest.mock import patch, Mock
from monitor import api_monitor as m, materiality, information_coverage

def event(i, **payload):
    return {"event_key":str(i),"event_id":"id-"+str(i),"published_at":m.stamp(),
            "status":"candidate","payload":{"title":"Synthetic test "+str(i),"theme":"api_global","priority":"M","triage_version":1,**payload}}

class SessionSelectionTests(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        self.db=Mock(); self.fund={"rows":[{"ticker":"MSFT","weight":1.0}]}
        self.save=self.stack.enter_context(patch.object(m,"save_reviews"))
        for obj,name,ret in [(m,"sec_direct_evidence",[]),(m.macro_watch,"direct_evidence",[]),(m.sources,"priority_trade_policy",False)]:
            self.stack.enter_context(patch.object(obj,name,return_value=ret))
    def fixture_response(self,db,model,stage,prompt,data,*args):
        rows=[]
        for i,title,*_ in data["items"]:
            if title=="Synthetic material event":rows.append([i,"H",i,"Nowa decyzja handlowa może zmienić koszty importerów"])
            else:rows.append([i,"W",-1,"NO_CURRENT_LINK"])
        return {"items":rows},set()
    def test_entire_248_backlog_plus_new_headline_once(self):
        backlog=[event(i) for i in range(248)]
        fresh=event("new",title="Synthetic material event")
        fresh.pop("status")
        with patch.object(m,"api_request",side_effect=self.fixture_response) as api:
            updates,stats,errors=m.triage_candidates(self.db,backlog+[fresh],[],self.fund)
            self.assertEqual(stats["screened"],249)
            self.assertEqual(stats["watch"],248)
            self.assertEqual(stats["selected"],1)
            self.assertEqual(stats["selection_deferred"],0)
            self.assertEqual(len([r for r in updates if r["status"]=="candidate"]),249)
            self.assertEqual([r["event_key"] for r in updates if m.session_queue_state(r,m.session_key())=="VERIFY"],["new"])
            self.assertEqual(api.call_count,1)
            self.assertEqual(m.triage_candidates(self.db,updates,[],self.fund)[0],[])
            self.assertEqual(api.call_count,1)
            self.assertFalse(errors)
    def test_preserve_tracked_and_source_and_verified_evidence(self):
        tracked=event("tracked",session_queue="WATCH",triage_version=m.SESSION_TRIAGE_VERSION,triage_session=m.session_key())
        official=event("official")
        confirmed={**event("confirmed"),"status":"verified"}
        m.sources.priority_trade_policy.side_effect=lambda r:r["event_key"]=="official"
        with patch.object(m,"api_request") as api:
            rows,stats,errors=m.triage_candidates(self.db,[tracked,official,confirmed],[],self.fund,{"tracked"})
        api.assert_not_called()
        self.assertEqual({r["event_key"] for r in rows},{"tracked","official"})
        self.assertTrue(all(r["payload"]["priority"]=="H" for r in rows))
        self.assertTrue(all(r["payload"]["session_queue"]=="VERIFY" for r in rows))
        self.assertEqual(stats["protected"],2)
    def test_budget_refusal_preserves_unscreened(self):
        rows=[event(i) for i in range(8)]
        with patch.object(m,"api_request",side_effect=RuntimeError("API budget exhausted (global or stage allowance: triage)")):
            updates,stats,errors=m.triage_candidates(self.db,rows,[],self.fund)
        self.assertEqual(updates,[]);self.assertEqual(stats["selection_deferred"],8)
        self.assertTrue(errors);self.save.assert_not_called()
        self.assertTrue(all(m.session_queue_state(r,m.session_key())=="SCREEN" for r in rows))
    def test_watch_does_not_resolve_or_hide_tracked_blocker(self):
        row=m.screen_payload(event("b"),m.session_key(),"WATCH","NO_CURRENT_LINK","M")
        self.assertEqual(materiality.relevant_blockers([row]),[])
        self.assertEqual(materiality.resolved_blockers(["b"],[row]),[])
        self.assertEqual(materiality.relevant_blockers([row],["b"])[0]["event_key"],"b")
        self.assertEqual(m.session_queue_state(row,m.session_key(),{"b"}),"VERIFY")
        row["payload"]["theme"]="company_MSFT"
        self.assertEqual(information_coverage.assess(["MSFT"],{}, {},[row],[])["unresolved"],[])
        info=information_coverage.assess(["MSFT"],{}, {},[row],[],["b"])
        self.assertEqual(info["companies"]["MSFT"]["material_pending"],1)
    def test_next_session_reevaluates_watch_without_expiry_or_direction(self):
        row=m.screen_payload(event("b",title="Synthetic material event"),"2026-12-01","WATCH","NO_CURRENT_LINK","M")
        with patch.object(m,"api_request",side_effect=self.fixture_response):
            rows,stats,_=m.triage_candidates(self.db,[row],[],self.fund)
        self.assertEqual(rows[0]["payload"]["session_queue"],"VERIFY")
        self.assertEqual(rows[0]["status"],"candidate")
    def test_broad_medium_topic_does_not_authorize_native_search(self):
        self.assertFalse(m.native_eligible(event(1),set()))
        self.assertTrue(m.native_eligible(event(1,priority="H"),set()))
    def test_release_rescreens_only_without_search_or_full_inference(self):
        row=event("old")
        fund={**self.fund,"day":m.now().astimezone(m.NY).date().isoformat()}
        with patch.object(m.analysis_window,"is_open",return_value=True),patch.object(m,"get_fundamentals",return_value=fund),patch.object(m,"latest",return_value=None),patch.object(m,"control",side_effect=lambda db,k:{"enabled":True} if k=="activation" else {}),patch.object(m.sources,"state",return_value={}),patch.object(m,"collect_candidates",return_value=([],[row])),patch.object(m,"set_control") as control,patch.object(m,"api_request",side_effect=self.fixture_response) as api,patch.object(m,"verify_batch") as verify,patch.object(m,"analyze") as analyze,patch.object(m,"MACRO_RESERVE",0),patch.object(m,"MACRO_PRIORITY",False):
            stats=m.screen_backlog_release(self.db)
        self.assertEqual(stats["status"],"COMPLETED")
        self.assertEqual(stats["screened"],1)
        self.assertEqual(stats["watch"],1)
        self.assertEqual(api.call_count,1)
        self.assertEqual(api.call_args.args[2],"triage")
        verify.assert_not_called();analyze.assert_not_called()
        control.assert_called_once()
    def test_partial_provider_output_preserves_missing_and_malformed_ids(self):
        rows=[event(0),event(1),event(2)]
        with patch.object(m,"api_request",return_value=({"items":[[0,"W",-1,"COMMENTARY"],[1,"W",-1,"invented reason"]]},set())):
            updates,stats,errors=m.triage_candidates(self.db,rows,[],self.fund)
        self.assertEqual(len(updates),1)
        self.assertEqual(stats["selection_deferred"],2)
        self.assertEqual(updates[0]["payload"]["session_queue"],"WATCH")
    def test_bad_output_never_parks_or_accepts_unchecked_rows(self):
        row=event(1)
        with patch.object(m,"api_request",return_value=({"items":[[0,"W",-1,"invented reason"]]},set())):
            with self.assertRaises(RuntimeError):m.triage_candidates(self.db,[row],[],self.fund)
        self.save.assert_not_called()

if __name__=="__main__":unittest.main()
