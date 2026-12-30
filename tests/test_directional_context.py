import unittest
from monitor import directional_context as c

W={f"T{i:02}":1/30 for i in range(30)}

def rows(f="UP", d="NEUTRAL", base="NO_MATERIAL_IMPULSE"):
    return [{"ticker":t,"fundamental":f,"fundamental_impact":2 if f in c.SIGN else 0 if f=="NEUTRAL" else None,
             "daily":d,"daily_impact":2 if d in c.SIGN else 0 if d=="NEUTRAL" else None,
             "daily_basis":base,"combined":d,"combined_impact":2 if d in c.SIGN else 0 if d=="NEUTRAL" else None,
             "information_transport":"COVERED","blocking_event_keys":[]} for t in W]

class ContextTests(unittest.TestCase):
    def test_no_new_impulse_keeps_background_not_confirmed(self):
        for direction in ("UP","DOWN"):
            a=rows(f=direction)
            s=c.evaluate(a,W,confirmed="NO_DATA",risk="HIGH")
            self.assertEqual((s["bias"],s["state"],s["confirmed_direction"]),(direction,"BACKGROUND_INTACT","NO_DATA"))
            self.assertEqual(s["daily_mix"],"NO_IMPULSE")
            self.assertAlmostEqual(s["scores"]["combined"]["net"],s["scores"]["fundamental"]["net"])
            self.assertEqual(a[0]["combined"],"NEUTRAL") # historical record immutable
    def test_mixed_and_unknown_not_erased(self):
        a=rows()
        for x in a[:6]:x.update(daily="UNKNOWN",daily_impact=None,daily_basis="UNRESOLVED_FACT",combined="UNKNOWN",combined_impact=None)
        a[6].update(daily="UP",daily_impact=1,daily_basis="VERIFIED_IMPULSE",combined="UP",combined_impact=1)
        a[7].update(daily="DOWN",daily_impact=1,daily_basis="VERIFIED_IMPULSE",combined="DOWN",combined_impact=1)
        s=c.evaluate(a,W,"NO_DATA","HIGH")
        self.assertEqual((s["bias"],s["daily_mix"],s["confirmed_direction"]),("UP","MIXED","NO_DATA"))
        self.assertAlmostEqual(s["unknown_weight"],.2)
        self.assertTrue(s["counterevidence"])
    def test_real_opposition_alerts_before_confirmed_reversal(self):
        a=rows(d="DOWN",base="VERIFIED_IMPULSE")
        s=c.evaluate(a,W,confirmed="NO_DATA")
        self.assertEqual((s["bias"],s["state"]),("NEUTRAL","REVERSAL_RISK"))
        s=c.evaluate(a,W,confirmed="DOWN")
        self.assertEqual((s["bias"],s["state"]),("DOWN","OPPOSITE_EVIDENCE"))
    def test_non_decisive_fundamentals_do_not_create_bias(self):
        a=rows(f="UNKNOWN")
        s=c.evaluate(a,W)
        self.assertEqual(s["bias"],"NO_DATA")
    def test_incomplete_weights_rejected(self):
        with self.assertRaises(ValueError):c.evaluate(rows()[:-1],W)
    def test_source_gap_never_carried(self):
        a=rows()[0];a["information_transport"]="SOURCE_GAP"
        self.assertEqual(c.carry_background(a)["combined"],"NEUTRAL")
    def test_morning_weights_recompute_without_new_confirmation(self):
        signal={"id":"old","asof":"2026-12-21T19:04:00+00:00","direction":"NO_DATA","risk":"HIGH","evidence":{"assessments":rows(),"index_weights":W,"weight_date":"2026-12-18"}}
        weights={**W,"T00":.06,"T01":W["T01"]-(.06-W["T00"])}
        out=c.snapshot(signal,current_weights=weights,weight_date="2026-12-21")
        self.assertTrue(out["weights_recomputed"])
        self.assertEqual(out["weight_date"],"2026-12-21")
        self.assertEqual(out["confirmed_direction"],"NO_DATA")
        self.assertEqual(signal["evidence"]["index_weights"],W)
    def test_revised_background_and_opposing_daily_do_not_block_combined(self):
        a=rows(d="DOWN",base="VERIFIED_IMPULSE")
        for x in a:x.update(fundamental_impact=3,daily_impact=1,combined="UP",combined_impact=2)
        out=c.evaluate(a,W,confirmed="UP",scoring_method=c.scoring.METHOD)
        self.assertEqual((out["bias"],out["state"],out["combined_direction"]),("UP","BACKGROUND_WEAKENED","UP"))
        for x in a:x.update(fundamental_impact=1,daily_impact=3,combined="DOWN",combined_impact=2)
        out=c.evaluate(a,W,confirmed="DOWN",scoring_method=c.scoring.METHOD)
        self.assertEqual((out["bias"],out["state"]),("DOWN","OPPOSITE_EVIDENCE"))
    def test_revised_uncertainty_is_combined_not_daily(self):
        a=rows(d="UP",base="VERIFIED_IMPULSE")
        for x in a[:10]:x.update(combined="UNKNOWN",combined_impact=None)
        out=c.evaluate(a,W,confirmed="UP",scoring_method=c.scoring.METHOD)
        self.assertAlmostEqual(out["unknown_weight"],1/3)
        self.assertEqual(out["combined_known_direction"],"UP")
    def test_current_pressure_has_priority_for_both_directions(self):
        for f,d in (("UP","DOWN"),("DOWN","UP")):
            a=rows(f=f,d=d,base="VERIFIED_IMPULSE")
            for x in a:x.update(fundamental_impact=3,daily_impact=1,combined=f,combined_impact=2)
            out=c.evaluate(a,W,confirmed="NEUTRAL",scoring_method=c.scoring.METHOD,signal_policy=c.scoring.SESSION_POLICY)
            self.assertEqual((out["bias"],out["session_direction"],out["combined_direction"],out["state"]),(d,d,f,"SESSION_CONTRARY_BACKGROUND"))
    def test_current_pressure_neutral_and_unknown_are_distinct(self):
        a=rows()
        out=c.evaluate(a,W,scoring_method=c.scoring.METHOD,signal_policy=c.scoring.SESSION_POLICY)
        self.assertEqual((out["bias"],out["state"]),("NEUTRAL","SESSION_NO_PRESSURE"))
        for x in a[:5]:
            x.update(daily="UNKNOWN",daily_impact=None,daily_basis="UNRESOLVED_FACT",combined="UNKNOWN",combined_impact=None)
        a[5].update(daily="DOWN",daily_impact=1,daily_basis="VERIFIED_IMPULSE",combined="UP",combined_impact=1)
        out=c.evaluate(a,W,scoring_method=c.scoring.METHOD,signal_policy=c.scoring.SESSION_POLICY)
        self.assertEqual((out["bias"],out["session_known_direction"],out["state"]),("NO_DATA","DOWN","SESSION_UNRESOLVED"))
        self.assertAlmostEqual(out["unknown_weight"],5/30)
    def test_current_pressure_when_combined_unknown(self):
        a=rows(f="UNKNOWN",d="UP",base="VERIFIED_IMPULSE")
        for x in a:x.update(combined="UNKNOWN",combined_impact=None)
        out=c.evaluate(a,W,scoring_method=c.scoring.METHOD,signal_policy=c.scoring.SESSION_POLICY)
        self.assertEqual((out["bias"],out["combined_direction"],out["state"]),("UP","NO_DATA","SESSION_INDEPENDENT"))
        self.assertEqual(out["unknown_weight"],0)
    def test_snapshot_current_weight_refresh_validates_daily_not_background(self):
        a=rows(f="UP",d="DOWN",base="VERIFIED_IMPULSE")
        for x in a:x.update(fundamental_impact=3,daily_impact=1,combined="UP",combined_impact=2)
        signal={"id":"old","asof":"2026-12-30T15:00:00+00:00","direction":"DOWN","risk":"HIGH","evidence":{"assessments":a,"index_weights":W,"scoring_method":c.scoring.METHOD,"signal_policy":c.scoring.SESSION_POLICY}}
        weights={**W,"T00":.06,"T01":W["T01"]-(.06-W["T00"])}
        out=c.snapshot(signal,current_weights=weights)
        self.assertEqual((out["bias"],out["confirmed_direction"]),("DOWN","DOWN"))
        self.assertTrue(out["weights_recomputed"])
    def test_snapshot_keeps_original_time(self):
        s={"id":"old","asof":"2026-12-21T19:04:00+00:00","direction":"NO_DATA","risk":"HIGH","evidence":{"assessments":rows(),"index_weights":W}}
        out=c.snapshot(s,{"unclassified_total":400},checked_at="2026-12-22T08:30:00+00:00")
        self.assertEqual(out["analysis_at"],s["asof"])
        self.assertEqual(out["coverage"]["unclassified_total"],400)
        self.assertEqual(out["analysis_id"],"old")

if __name__=="__main__":unittest.main()
