import unittest
from datetime import datetime,timezone,timedelta
from unittest.mock import patch,Mock
import pandas as pd
from monitor import morning_weights as w

class MorningWeightTests(unittest.TestCase):
    def setUp(self):
        self.at=datetime(2026,12,23,7,30,tzinfo=timezone.utc)
        self.roster=[f"T{i:02}" for i in range(30)]
        columns=pd.MultiIndex.from_product([["Close"],self.roster+[w.INDEX]])
        self.frame=pd.DataFrame([[float(i+1) for i in range(31)],[float((i+1)*2) for i in range(31)],[999.]*31],
            index=pd.DatetimeIndex(["2026-12-21","2026-12-22","2026-12-23"]),columns=columns)
    def test_previous_completed_close_all_30(self):
        result=w.close_weights(self.frame,self.roster,self.at)
        self.assertEqual(result["price_date"],"2026-12-22")
        self.assertEqual(len(result["weights"]),30)
        self.assertAlmostEqual(result["weights"]["T00"],2/sum(i*2 for i in range(1,31)))
        self.assertTrue(w.valid_weights(result,self.roster))
    def test_stock_closes_can_be_newer_than_index(self):
        self.frame.loc["2026-12-22",("Close",w.INDEX)]=float("nan")
        self.assertEqual(w.close_weights(self.frame,self.roster,self.at)["price_date"],"2026-12-22")
    def test_never_mix_days_when_one_close_missing(self):
        self.frame.loc["2026-12-22",("Close","T00")]=float("nan")
        with self.assertRaises(ValueError):w.close_weights(self.frame,self.roster,self.at)
    def test_refresh_window(self):
        self.assertTrue(w.due(self.at));self.assertTrue(w.due(self.at+timedelta(minutes=30)))
        self.assertTrue(w.due(self.at+timedelta(minutes=45)))
        self.assertFalse(w.due(self.at+timedelta(hours=5)))
        self.assertFalse(w.due(self.at-timedelta(minutes=1)))
        self.assertFalse(w.due(self.at+timedelta(days=3)))
    def test_morning_overlay_never_replace_newer_or_equal_daily(self):
        state=w.close_weights(self.frame,self.roster,self.at)
        rows=[{"ticker":t,"weight_at":"2026-12-21T00:00:00-05:00","weight":1/30} for t in self.roster]
        self.assertTrue(w.overlay(rows,self.roster,state,True))
        self.assertEqual(rows[0]["weight_at"],"2026-12-22")
        self.assertFalse(w.overlay(rows,self.roster,state,True))
    def test_retry_no_duplicate_and_no_overwrite_on_failure(self):
        states={}
        db=Mock();db.get.return_value=[{"day":"2026-12-22","payload":{"roster":self.roster}}]
        state=w.close_weights(self.frame,self.roster,self.at)
        with patch.object(w.sources,"state",side_effect=lambda db,k:states.get(k,{})),patch.object(w.sources,"put",side_effect=lambda db,k,v:states.update({k:v})),patch.object(w,"fetch",side_effect=[ValueError("incomplete"),state]) as fetch:
            self.assertEqual(w.refresh(db,self.at)["status"],"FAILED")
            self.assertNotIn(w.KEY,states)
            self.assertEqual(w.refresh(db,self.at)["status"],"ALREADY_ATTEMPTED")
            self.assertEqual(w.refresh(db,self.at+timedelta(minutes=15))["status"],"OK")
            self.assertEqual(w.refresh(db,self.at+timedelta(minutes=30))["status"],"ALREADY_REFRESHED")
            self.assertEqual(fetch.call_count,2)
if __name__=="__main__":unittest.main()
