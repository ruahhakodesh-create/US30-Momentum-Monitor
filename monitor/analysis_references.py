"""Lossless, request-scoped references for full AI analysis.

The materiality gate uses a different, potentially cached E/B catalogue.
Only the current verified-event catalogue can support an analysis. Unresolved
headlines are a separate namespace and can never be decoded as evidence.
"""
from copy import deepcopy
import re


class AnalysisReferences:
    def __init__(self, events, policy=None):
        self.verified = {f"V{i}": k for i, k in enumerate(sorted({e["event_key"] for e in events}))}
        self.unresolved = {f"U{i}": k for i, k in enumerate(sorted({r["event_key"] for r in (policy or {}).get("unresolved", [])}))}
        self.v = {k: v for v, k in self.verified.items()}
        self.u = {k: v for v, k in self.unresolved.items()}

    @staticmethod
    def _encode(keys, aliases):
        return [aliases[k] for k in (keys or []) if isinstance(k, str) and k in aliases]

    def events(self, events):
        return [{**e, "event_key": self.v[e["event_key"]]} for e in events]

    def new_keys(self, keys):
        return self._encode(keys, self.v)

    def coverage(self, coverage):
        data = deepcopy(coverage)
        info = data.get("company_information")
        if info:
            for row in info.get("companies", {}).values():
                row["blocking_keys"] = self._encode(row.get("blocking_keys"), self.u)
            for row in info.get("unresolved", []):
                row["event_key"] = self.u[row["event_key"]]
        return data

    def prior(self, prior):
        if not prior:
            return prior
        data = deepcopy(prior)
        data["active_event_keys"] = self._encode(data.get("active_event_keys"), self.v)
        for a in data.get("assessments") or []:
            a["event_keys"] = self._encode(a.get("event_keys"), self.v)
            a["impulse_event_key"] = self.v.get(a.get("impulse_event_key"))
            a["blocking_event_keys"] = self._encode(a.get("blocking_event_keys"), self.u)
        # Prior prose may mention a V/U alias from a different request. Do
        # not let a historical label accidentally point at a new fact.
        for row in [data, *(data.get("assessments") or [])]:
            for field in ("reason", "fundamental_summary", "daily_summary", "fundamental_reason", "daily_reason", "combined_reason"):
                if isinstance(row.get(field), str):
                    row[field] = re.sub(r"\b[VU][0-9]+\b", "[dawny identyfikator]", row[field])
        return data

    def gate(self, gate):
        # The cached gate's E/B numbers in free-text reasons may no longer
        # refer to the current catalogue. Pass the decoded canonical keys,
        # independently verified facts, and reason for escalation (basis).
        gate = gate or {}
        verdict = gate.get("verdict") or {}
        return {"verdict": {"action": verdict.get("action"), "basis": verdict.get("basis"),
                            "evidence_keys": self._encode(verdict.get("evidence_keys"), self.v),
                            "blocking_keys": self._encode(verdict.get("blocking_keys"), self.u)},
                "coverage_evidence_keys": self._encode(gate.get("coverage_evidence_keys"), self.v),
                "resolved_blockers": [{"status": r.get("status"),
                                        "evidence_key": self.v.get(r.get("verified_duplicate_of", r.get("event_key")))}
                                       for r in gate.get("resolved_blockers", [])]}

    @staticmethod
    def _decode(keys, aliases, field):
        if not isinstance(keys, list) or any(not isinstance(k, str) or k not in aliases for k in keys):
            raise RuntimeError("Unsupported analysis evidence reference: " + field)
        return [aliases[k] for k in keys]

    def decode(self, result):
        """Reject every unknown evidence ID; never guess, strip or reassign it."""
        data = deepcopy(result)
        data["change_event_keys"] = self._decode(data.get("change_event_keys"), self.verified, "change_event_keys")
        rows = data.get("assessments")
        if not isinstance(rows, list) or any(not isinstance(a, dict) for a in rows):
            raise RuntimeError("Invalid analysis assessments")
        for a in rows:
            a["event_keys"] = self._decode(a.get("event_keys"), self.verified, "event_keys")
            if "impulse_event_key" not in a:
                raise RuntimeError("Missing impulse reference")
            k = a["impulse_event_key"]
            if k is not None:
                a["impulse_event_key"] = self._decode([k], self.verified, "impulse_event_key")[0]
            # As before, unrecognised OPTIONAL blockers provide no evidence.
            # Reconciliation separately checks their scope and retains uncertainty.
            supplied = a.get("blocking_event_keys")
            a["blocking_event_keys"] = [self.unresolved[k] for k in supplied if isinstance(k, str) and k in self.unresolved] if isinstance(supplied, list) else []
        return data
