import os
import unittest
from unittest.mock import Mock,patch
from datetime import datetime,timezone,timedelta
from monitor import chart_vision as v,api_monitor as m,impulse

class ChartVision(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{"VERCEL_OIDC_TOKEN":"test-token"})
        env.start();self.addCleanup(env.stop)
        self.at=datetime(2026,12,31,11,0,tzinfo=timezone.utc)
        self.good={"status":"OK","instrument":"US Wall St 30 · OANDA","price_label":"49 762,6",
                   "header_price":"49762,6","latest_local":"2026-12-31T11:58","uncertainty_minutes":2}

    def test_validate_only_matching_fresh_price(self):
        q=v.validate(self.good,self.at)
        self.assertEqual(q["status"],"VISION_QUOTE")
        self.assertEqual(q["close"],49762.6)
        self.assertEqual(q["observed_at"],self.at.isoformat())
        self.assertEqual(q["quote_kind"],"VISUAL_POINT")
        for alteration in ({"instrument":"YM"},{"header_price":"49800"},{"latest_local":"2026-12-31T11:00"},
                           {"latest_local":"2026-12-31T13:00"},{"uncertainty_minutes":11},{"status":"NO_DATA"}):
            self.assertNotEqual(v.validate({**self.good,**alteration},self.at)["status"],"VISION_QUOTE")

    def test_capture_block_independent_of_fundamental_analysis(self):
        api=Mock();api.stage_remaining.return_value=.04
        with patch.object(v,"capture",side_effect=v.CaptureUnavailable("DASHBOARD_HTTP_403")):
            out=v.read(Mock(),api,self.at)
        self.assertEqual(out["status"],"DASHBOARD_HTTP_403")
        api.api_request.assert_not_called()
        api.count_analysis_input.assert_not_called()

    def test_missing_github_identity_never_calls_capture_or_ai(self):
        api=Mock()
        with patch.dict(os.environ,{"GITHUB_ACTIONS":"true","VERCEL_OIDC_TOKEN":""}),patch.object(v,"capture") as capture:
            self.assertEqual(v.read(Mock(),api,self.at)["status"],"VISION_AUTH_UNAVAILABLE")
        capture.assert_not_called();api.api_request.assert_not_called()

    def test_budgeted_request_contains_two_images(self):
        api=Mock();api.stage_remaining.return_value=.04
        api.count_analysis_input.return_value=3000
        api.api_request.return_value=(self.good,set())
        with patch.object(v,"capture",return_value=(b"sample",b"hover",self.at)):
            self.assertEqual(v.read(Mock(),api,self.at)["status"],"VISION_QUOTE")
        api.api_request.assert_called_once()
        prepared=api.api_request.call_args.kwargs["prepared"]
        self.assertEqual(prepared[0]["input"][0]["content"][1]["type"],"input_image")
        self.assertEqual(prepared[0]["input"][0]["content"][2]["type"],"input_image")
        self.assertIn("json",prepared[0]["input"][0]["content"][0]["text"].lower())
        self.assertLessEqual(prepared[-1],.04)
        self.assertEqual(api.api_request.call_args.args[1:3],(v.MODEL,v.STAGE))

    def test_pointer_targets_visible_price_label_not_dashed_line(self):
        from PIL import Image,ImageDraw
        from io import BytesIO
        im=Image.new("RGB",(587,311),(8,12,16));d=ImageDraw.Draw(im)
        for x in range(0,520,3):d.point((x,227),fill=(34,167,220))
        b=BytesIO();im.save(b,format="PNG")
        self.assertIsNone(v.cursor_for_quote(b.getvalue()))
        d.rectangle((522,219,580,236),fill=(34,167,220))
        b=BytesIO();im.save(b,format="PNG")
        self.assertEqual(v.cursor_for_quote(b.getvalue()),(516,227))
        self.assertEqual(v.validate({"status":"NO_DATA","reason_code":"TIME_UNREADABLE"},self.at)["reason"],"TIME_UNREADABLE")

    def test_compare_two_hourly_points_never_mix_old_market(self):
        def snap(t,p):
            q=v.validate(self.good,self.at)
            return {"payload":{"quotes":{v.SYMBOL:{**q,"observed_at":t.isoformat(),"close":p}}}}
        rows=[snap(self.at-timedelta(hours=1),50000),snap(self.at,50100)]
        db=Mock();db.get.return_value=rows
        obs=impulse.market_context(db,self.at+timedelta(minutes=3))["last_hour"]
        self.assertEqual(obs["status"],"OK")
        self.assertAlmostEqual(obs["pct"],.2)
        self.assertEqual(obs["symbol"],v.SYMBOL)
        db.get.return_value=[rows[1],{"payload":{"quotes":{"YMH27.CBT":{"status":"YAHOO_QUOTE","close":50000}}}}]
        self.assertEqual(impulse.market_context(db,self.at+timedelta(minutes=3))["last_hour"]["status"],"MISSING_BASELINE")
        self.assertEqual(impulse.load_reaction(db,{},self.at)["status"],"UNAVAILABLE_EVENT_REACTION_POINT_ONLY")

    def test_collect_market_preserves_events_and_records_point_not_bar(self):
        db=Mock()
        with patch.object(v,"read",return_value=v.validate(self.good,self.at)),patch.object(m,"collect_events",return_value=(3,{})):
            result=m.collect_market(db)
        self.assertEqual(result["events"],3)
        self.assertEqual(result["quote_status"],"VISION_QUOTE")
        db.upsert.assert_called_once()
        self.assertEqual(db.upsert.call_args.args[0],"market_snapshots")
        self.assertEqual(db.upsert.call_args.args[1][0]["payload"]["quotes"][v.SYMBOL]["close"],49762.6)

if __name__=="__main__":unittest.main()
