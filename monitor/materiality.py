"""Materiality gate: cheap classification before expensive full analysis.

A HOLD is not a new trading signal. Verified facts remain in the existing
review table; held keys are carried forward until the next full analysis.
Only confirmed resolution of specifically identified blockers can trigger
a coverage-only reassessment. Counts or missing/expired rows cannot.
"""
def relevant_blockers(reviews, previous_keys=()):
    previous_keys=set(previous_keys)
    rows=[]
    for r in reviews:
        if r.get("status") not in ("candidate","unverified"):continue
        p=r.get("payload") or {}
        rows.append({"event_key":r["event_key"],"status":r["status"],
                     "title":str(p.get("title") or "")[:240],"theme":p.get("theme"),
                     "priority":p.get("priority") or "UNKNOWN"})
    # Preserve previously identified blockers before selecting other candidates.
    rows.sort(key=lambda r:(r["event_key"] not in previous_keys,r["priority"]!="H",r["status"]!="unverified",r["event_key"]))
    return rows

def resolved_blockers(previous_keys,reviews):
    # Expiry, disappearance or incomplete review is not evidence of resolution.
    by={r["event_key"]:r for r in reviews}
    resolved=[]
    for key in sorted(set(previous_keys)):
        r=by.get(key)
        if not r:continue
        status=r.get("status")
        if status in ("verified","processed","irrelevant"):
            resolved.append({"event_key":key,"status":status})
        elif status=="duplicate":
            ref=(r.get("payload") or {}).get("duplicate_of")
            if ref and by.get(ref,{}).get("status") in ("verified","processed"):
                resolved.append({"event_key":key,"status":status,"verified_duplicate_of":ref})
    return resolved

def validate_verdict(result,allowed_evidence,allowed_blockers,allow_coverage=False,allow_fundamental=False):
    if not isinstance(result,dict) or result.get("action") not in ("ANALYZE","HOLD"):
        raise RuntimeError("Invalid materiality action")
    reason=result.get("reason")
    if not isinstance(reason,str) or not reason.strip():raise RuntimeError("Missing materiality reason")
    basis=result.get("basis")
    if basis not in ("NEW_EVIDENCE","FUNDAMENTAL_CHANGE","BLOCKER_RESOLVED","NO_MATERIAL_CHANGE"):
        raise RuntimeError("Invalid materiality basis")
    keys=result.get("evidence_keys");blockers=result.get("blocking_keys")
    if not isinstance(keys,list) or any(not isinstance(k,str) or k not in allowed_evidence for k in keys):
        raise RuntimeError("Invalid materiality evidence reference")
    if not isinstance(blockers,list) or any(not isinstance(k,str) or k not in allowed_blockers for k in blockers):
        raise RuntimeError("Invalid materiality blocker reference")
    if result["action"]=="ANALYZE":
        if basis=="NEW_EVIDENCE" and not keys:raise RuntimeError("Materiality escalation without evidence")
        if basis=="FUNDAMENTAL_CHANGE" and not allow_fundamental:raise RuntimeError("No verified material fundamental change")
        if basis=="BLOCKER_RESOLVED" and (not allow_coverage or not keys):raise RuntimeError("Coverage escalation without resolved blocker and evidence")
        if basis=="NO_MATERIAL_CHANGE":raise RuntimeError("Materiality escalation without material change")
    elif basis!="NO_MATERIAL_CHANGE":
        raise RuntimeError("Inconsistent materiality hold")
    return {"action":result["action"],"basis":basis,"reason":reason[:800],
            "evidence_keys":list(dict.fromkeys(keys)),"blocking_keys":list(dict.fromkeys(blockers))}
