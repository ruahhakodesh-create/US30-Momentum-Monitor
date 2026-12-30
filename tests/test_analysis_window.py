import unittest
from contextlib import ExitStack
from datetime import datetime, timezone
from unittest.mock import Mock, patch
from monitor import analysis_window as w


class AnalysisWindowTests(unittest.TestCase):
    def utc(self, month, hour, minute=0):
        return datetime(2026, month, 21, hour, minute, tzinfo=timezone.utc)

    def test_warsaw_winter(self):
        for hour, minute, expected in [(7,59,False),(8,0,True),(19,59,True),(20,0,True),(20,3,True),(20,59,True),(21,0,False),(23,59,False),(0,0,False)]:
            self.assertEqual(w.is_open(self.utc(12,hour,minute)),expected)

    def test_warsaw_summer(self):
        for hour, minute, expected in [(6,59,False),(7,0,True),(18,59,True),(19,0,True),(19,3,True),(19,59,True),(20,0,False)]:
            self.assertEqual(w.is_open(self.utc(7,hour,minute)),expected)

    def test_weekends_closed_in_warsaw(self):
        for month,days,hour in [(12,(19,20),12),(7,(18,19),12)]:
            for day in days:
                self.assertFalse(w.is_open(datetime(2026,month,day,hour,tzinfo=timezone.utc)))
        self.assertTrue(w.is_open(datetime(2026,12,21,8,tzinfo=timezone.utc)))

    def test_no_paid_openai_or_exa_when_closed(self):
        from monitor import api_monitor as m, exa_research as exa
        for closed in [datetime(2026,12,25,12,tzinfo=timezone.utc),self.utc(12,21),datetime(2026,12,19,12,tzinfo=timezone.utc),datetime(2026,12,20,12,tzinfo=timezone.utc)]:
            db=Mock()
            with patch.object(m,"now",return_value=closed),patch.object(m.requests,"post") as post:
                with self.assertRaises(w.WindowClosed):
                    m.api_request(db,m.LUNA,"classify","test",{},10)
                post.assert_not_called();db.call.assert_not_called()
            with patch.dict("os.environ",{"EXA_API_KEY":"synthetic"}),patch.object(exa.requests,"post") as post,patch.object(exa,"exa_usage") as usage:
                self.assertEqual(exa.exa_search(db,{"event_key":"e"},closed),[])
                post.assert_not_called();usage.assert_not_called()

    def test_holiday_paid_window_and_first_following_session(self):
        at=datetime(2026,12,25,12,tzinfo=timezone.utc)
        self.assertFalse(w.is_open(at))
        with self.assertRaisesRegex(w.WindowClosed,w.HOLIDAY_REASON):
            w.require_open(at)
        self.assertTrue(w.is_open(datetime(2026,12,28,8,tzinfo=timezone.utc)))
        from monitor import hourly_monitor as h, morning_weights as weights
        monday=datetime(2026,12,28,9,tzinfo=timezone.utc)
        self.assertEqual(h.session_start(monday).date().isoformat(),"2026-12-24")
        self.assertEqual(weights.expected_date(monday),"2026-12-24")
        db=Mock()
        self.assertFalse(h.claim(db,at))
        db.assert_not_called()
        with patch.object(h,"now",return_value=at):
            self.assertEqual(h.run(db,"test","market")[0],"PAUSED")
        db.get.assert_not_called()

    def test_collector_entrypoint_skips_before_database_or_sources(self):
        from monitor import run
        at=datetime(2026,12,25,12,tzinfo=timezone.utc)
        for mode in ("market","weights","daily","all"):
            with patch.object(run,"now",return_value=at),patch.object(run,"DB") as db,patch("sys.argv",["monitor.run","--mode",mode]):
                run.main()
                db.assert_not_called()

    def test_reservation_crossing_cutoff_does_not_send_request(self):
        from monitor import api_monitor as m
        before=self.utc(12,20,59);after=self.utc(12,21)
        db=Mock();db.call.return_value="reserve-test"
        with patch.object(m,"now",side_effect=[before,before,after]),patch.object(m,"MACRO_RESERVE",0),patch.object(m.requests,"post") as post:
            with self.assertRaises(w.WindowClosed):
                m.api_request(db,m.LUNA,"classify","test",{},10)
            post.assert_not_called()
            self.assertEqual(db.call.call_args.kwargs["json"]["cost_usd"],0)
            self.assertEqual(db.call.call_args.kwargs["json"]["status"],"SKIPPED_WINDOW_CLOSED")

    def test_night_collects_sources_without_paid_analysis_or_signal(self):
        from monitor import api_monitor as m
        night=self.utc(12,21)
        db=Mock()
        roster=["AAPL"]
        fund={"roster":roster,"day":"2026-12-21","rows":[{"ticker":"AAPL","weight":1.0}]}
        with ExitStack() as st:
            st.enter_context(patch.object(m,"now",return_value=night))
            st.enter_context(patch.object(m,"get_fundamentals",return_value=fund))
            st.enter_context(patch.object(m,"control",return_value={"enabled":True}))
            company=st.enter_context(patch.object(m,"collect_company_news",return_value={"company_AAPL":"OK"}))
            sec=st.enter_context(patch.object(m,"collect_sec_news",return_value={}))
            st.enter_context(patch.object(m.sources,"collect_primary",return_value={}))
            st.enter_context(patch.object(m.sources,"collect_yahoo",return_value={}))
            st.enter_context(patch.object(m.sources,"macro_context",return_value={"vendor_events":[],"survey_consensus":[],"official_release_schedule":[]}))
            st.enter_context(patch.object(m.sources,"state",return_value={}))
            st.enter_context(patch.object(m.bls,"collect",return_value={}))
            st.enter_context(patch.object(m.bls,"context",return_value={"series":{}}))
            st.enter_context(patch.object(m.exa_research,"get_exa_status",return_value={}))
            st.enter_context(patch.object(m,"latest",return_value=None))
            paid=st.enter_context(patch.object(m,"api_request"))
            candidates=st.enter_context(patch.object(m,"collect_candidates"))
            reaction=st.enter_context(patch.object(m.impulse,"refresh"))
            status,report=m.run_monitor(db,"market")
        self.assertEqual(status,"PAUSED",report)
        self.assertEqual(report["analysis"],w.PAUSE_REASON)
        company.assert_called_once();sec.assert_called_once()
        paid.assert_not_called();candidates.assert_not_called();reaction.assert_not_called()
        self.assertEqual([c.args[0] for c in db.upsert.call_args_list],["api_monitor_runs"])


if __name__ == "__main__":
    unittest.main()
