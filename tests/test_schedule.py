from datetime import datetime, timezone
import unittest
from monitor.schedule import DISPATCH_MODES, due, mode_for

def utc(month, day, hour, minute):
    return datetime(2026,month,day,hour,minute,tzinfo=timezone.utc)

class ScheduleTests(unittest.TestCase):
    def test_exactly_13_market_slots_winter_and_summer(self):
        for month,day in [(12,23),(7,22)]:
            hours=[h for h in range(24) if due("market",utc(month,day,h,0))]
            self.assertEqual(len(hours),13)
            self.assertEqual(hours, list(range(8,21)) if month==12 else list(range(7,20)))
    def test_final_market_slot_and_cutoff(self):
        for month,day,hour in [(12,23,20),(7,22,19)]:
            self.assertTrue(due("market",utc(month,day,hour,3)))
            self.assertTrue(due("market",utc(month,day,hour,59)))
            self.assertFalse(due("market",utc(month,day,hour+1,0)))
    def test_daily_starts_no_earlier_than_polish_1330(self):
        self.assertFalse(due("daily",utc(12,23,11,30)))
        self.assertTrue(due("daily",utc(12,23,12,30)))
        self.assertTrue(due("daily",utc(7,22,11,30)))
    def test_weights_start_no_earlier_than_polish_0830(self):
        self.assertFalse(due("weights",utc(12,23,6,30)))
        self.assertTrue(due("weights",utc(12,23,7,30)))
        self.assertTrue(due("weights",utc(7,22,6,30)))
    def test_weekend_and_late_night_are_blocked(self):
        for mode in DISPATCH_MODES:
            self.assertFalse(due(mode,utc(12,26,12,30)))
            self.assertFalse(due(mode,utc(12,23,22,30)))
    def test_known_dispatch_modes_only(self):
        for mode in DISPATCH_MODES:
            self.assertEqual(mode_for(mode),mode)
        for event in ("schedule","push"):
            with self.assertRaises(ValueError):mode_for("market",event)
        for mode in ("all","check",""):
            with self.assertRaises(ValueError):mode_for(mode)

    def test_full_ym_holiday_blocks_all_modes_and_next_session_resumes(self):
        for mode, hour, minute in [("weights",7,30),("market",8,0),("daily",12,30)]:
            self.assertFalse(due(mode,utc(12,25,hour,minute)))
            self.assertTrue(due(mode,utc(12,28,hour,minute)))
        for day in [(2027,1,1),(2027,3,26),(2027,12,24)]:
            for mode in DISPATCH_MODES:
                self.assertFalse(due(mode,datetime(*day,12,30,tzinfo=timezone.utc)))
        # Equity cash-market holidays can have an abbreviated YM session.
        self.assertTrue(due("market",utc(4,3,8,0)))
        self.assertTrue(due("market",utc(11,26,8,0)))
