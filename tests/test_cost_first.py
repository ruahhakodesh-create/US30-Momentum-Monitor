import os
import unittest
from datetime import datetime,timezone,timedelta
from unittest.mock import Mock,patch
from monitor import api_monitor as m, exa_research as exa

class CostFirst(unittest.TestCase):
    def test_analysis_route(self):
        with patch.object(m,"stage_remaining",return_value=.6) as room:
            self.assertEqual(m.analysis_route(Mock(),{"rows":{}}),(m.LUNA,"analysis_incremental"))
            room.assert_not_called()
            self.assertEqual(m.analysis_route(Mock(),None),(m.SOL,"analysis"))
        with patch.object(m,"stage_remaining",return_value=0):
            self.assertEqual(m.analysis_route(Mock(),None),(m.LUNA,"analysis_incremental"))
    def test_hourly_with_urgent_bypass(self):
        at=datetime(2026,12,23,9,10,tzinfo=timezone.utc)
        schedule={"slot":m.decision_slot(at)}
        medium={"event_key":"m","payload":{"priority":"M"}}
        high={"event_key":"h","payload":{"priority":"H"}}
        with patch.object(m.macro_watch,"direct_evidence",return_value=[]),patch.object(m.sources,"priority_trade_policy",return_value=False):
            self.assertFalse(m.decision_due(schedule,at,[medium],set(),[]))
            self.assertTrue(m.decision_due(schedule,at+timedelta(hours=1),[medium],set(),[]))
            self.assertTrue(m.decision_due(schedule,at,[high],set(),[]))
            self.assertTrue(m.decision_due(schedule,at,[medium],{"m"},[]))
            self.assertTrue(m.decision_due(schedule,at,[],set(),["resolved"]))
    def test_exa_quota_released_in_four_blocks(self):
        at=datetime(2026,12,23,8,tzinfo=timezone.utc)
        self.assertEqual([exa.released_daily(at+timedelta(hours=n)) for n in (0,3,6,9,12,13)],[3,6,9,12,12,0])
        calls=[{"at":at.isoformat(),"event":str(i)} for i in range(3)]
        with patch.dict(os.environ,{"EXA_API_KEY":"fake"}),patch.object(exa,"exa_usage",return_value={"calls":calls}),patch.object(exa.requests,"post") as post:
            self.assertEqual(exa.exa_search(Mock(),{"event_key":"x","payload":{"title":"fixture"}},at),[])
            post.assert_not_called()
    def test_medium_no_paid_search_without_original(self):
        row={"event_key":"m","payload":{"priority":"M","title":"fixture"}}
        outcomes={}
        with patch.dict(os.environ,{"EXA_API_KEY":"fake"}),patch.object(m.sources,"publisher_direct_evidence",return_value=[]),patch.object(exa,"exa_search") as search,patch.object(m,"api_request") as api:
            self.assertEqual(m.verify_exa_batch(Mock(),[row],[],{},outcomes=outcomes,search_keys=set()),[])
            search.assert_not_called();api.assert_not_called()
            self.assertEqual(outcomes,{"m":"DIRECT_SOURCE_UNAVAILABLE"})
if __name__=="__main__":unittest.main()
