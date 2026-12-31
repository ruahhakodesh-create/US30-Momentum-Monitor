import unittest
from datetime import datetime, timedelta, timezone
from monitor import information_coverage as c

AT=datetime(2026,12,21,17,tzinfo=timezone.utc)

def inputs(states, ages=None):
    ages=ages or {}
    return states,{k:{"status":v,"measured_at":(AT-timedelta(minutes=ages.get(k,1))).isoformat()} for k,v in states.items()}

def stock(daily="UNKNOWN",basis="NO_MATERIAL_IMPULSE",refs=(),blockers=()):
    return {"ticker":"CAT","daily":daily,"combined":daily,
            "daily_impact":None if daily=="UNKNOWN" else 0 if daily=="NEUTRAL" else 2,
            "combined_impact":None if daily=="UNKNOWN" else 0 if daily=="NEUTRAL" else 2,
            "fundamental":"UP","fundamental_impact":2,
            "daily_basis":basis,"event_keys":list(refs),"blocking_event_keys":list(blockers),
            "impulse_event_key":refs[0] if daily in ("UP","DOWN") else None}

def review(key="b",ticker="CAT",priority="H",status="candidate"):
    return {"event_key":key,"status":status,"published_at":AT.isoformat(),
            "payload":{"theme":"company_"+ticker if ticker else "macro","priority":priority,"title":"Potential material update"}}

