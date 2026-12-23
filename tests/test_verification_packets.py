import unittest
from unittest.mock import patch, Mock
from contextlib import ExitStack
from monitor import api_monitor as m

def event(i, priority="M", theme="company_MSFT"):
    return {"event_key":str(i),"published_at":m.stamp(),"status":"candidate",
            "payload":{"title":"Test fixture","priority":priority,"theme":theme}}

class PacketTests(unittest.TestCase):
    def setUp(self):
        self.db=Mock(); self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        for obj,name in [(m,"sec_direct_evidence"),(m.macro_watch,"direct_evidence"),(m.bls,"direct_evidence"),(m.sources,"official_direct_evidence"),(m.sources,"publisher_direct_evidence")]:
            self.stack.enter_context(patch.object(obj,name,return_value=[]))
        self.save=self.stack.enter_context(patch.object(m,"save_reviews"))
        self.room=self.stack.enter_context(patch.object(m,"cheap_packet_allowance",side_effect=lambda db,recent,n:n))
    def test_primary_documents_single_batch(self):
        rows=[event(i) for i in range(10)]
        m.sources.official_direct_evidence.side_effect=lambda row:[{"url":"https://example.gov/test"}]
        with patch.object(m,"verify_batch",side_effect=lambda db,batch,*a,**kw:[{**r,"status":"verified"} for r in batch]) as primary,patch.object(m,"verify_exa_batch") as cheap:
            updates,stats,errors,deferred=m.verify_selected_packet(self.db,rows,[],{},set())
        self.assertEqual(stats["selected"],6)
        self.assertEqual(stats["verified"],6)
        primary.assert_called_once();cheap.assert_not_called()
        self.assertEqual(m.sources.official_direct_evidence.call_count,6)
        self.assertFalse(errors);self.assertFalse(deferred)
    def test_cheap_batch_one_native_only_and_unattempted_pending(self):
        rows=[event(0,"H"),event(1,"M","systemic"),event(2),event(3),event(4),event(5),event(6)]
        def review(db,batch,recent,fund,outcomes,search_keys,prefetched_docs):
            self.assertEqual(search_keys,{"0"})
            for r in batch[:3]:outcomes[r["event_key"]]="NO_USABLE_SOURCE"
            return []
        m.sources.publisher_direct_evidence.return_value=[{"url":"https://example.com/fixture"}]
        with patch.object(m,"verify_exa_batch",side_effect=review) as cheap,patch.object(m,"verify_batch",side_effect=lambda db,batch,*a,**kw:[{**r,"status":"unverified"} for r in batch]) as native:
            updates,stats,errors,deferred=m.verify_selected_packet(self.db,rows,[],{},set())
        cheap.assert_called_once();native.assert_called_once()
        self.assertEqual(len(cheap.call_args.args[1]),6)
        self.assertEqual(native.call_args.args[1][0]["event_key"],"0")
        self.assertEqual({r["event_key"]:r["status"] for r in updates if r["status"]!="candidate"},{"0":"unverified","1":"unverified","2":"unverified"})
        self.assertTrue(all(r["payload"].get("verification_last_visit") for r in updates if r["status"]=="candidate"))
        self.assertEqual(stats["cheap_reviewed"],3)
    def test_budget_deferral_does_not_close_or_search(self):
        self.room.side_effect=None;self.room.return_value=0
        with patch.object(m,"verify_exa_batch") as cheap,patch.object(m,"verify_batch") as native:
            updates,stats,errors,deferred=m.verify_selected_packet(self.db,[event(1,"H")],[],{},set())
        self.assertTrue(deferred);self.assertEqual(len(updates),1)
        self.assertEqual(updates[0]["status"],"candidate")
        self.assertTrue(updates[0]["payload"]["verification_last_visit"])
        cheap.assert_not_called();native.assert_not_called();self.save.assert_called_once()
    def test_reuse_inconclusive_cheap_without_paying_again(self):
        row=event(1,"H");row["payload"]["cheap_review_status"]="NO_USABLE_SOURCE"
        with patch.object(m,"verify_exa_batch") as cheap,patch.object(m,"verify_batch",return_value=[{**row,"status":"unverified"}]) as native:
            updates,stats,_,_=m.verify_selected_packet(self.db,[row],[],{},set())
        cheap.assert_not_called();native.assert_called_once()
        self.assertEqual(stats["native_attempted"],1)
    def test_medium_without_primary_does_not_wait_for_paid_search(self):
        self.room.side_effect=None;self.room.return_value=0
        with patch.object(m,"verify_exa_batch") as cheap,patch.object(m,"verify_batch") as native:
            updates,stats,errors,deferred=m.verify_selected_packet(self.db,[event(1)],[],{},set())
        self.assertEqual(updates[0]["status"],"unverified")
        self.assertEqual(updates[0]["payload"]["cheap_review_status"],"DIRECT_SOURCE_UNAVAILABLE")
        self.assertFalse(errors);self.assertFalse(deferred)
        cheap.assert_not_called();native.assert_not_called()
    def test_quota_refusal_keeps_candidate_and_retries_next_search_block(self):
        row=event(1,"H");row["payload"]["cheap_review_status"]="NO_USABLE_SOURCE"
        with patch.object(m,"verify_batch",side_effect=RuntimeError("API budget exhausted (global or stage allowance: verify)")):
            updates,stats,errors,deferred=m.verify_selected_packet(self.db,[row],[],{},set())
        self.assertTrue(deferred)
        self.assertEqual(updates[0]["status"],"candidate")
        self.assertEqual(stats["waiting_for_quota"],1)
        self.assertFalse(m.verification_due(updates[0],{},m.now()))
    def test_related_priority_events_share_one_search(self):
        rows=[event(1,"H","energy"),event(2,"H","energy"),event(3,"H","finance")]
        for row in rows:row["payload"]["cheap_review_status"]="NO_USABLE_SOURCE"
        with patch.object(m,"verify_batch",side_effect=lambda db,batch,*a,**kw:[{**r,"status":"unverified"} for r in batch]) as native:
            updates,stats,_,_=m.verify_selected_packet(self.db,rows,[],{},set())
        native.assert_called_once()
        self.assertEqual([r["event_key"] for r in native.call_args.args[1]],["1","2"])
        self.assertEqual(stats["native_attempted"],1)
    def test_legacy_wait_is_released_only_under_available_daily_policy(self):
        row=event(1,"H","energy")
        row["payload"].update(verification_retry_at=(m.now()+m.timedelta(hours=3)).isoformat(),verification_wait_reason="NATIVE_BUDGET_OR_QUOTA")
        self.assertFalse(m.verification_due(row,{},m.now()))
        self.assertTrue(m.verification_due(row,{},m.now(),True))
    def test_general_market_information_first_within_same_priority(self):
        rows=[event(1),event(2,"M","systemic")]
        self.assertEqual(sorted(rows,key=lambda r:m.verification_order(r,{},set()))[0]["event_key"],"2")

if __name__=="__main__":unittest.main()
