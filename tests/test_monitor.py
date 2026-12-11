import unittest
from datetime import datetime,timezone
import pandas as pd
from monitor.common import clean,technical
from monitor.daily import extract_excerpt
from monitor.market import summarize_bars
class MonitorTests(unittest.TestCase):
    def test_missing(self):
        self.assertIsNone(clean(float("nan")))
        self.assertIsNone(clean(pd.NA))
    def test_rsi(self):
        c=pd.Series(range(100,160),dtype=float)
        h=pd.DataFrame({"Close":c,"High":c+1,"Low":c-1,"Volume":100})
        self.assertAlmostEqual(technical(h)["rsi14"],100)
        self.assertAlmostEqual(technical(h)["volume_ratio20"],1)
    def test_completed_bar(self):
        idx=pd.date_range("2026-12-11 13:00",periods=5,freq="5min",tz="UTC")
        h=pd.DataFrame({"Close":[100,101,102,103,999]},index=idx)
        out=summarize_bars(h,datetime(2026,12,11,13,22,tzinfo=timezone.utc))
        self.assertEqual(out["close"],103)
        self.assertEqual(out["age_min"],2)
    def test_excerpts(self):
        e=extract_excerpt("<html><p>Our CET1 capital ratio was 14.5% and guidance is $2.50.</p></html>")
        self.assertTrue(any("14.5%" in x["text"] for x in e))
if __name__=="__main__":unittest.main()