class CoverageTests(unittest.TestCase):
    def covered(self,reviews=(),pending=(),tracked=()):
        h,m=inputs({"company_CAT":"HTTP_ERROR","ir_CAT":"NO_DATED_RELEASES","sec_CAT":"OK","yahoo_CAT":"OK"})
        return c.assess(["CAT"],h,m,reviews,pending,tracked,AT)

    def test_google_and_ir_fail_but_sec_and_yahoo_work(self):
        info=self.covered()
        self.assertEqual(info["companies"]["CAT"]["transport"],"COVERED")
        self.assertEqual(c.summarize(info,{"CAT":.0685})["covered_weight"],.0685)
        row=stock()
        self.assertEqual(c.reconcile({"assessments":[row]},info,[]),["CAT"])
        self.assertEqual((row["daily"],row["combined"],row["daily_impact"]),("NEUTRAL","UP",0))
        self.assertEqual((row["fundamental"],row["fundamental_impact"]),("UP",2))

    def test_no_recent_items_is_valid_primary_channel(self):
        h,m=inputs({"ir_CAT":"NO_RECENT_ITEMS","company_CAT":"OK","sec_CAT":"UNAVAILABLE","yahoo_CAT":"NO_RESULTS"})
        info=c.assess(["CAT"],h,m,[],[],at=AT)
        self.assertEqual(info["companies"]["CAT"]["transport"],"COVERED")

    def test_stale_yahoo_or_empty_feed_is_not_proof_of_coverage(self):
        h,m=inputs({"sec_CAT":"OK","yahoo_CAT":"OK","company_CAT":"NO_RESULTS"}, {"yahoo_CAT":76})
        info=c.assess(["CAT"],h,m,[],[],at=AT)
        self.assertEqual(info["companies"]["CAT"]["transport"],"SOURCE_GAP")
        row=stock("NEUTRAL")
        c.reconcile({"assessments":[row]},info,[])
        self.assertEqual((row["daily"],row["combined"],row["daily_impact"]),("UNKNOWN","UNKNOWN",None))
        self.assertFalse(info["companies"]["CAT"]["channels"]["yahoo"]["usable"])

    def test_fresh_validated_measurement_required(self):
        h,m=inputs({"sec_CAT":"OK","company_CAT":"OK"})
        del m["company_CAT"]
        self.assertEqual(c.assess(["CAT"],h,m,[],[],at=AT)["companies"]["CAT"]["transport"],"SOURCE_GAP")

    def test_a_real_pending_material_fact_is_not_neutralized(self):
        info=self.covered([review()])
        row=stock()
        c.reconcile({"assessments":[row]},info,[])
        self.assertEqual(info["companies"]["CAT"]["material_pending"],1)
        self.assertEqual(row["daily"],"UNKNOWN")
        self.assertEqual(row["coverage_diagnostic"],"MATERIAL_PENDING_OR_GAP")

    def test_moderate_unverified_tracked_fact_blocks_neutral(self):
        info=self.covered([review(priority="M",status="unverified")],tracked=["b"])
        row=stock("NEUTRAL")
        c.reconcile({"assessments":[row]},info,[])
        self.assertEqual(row["daily"],"UNKNOWN")

    def test_mere_unclassified_headline_count_does_not_invent_materiality(self):
        info=self.covered(pending=[review()])
        self.assertEqual(info["companies"]["CAT"]["unclassified"],1)
        self.assertEqual(info["companies"]["CAT"]["material_pending"],0)
        row=stock()
        c.reconcile({"assessments":[row]},info,[])
        self.assertEqual(row["daily"],"NEUTRAL")

    def test_indexwide_candidate_not_automatically_assigned_to_each_ticker(self):
        info=self.covered([review(ticker="")])
        self.assertEqual(info["companies"]["CAT"]["material_pending"],0)
        self.assertEqual(info["indexwide_material_pending"],1)
        row=stock(blockers=["b"])
        c.reconcile({"assessments":[row]},info,[])
        self.assertEqual(row["daily"],"UNKNOWN")

    def test_healthy_transport_does_not_override_model_ambiguity(self):
        info=self.covered()
        row=stock(basis="AMBIGUOUS_EVIDENCE",refs=["e"])
        c.reconcile({"assessments":[row]},info,[{"event_key":"e"}])
        self.assertEqual(row["daily"],"UNKNOWN")
        self.assertEqual(row["coverage_diagnostic"],"AMBIGUOUS_EVIDENCE")
        row=stock(basis="SOURCE_GAP")
        c.reconcile({"assessments":[row]},info,[])
        self.assertEqual(row["daily"],"UNKNOWN")
        self.assertEqual(row["coverage_diagnostic"],"UNSUPPORTED_UNKNOWN")

    def test_direction_is_never_created_by_coverage(self):
        row=stock("UP","VERIFIED_IMPULSE",refs=["e"])
        result={"direction":"UP","assessments":[row]}
        self.assertEqual(c.reconcile(result,self.covered(),[{"event_key":"e"}]),[])
        self.assertEqual(row["daily"],"UP")
        bad=stock("DOWN","NO_MATERIAL_IMPULSE",refs=["e"])
        c.reconcile({"assessments":[bad]},self.covered(),[{"event_key":"e"}])
        self.assertEqual(bad["daily"],"UNKNOWN")

    def test_unsupported_blocker_reference_is_not_a_fact(self):
        info=self.covered([review(ticker="WMT")])
        row=stock(basis="UNRESOLVED_FACT",blockers=["b","not-real"])
        c.reconcile({"assessments":[row]},info,[])
        self.assertEqual(row["blocking_event_keys"],[])
        self.assertEqual(row["daily"],"UNKNOWN")

    def test_separate_measured_source_limits_with_alternative_coverage(self):
        states={"company_CAT":"HTTP_ERROR","ir_CAT":"HTTP_ERROR","sec_CAT":"OK","yahoo_CAT":"OK",
                "company_HD":"OK","ir_HD":"NO_RECENT_ITEMS","sec_HD":"OK","yahoo_HD":"OK",
                "company_CVX":"HTTP_ERROR","ir_CVX":"HTTP_ERROR","sec_CVX":"OK","yahoo_CVX":"OK",
                "broad_macro":"HTTP_ERROR","broad_fed":"OK"}
        h,m=inputs(states,{"yahoo_CVX":76})
        info=c.assess(["CAT","HD","CVX"],h,m,[],[],at=AT)
        summary=c.summarize(info,{"CAT":.25,"HD":.5,"CVX":.25},health=h)
        self.assertEqual(summary["covered_count"],2)
        self.assertEqual(summary["limited_channel_weight"],.5) # count constituents only once
        self.assertEqual(summary["source_gap_weight"],.25)
        self.assertEqual(summary["limited_channel_tickers"],["CAT","CVX"])
        self.assertEqual(summary["broad_limited_channels"],["broad_macro"])
        self.assertEqual(info["companies"]["CAT"]["transport"],"COVERED")
        self.assertEqual(info["companies"]["CVX"]["transport"],"SOURCE_GAP")

if __name__=="__main__":unittest.main()
