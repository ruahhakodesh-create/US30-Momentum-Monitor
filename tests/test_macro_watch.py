import unittest
from datetime import datetime, timedelta, timezone
from monitor import macro_watch as m
from monitor.api_monitor import event_key
from unittest.mock import patch

class FastMacroTests(unittest.TestCase):
    def setUp(self):
        self.target=datetime(2026,12,23,17,0,tzinfo=timezone.utc)
        self.at=self.target+timedelta(seconds=5)
        self.gas={"group":"EIA_GAS","reference_week":"2026-12-18","source":m.EIA_SCHEDULES["EIA_GAS"]}
    def test_gas_reference_period_and_no_guessed_release_time(self):
        text="EIA Natural Gas Storage Data\nTotal (12/18/26): 3,700 Bcf\nTotal (12/11/26): 3,756 Bcf\nNet change: -56 Bcf"
        d=m.parse_eia_gas(text,self.target,self.at,self.gas)
        self.assertEqual(d["reference_period"],"2026-12-18")
        self.assertIsNone(d["publication_time"])
        self.assertIsNone(m.parse_eia_gas(text.replace("12/18/26","12/11/26"),self.target,self.at,self.gas))
        self.assertIsNone(m.parse_eia_gas(text,self.target,self.target-timedelta(seconds=1),self.gas))
        e=m.as_event("EIA_GAS",d,self.target,self.at,self.gas)
        self.assertEqual(e["payload"]["publication_precision"],"API_OBSERVED_AT")
        self.assertEqual(event_key(e),event_key(m.as_event("EIA_GAS",d,self.target,self.at+timedelta(seconds=20),self.gas)))
    def test_bls_embargo_date_not_next_release_date(self):
        t=datetime(2026,12,10,13,30,tzinfo=timezone.utc)
        html="<main>Transmission of material in this release is embargoed until 8:30 a.m. (ET) Thursday, December 10, 2026. CONSUMER PRICE INDEX — November 2026. Increased 0.1 percent. Next release December 23, 2026.</main>"
        d=m.extract_bls(html,"BLS_CPI",t,t+timedelta(seconds=1),"https://www.bls.gov/news.release/cpi.nr0.htm")
        self.assertEqual(d["publication_time"],"2026-12-10T08:30:00-05:00")
        self.assertIsNone(m.extract_bls(html,"BLS_CPI",t+timedelta(days=13),t+timedelta(days=13,seconds=1),"https://www.bls.gov/news.release/cpi.nr0.htm"))
    def test_calendar_holiday_window(self):
        target,due=m.window(self.target-timedelta(minutes=4),{"entries":[{**self.gas,"scheduled_at":self.target.isoformat()}],"health":{"EIA_OIL":"OK","EIA_GAS":"OK"}})
        self.assertEqual(target,self.target)
        self.assertEqual([r["group"] for r in due],["EIA_GAS"])
    def test_unknown_calendar_is_probe_not_claim(self):
        target,due=m.window(datetime(2026,12,23,15,24,tzinfo=timezone.utc),{"entries":[],"health":{}})
        self.assertTrue(due)
        self.assertTrue(all(r["probe_only"] for r in due))
    def test_eia_old_oil_rejected(self):
        text="Weekly Petroleum Status Report\nWeek Ending,12/18/26,12/11/26\nUnits,thousand barrels\nCrude Oil,123,456\nMotor Gasoline,456,789"
        self.assertIsNotNone(m.parse_eia_oil(text,self.target,self.at,self.gas))
        self.assertIsNone(m.parse_eia_oil(text.replace("12/18/26","12/04/26"),self.target,self.at,self.gas))
    def test_current_oil_public_summary_and_csv(self):
        text="For the week ending December 18, 2026, U.S. refineries processed 17 million barrels per day. Commercial crude oil inventories (excluding the Strategic Petroleum Reserve) decreased 2.1 million barrels."
        d=m.parse_eia_oil_summary(text,self.target,self.at,self.gas)
        self.assertEqual(d["url"],m.EIA_OIL)
        self.assertIsNone(m.parse_eia_oil_summary(text.replace("December 18","December 11"),self.target,self.at,self.gas))
        csv="Release_Date,Date,Description,Sourcekey,Frequency,Value,Units,Suppression_Flag\n2026-12-23,2026-12-18,Crude oil,WCESTUS1,Weekly,420000,thousand barrels,\n"
        d2=m.parse_eia_oil_csv(csv,self.target,self.at,self.gas)
        self.assertEqual(d2["publication_time"],"2026-12-23")
        self.assertEqual(event_key(m.as_event("EIA_OIL",d,self.target,self.at,self.gas)),event_key(m.as_event("EIA_OIL",d2,self.target,self.at,self.gas)))
    def test_external_cron_preceding_quarter_hour(self):
        target=datetime(2026,12,23,13,30,tzinfo=timezone.utc)
        row={"group":"BEA","event":"GDP","scheduled_at":target.isoformat(),"source":m.BEA_SCHEDULE}
        found,due=m.window(target-timedelta(minutes=14,seconds=25),{"entries":[row],"health":{"BLS":"OK","BEA":"OK","CENSUS":"OK","DOL":"OK"}})
        self.assertEqual(found,target)
        self.assertEqual(due,[row])
    def test_macro_reserve_only_confirmed_imminent_window(self):
        target=datetime(2026,12,23,13,30,tzinfo=timezone.utc)
        cal={"entries":[{"scheduled_at":target.isoformat(),"group":"BEA","source":m.BEA_SCHEDULE}],"health":{"BEA":"OK"}}
        self.assertEqual(m.reserved_budget(cal,datetime(2026,12,23,0,10,tzinfo=timezone.utc)),0)
        self.assertEqual(m.reserved_budget(cal,target-timedelta(hours=2)),.60)
        self.assertEqual(m.reserved_budget(cal,target-timedelta(seconds=1)),.60)
        self.assertEqual(m.reserved_budget(cal,target+timedelta(seconds=1)),0)
        self.assertEqual(m.reserved_budget({"entries":[],"health":{}},target-timedelta(minutes=1)),0)
        self.assertEqual(m.reserved_budget({**cal,"health":{"BEA":"STALE_MIRROR"}},target-timedelta(minutes=1)),0)
        self.assertEqual(m.reserved_budget({**cal,"entries":[{**cal["entries"][0],"probe_only":True}]},target-timedelta(minutes=1)),0)
        gas={"entries":[{"scheduled_at":target.isoformat(),"group":"EIA_GAS","source":m.EIA_SCHEDULES["EIA_GAS"]}],"health":{"EIA_GAS":"OK"}}
        self.assertEqual(m.reserved_budget(gas,target-timedelta(minutes=1)),.60)
    def test_fed_monthly_calendar(self):
        html="<h4>December 2026</h4><h4>FOMC Meetings</h4><h6>Time:</h6><h6>Release Date(s):</h6><p>2:00 p.m.</p><p>FOMC Minutes</p><p>Meeting of December 8-9</p><p>30</p><p>2:30 p.m.</p><p>FOMC Press Conference</p><p>9</p><p>2:00 p.m.</p><p>FOMC Meeting</p><p>Two-day meeting</p><p>9</p><h4>Board Meetings</h4>"
        with patch("monitor.macro_watch.get",return_value=(html,"OK")):
            rows,status=m.fed_calendar(self.at)
        self.assertEqual(status,"OK")
        self.assertEqual({r["scheduled_at"] for r in rows},{"2026-12-30T14:00:00-05:00","2026-12-09T14:00:00-05:00"})
    def test_oil_fallback_csv_without_guessing(self):
        csv="Release_Date,Date,Description,Sourcekey,Frequency,Value,Units,Suppression_Flag\n2026-12-23,2026-12-18,Crude oil,WCESTUS1,Weekly,420000,thousand barrels,\n"
        with patch("monitor.macro_watch.get",side_effect=[("invalid report","OK"),(csv,"OK")]):
            rows,status=m.probe("EIA_OIL",self.target,self.gas,self.at)
        self.assertEqual(status,"OK")
        self.assertEqual(rows[0]["url"],m.EIA_OIL_CSV)
    def test_dol_official_schedule_with_holiday_and_regular_thursday(self):
        page="""<p>The UI Weekly Claims News Release is published each week on Thursday morning at 8:30am EST. Exceptions to this schedule occur when a Thursday falls on a Federal Holiday.</p>
        <table><tr><th>Release Date</th><th>Release Time</th></tr><tr><td>Wednesday, December 23rd, 2026</td><td>8:30 AM EST</td></tr><tr><td>Wednesday, November 10, 2027</td><td>8:30 AM EST</td></tr></table>"""
        with patch.object(m,"get",return_value=(page,"OK")):
            rows,status=m.dol_calendar(datetime(2026,12,22,12,tzinfo=timezone.utc))
        self.assertEqual(status,"OK")
        self.assertEqual([r["scheduled_at"] for r in rows],["2026-12-23T08:30:00-05:00","2026-12-31T08:30:00-05:00"])
        with patch.object(m,"get",return_value=("<html>Unavailable</html>","OK")):
            self.assertEqual(m.dol_calendar_live(self.at)[0],[])
        with patch.object(m,"dol_calendar_live",return_value=([],"HTTP_403")),patch.dict("os.environ",{"FRED_API_KEY":""}):
            rows,status=m.dol_calendar(datetime(2026,12,31,12,tzinfo=timezone.utc))
            self.assertEqual(status,"DOL_RULE_SNAPSHOT")
            self.assertIn("2027-01-07T08:30:00-05:00",[r["scheduled_at"] for r in rows])

    def test_dol_report_date_and_full_summary(self):
        target=datetime(2026,12,31,13,30,tzinfo=timezone.utc);at=target+timedelta(hours=3)
        body="""TRANSMISSION OF MATERIALS IN THIS RELEASE IS EMBARGOED UNTIL
        8:30 A.M. (Eastern) Thursday, December 31, 2026
        UNEMPLOYMENT INSURANCE WEEKLY CLAIMS
        SEASONALLY ADJUSTED DATA
        In the week ending December 26, the advance figure for seasonally adjusted initial claims was 188,000. The 4-week moving average was 186,250.
        The advance number for seasonally adjusted insured unemployment during the week ending December 19 was 1,637,000. UNADJUSTED DATA Exclude from summary."""
        url=m.dol_archive(target.astimezone(m.NY).date())
        d=m.extract_dol(body,target,at,url)
        self.assertEqual(d["reference_period"],"2026-12-26")
        self.assertEqual(d["publication_time"],"2026-12-31T08:30:00-05:00")
        self.assertIn("1,637,000",d["excerpt"]);self.assertNotIn("UNADJUSTED DATA",d["excerpt"])
        self.assertIsNone(m.extract_dol(body,target+timedelta(days=7),at+timedelta(days=7),url))
        self.assertIsNone(m.extract_dol(body,target,target-timedelta(seconds=1),url))
        item=m.calendar_row(m.DOL_GROUP,"US jobless claims",target,m.DOL_CAL)
        row=m.as_event(m.DOL_GROUP,d,target,at,item)
        fallback=m.as_event(m.DOL_GROUP,{**d,"url":m.DOL_LATEST},target,at,item)
        self.assertEqual(row["id"],fallback["id"])
        with patch.object(m,"now",return_value=at):
            self.assertTrue(m.direct_evidence(row))
            self.assertTrue(m.direct_evidence(fallback))
            self.assertFalse(m.direct_evidence(m.as_event(m.DOL_GROUP,{**d,"url":"https://example.com/data.pdf"},target,at,item)))
        cal={"entries":[item],"health":{"DOL":"OK"}}
        self.assertEqual(m.dol_due(cal,at),[item])
        self.assertEqual(m.dol_due(cal,target-timedelta(minutes=1)),[])
        self.assertEqual(m.dol_due(cal,at+timedelta(days=1)),[])
        self.assertTrue(m.dol_due({"entries":[],"health":{"DOL":"HTTP_403"}},at)[0]["probe_only"])

    def test_dol_fred_fallback_requires_new_vintage(self):
        from datetime import date
        target=datetime(2026,12,31,13,30,tzinfo=timezone.utc);at=target+timedelta(hours=1)
        item=m.calendar_row(m.DOL_GROUP,"US jobless claims",target,m.FRED_DOL_RELEASE)
        def observations(sid,day,ref,key):
            out={ref-timedelta(days=7):182000.0}
            if day==date(2026,12,31):out[ref]=188000.0
            return out,"OK"
        with patch.dict("os.environ",{"FRED_API_KEY":"test"}),patch.object(m,"fred_dol_observations",side_effect=observations),patch.object(m,"get",return_value=(None,"HTTP_403")):
            docs,status=m.probe(m.DOL_GROUP,target,item,at)
            self.assertEqual(status,"OK");self.assertEqual(docs[0]["publication_precision"],"API_OBSERVED_AT")
            self.assertIsNone(docs[0]["publication_time"]);self.assertEqual(docs[0]["reference_period"],"2026-12-26")
            self.assertIn("188,000",docs[0]["excerpt"])
            row=m.as_event(m.DOL_GROUP,docs[0],target,at,item)
            with patch.object(m,"now",return_value=at):self.assertTrue(m.direct_evidence(row))
            self.assertFalse(m.probe(m.DOL_GROUP,target,{**item,"probe_only":True},at)[0])
        with patch.dict("os.environ",{"FRED_API_KEY":"test"}),patch.object(m,"fred_dol_observations",side_effect=lambda sid,day,ref,key:({ref:188000.,ref-timedelta(days=7):182000.},"OK")):
            self.assertFalse(m.get_dol_fred(target,at,item)[0])

    def test_direct_evidence_refuses_other_host(self):
        d={"url":"https://evil.example/data","title":"EIA","excerpt":"data","reference_period":"2026-12-18","publication_precision":"API_OBSERVED_AT"}
        row=m.as_event("EIA_GAS",d,self.target,self.at,self.gas)
        with patch("monitor.macro_watch.now",return_value=self.at):
            self.assertEqual(m.direct_evidence(row),[])

if __name__=="__main__":unittest.main()
