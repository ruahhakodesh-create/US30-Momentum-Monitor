import unittest
from unittest.mock import Mock,patch
from monitor import overflow as o, hourly_monitor as h

class OverflowTests(unittest.TestCase):
    def setUp(self):
        self.d={"id":"D1","key":"event","text":"Congress announced a new export restriction on advanced semiconductor products. Further details remain uncertain.","title":"Chip restrictions","source_kind":"ORIGINAL_TEXT"}
        self.head={"id":"H1","title":"Possible material tariff change","snippet":"Unresolved","aliases":[]}
    def test_long_document_split_preserves_all_text(self):
        d={**self.d,"text":"ąć"*95000}
        parts=list(o.pieces([d],"D"))
        self.assertEqual("".join(p[2]["text"] for p in parts),d["text"])
        self.assertTrue(all(o.size(p[2])<o.MAX_BYTES for p in parts))
    def test_every_index_must_be_accounted_for(self):
        batch=list(o.pieces([self.d],"D"))+list(o.pieces([self.head],"H"))
        with self.assertRaises(RuntimeError):o.validate({"keep":[0],"irrelevant":[]},batch)
        with self.assertRaises(RuntimeError):o.validate({"keep":[0,0],"irrelevant":[]},batch)
        result=o.validate({"keep":[0,1],"irrelevant":[],"extracts":[{"i":0,"complete":True,"quotes":["invented data absent from the source"]}]},batch)
        self.assertIsNone(result[0]["quotes"])
        q="Congress announced a new export restriction"
        result=o.validate({"keep":[0,1],"irrelevant":[],"extracts":[{"i":0,"complete":True,"quotes":[q]}]},batch)
        self.assertEqual(result[0]["quotes"],[q])
    def test_no_truncation_or_repeated_screening_of_same_sources(self):
        db=Mock();db.rpc.return_value=1.44;state={}
        heads=[{**self.head,"id":f"H{i}","title":f"Source {i}"} for i in range(1600)]
        seen=[]
        def call(db,model,stage,prompt,data,*args,**kw):
            seen.extend(p["id"] for p in data["records"])
            keep=[p["i"] for p in data["records"] if p["id"] in ("D1","H1599")]
            drop=[p["i"] for p in data["records"] if p["i"] not in keep]
            return {"keep":keep,"irrelevant":drop,"extracts":[]},set()
        with patch.object(o.sources,"state",side_effect=lambda db,k:state.get(k)),patch.object(o.sources,"put",side_effect=lambda db,k,v:state.update({k:v})),patch.object(o.m,"prepare_api_request",return_value=(None,None,None,None,.02)),patch.object(o.m,"stage_remaining",return_value=.25),patch.object(o.m,"api_request",side_effect=call):
            docs,kept,extracts,stats=o.screen(db,[self.d],heads,["NVDA"],"session")
            self.assertEqual(set(seen),{"D1",*(x["id"] for x in heads)})
            self.assertEqual(len(seen),1601)
            self.assertEqual(kept,[heads[-1]])
            self.assertEqual(docs,[self.d])
            self.assertEqual(stats["screened_irrelevant"],1599)
            seen.clear()
            self.assertEqual(o.screen(db,[self.d],heads,["NVDA"],"session")[1],kept)
            self.assertEqual(seen,[])
    def test_normal_packet_does_not_use_screening_and_large_packet_does(self):
        db=Mock();fund={"roster":["NVDA"]};packet={"session_start":"s","documents":{},"headline_only":{},"companies":{}}
        large=(None,None,None,None,1.08);small=(None,None,None,None,.30)
        with patch.object(h.m,"stage_remaining",return_value=.75),patch.object(h.m,"prepare_api_request",return_value=small),patch.object(o,"screen") as screen:
            self.assertEqual(h.plan_analysis(db,packet,[self.d],[self.head],fund,None,12000)[-1],{})
            screen.assert_not_called()
        with patch.object(h.m,"stage_remaining",return_value=.75),patch.object(h.m,"prepare_api_request",side_effect=[large,small]),patch.object(o,"screen",return_value=([self.d],[self.head],[self.d],{"screened":2})) as screen:
            plan=h.plan_analysis(db,packet,[self.d],[self.head],fund,None,12000)
            self.assertEqual(plan[-1]["overflow_mode"],"SCREENED_FULL")
            self.assertEqual(plan[1],[self.d])
            screen.assert_called_once()
    def test_zero_budget_never_calls_model(self):
        with patch.object(h.m,"stage_remaining",return_value=0),patch.object(h.m,"prepare_api_request") as prep:
            with self.assertRaisesRegex(RuntimeError,"API budget exhausted"):h.plan_analysis(Mock(),{},[],[],{"roster":["NVDA"]},None,12000)
            prep.assert_not_called()
