import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, Mock
from monitor import bls, sources
from monitor.api_monitor import event_key

class BLSIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.at=datetime(2026,12,21,13,35,tzinfo=timezone.utc)
        self.old={"CES0000000001":{"2026-09":159000,"2026-10":159100}}
        self.new={"CES0000000001":{"2026-09":159000,"2026-10":159120,"2026-11":159200}}
    def test_bootstrap_no_new_event(self):
        self.assertEqual(bls.build_events({},self.new,{},self.at),[])
    def test_release_and_revision_are_grouped(self):
        rows=bls.build_events(self.old,self.new,{"CES0000000001":(self.at-timedelta(minutes=15)).isoformat()},self.at)
        self.assertEqual(len(rows),1)
        p=rows[0]["payload"]
        self.assertEqual(p["publication_precision"],"API_OBSERVED_AT")
        self.assertIsNone(p["bls_observation"]["publication_time"])
        self.assertEqual({x["kind"] for x in p["bls_observation"]["changes"]},{"REVISION","NEW_REFERENCE_PERIOD"})
        with patch("monitor.bls.now",return_value=self.at):
            self.assertEqual(bls.direct_evidence(rows[0])[0]["origin"],"DIRECT_BLS_API")
        self.assertEqual(event_key(rows[0]),event_key(bls.build_events(self.old,self.new,{},self.at+timedelta(minutes=15))[0]))
        self.assertEqual(bls.build_events(self.new,self.new,{},self.at),[])
        self.assertIsNone(sources.first_seen_stats(rows)["bls_api"]["median_detection_min"])
    def test_revision_value_change_is_distinct(self):
        first=bls.build_events(self.old,self.new,{},self.at)[0]
        changed={"CES0000000001":{**self.new["CES0000000001"],"2026-11":159201}}
        other=bls.build_events(self.old,changed,{},self.at)[0]
        self.assertNotEqual(event_key(first),event_key(other))
    def test_regressed_or_missing_series_keeps_baseline(self):
        db=Mock()
        prior={"series":self.new,"series_observed_at":{"CES0000000001":self.at.isoformat()}}
        with patch("monitor.bls.sources.state",return_value=prior),patch("monitor.bls.fetch",return_value=(self.old,{"status":"OK"})),patch("monitor.bls.sources.put") as put:
            state=bls.collect(db,self.at+timedelta(minutes=15))
        self.assertEqual(state["series"],self.new)
        self.assertEqual(state["status"],"PARTIAL")
        self.assertEqual(state["events_added"],0)
        put.assert_called_once()
    def test_units_and_seasonality(self):
        series={"CUSR0000SA0":{"2026-10":100,"2026-11":101},"CUUR0000SA0":{"2025-11":100,"2026-10":103,"2026-11":104},"CES0000000001":{"2026-10":159100,"2026-11":159200}}
        s=bls.summarize(series)
        self.assertEqual(s["CUSR0000SA0"]["mom_pct_calculated"],1)
        self.assertEqual(s["CUUR0000SA0"]["yoy_pct_calculated"],4)
        self.assertNotIn("mom_pct_calculated",s["CUUR0000SA0"])
        self.assertEqual(s["CES0000000001"]["month_change"],100)
    def test_api_query_is_single_and_no_secret_in_metadata(self):
        res=Mock(status_code=200)
        res.json.return_value={"status":"REQUEST_SUCCEEDED","Results":{"series":[{"seriesID":"CES0000000001","data":[{"year":"2026","period":"M11","value":"159209"},{"year":"2026","period":"M13","value":"0"}]}]}}
        with patch.dict("os.environ",{"BLS_API_KEY":"synthetic"}),patch("monitor.bls.requests.post",return_value=res) as post:
            data,meta=bls.fetch(self.at)
        post.assert_called_once()
        self.assertEqual(data,{"CES0000000001":{"2026-11":159209}})
        self.assertEqual(meta["status"],"PARTIAL")
        self.assertNotIn("synthetic",str(meta))

if __name__=="__main__":unittest.main()
