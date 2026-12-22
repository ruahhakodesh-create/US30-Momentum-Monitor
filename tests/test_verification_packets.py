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
        for obj,name in [(m,"sec_direct_evidence"),(m.macro_watch,"direct_evidence"),(m.bls,"direct_evidence"),(m.sources,"official_direct_evidence")]:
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
        def review(db,batch,recent,fund,outcomes,search_keys):
            self.assertEqual(search_keys,{"0"})
            for r in batch[:3]:outcomes[r["event_key"]]="NO_USABLE_SOURCE"
            return []
        with patch.object(m,"verify_exa_batch",side_effect=review) as cheap,patch.object(m,"verify_batch",side_effect=lambda db,batch,*a,**kw:[{**r,"status":"unverified"} for r in batch]) as native:
            updates,stats,errors,deferred=m.verify_selected_packet(self.db,rows,[],{},set())
        cheap.assert_called_once();native.assert_called_once()
        self.assertEqual(len(cheap.call_args.args[1]),6)
        self.assertEqual(native.call_args.args[1][0]["event_key"],"0")
        self.assertEqual({r["event_key"]:r["status"] for r in updates},{"0":"unverified","1":"unverified","2":"unverified"})
        self.assertEqual(stats["cheap_reviewed"],3)
    def test_budget_deferral_does_not_close_or_search(self):
        self.room.side_effect=None;self.room.return_value=0
        with patch.object(m,"verify_exa_batch") as cheap,patch.object(m,"verify_batch") as native:
            updates,stats,errors,deferred=m.verify_selected_packet(self.db,[event(1,"H")],[],{},set())
        self.assertTrue(deferred);self.assertEqual(updates,[])
        cheap.assert_not_called();native.assert_not_called();self.save.assert_not_called()
    def test_reuse_inconclusive_cheap_without_paying_again(self):
        row=event(1,"H");row["payload"]["cheap_review_status"]="NO_USABLE_SOURCE"
        with patch.object(m,"verify_exa_batch") as cheap,patch.object(m,"verify_batch",return_value=[{**row,"status":"unverified"}]) as native:
            updates,stats,_,_=m.verify_selected_packet(self.db,[row],[],{},set())
        cheap.assert_not_called();native.assert_called_once()
        self.assertEqual(stats["native_attempted"],1)
    def test_general_market_information_first_within_same_priority(self):
        rows=[event(1),event(2,"M","systemic")]
        self.assertEqual(sorted(rows,key=lambda r:m.verification_order(r,{},set()))[0]["event_key"],"2")

if __name__=="__main__":unittest.main()
