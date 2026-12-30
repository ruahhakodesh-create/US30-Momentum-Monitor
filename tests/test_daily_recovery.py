import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import Mock, patch
from monitor import daily as d

class DailyRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.at=datetime(2026,12,29,8,1,tzinfo=timezone.utc)
        self.roster=[f"T{i:02}" for i in range(30)]
        self.ctx={"day":"2026-12-23","payload":{"roster":self.roster}}
        self.rows=[{"ticker":t} for t in self.roster]
        self.state={}
        self.db=Mock()
        self.db.get.side_effect=self.get

    def get(self,table,params):
        if table=="daily_context":return [self.ctx]
        if table=="fundamental_daily":return self.rows
        if table=="api_monitor_control":
            key=params["key"][3:]
            return [{"payload":self.state[key]}] if key in self.state else []
        raise AssertionError(table)

    def put(self,table,rows):
        self.assertEqual(table,"api_monitor_control")
        for r in rows:self.state[r["key"]]=r["payload"]

    def refresh(self,db):
        self.ctx["day"]="2026-12-29"
        return {"tickers":30,"coverage":{"eps_trend":30}}

    def test_post_holiday_stale_snapshot_refreshes_before_analysis_and_only_once(self):
        self.db.upsert.side_effect=self.put
        # A stale saved dispatch marker cannot prevent recovery.
        self.state[d.DAILY_KEY]={"day":"2026-12-29"}
        with patch.object(d,"run_daily",side_effect=self.refresh) as collect:
            r=d.ensure_daily(self.db,self.at)
            self.assertEqual(r["status"],"REFRESHED")
            r=d.ensure_daily(self.db,self.at+timedelta(hours=1))
            self.assertEqual(r["status"],"ALREADY_REFRESHED")
            collect.assert_called_once_with(self.db)
        self.db.rpc.assert_called_once_with("monitor_retention")

    def test_incomplete_current_roster_is_not_ready(self):
        self.ctx["day"]="2026-12-29";self.rows.pop()
        self.assertFalse(d.current_snapshot(self.db,self.at))

    def test_failed_attempt_retries_next_hour_not_same_hour(self):
        self.db.upsert.side_effect=self.put
        with patch.object(d,"run_daily",side_effect=[RuntimeError("source failed"),{"tickers":30}]) as collect:
            self.assertEqual(d.ensure_daily(self.db,self.at)["status"],"FAILED")
            self.assertEqual(d.ensure_daily(self.db,self.at+timedelta(minutes=10))["status"],"RETRY_NEXT_HOUR")
            # A second failure to persist the actual data must also be reported.
            self.assertEqual(d.ensure_daily(self.db,self.at+timedelta(hours=1))["status"],"FAILED")
            self.assertEqual(collect.call_count,2)
            self.assertNotIn(d.DAILY_KEY,self.state)

    def test_closed_window_no_refresh(self):
        for at in (datetime(2026,12,25,9,tzinfo=timezone.utc),datetime(2026,12,29,21,tzinfo=timezone.utc)):
            with patch.object(d,"run_daily") as collect:
                self.assertEqual(d.ensure_daily(self.db,at)["status"],"NOT_DUE")
                collect.assert_not_called()
        self.db.get.assert_not_called()

if __name__=="__main__":unittest.main()
