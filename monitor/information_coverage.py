"""Per-constituent information availability, not probability or evidence of direction.

A failed transport never erases usable alternatives. A healthy transport is
not proof that all news has been found or that a stock is directionless.
"""
from datetime import datetime, timezone

METHOD = "multi_channel_v1"
CHANNELS = ("company_", "yahoo_", "sec_", "ir_")
USABLE = {"OK", "NO_RECENT_ITEMS"}
BASES = ("VERIFIED_IMPULSE", "VERIFIED_BALANCE", "NO_MATERIAL_IMPULSE",
         "SOURCE_GAP", "UNRESOLVED_FACT", "AMBIGUOUS_EVIDENCE")


def observed_time(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else None
    except (ValueError, TypeError):
        return None


def channel_state(name, health, metrics, at):
    meta = metrics.get(name) or {}
    status = health.get(name, "UNAVAILABLE")
    measured = observed_time(meta.get("measured_at"))
    # Yahoo is deliberately cached for 60 min; never refresh its timestamp
    # merely because a later analytical run reused that cache.
    window = 75 if name.startswith("yahoo_") else 45
    age = (at - measured).total_seconds() / 60 if measured else None
    usable = (status in USABLE and meta.get("status") == status and
              age is not None and 0 <= age <= window)
    return {"status": status, "usable": usable,
            "age_min": round(age, 1) if age is not None else None}


def affected_tickers(row, roster):
    p = row.get("payload") or {}
    theme = str(p.get("theme") or "")
    found = {theme[8:]} if theme.startswith("company_") else set()
    affected = p.get("affected") or []
    if isinstance(affected, list):
        found.update(x.upper().strip() for x in affected if isinstance(x, str))
    return sorted(found & set(roster))


def assess(roster, health, metrics, reviews, pending, tracked=(), at=None):
    """Use only actually measured feed states and unresolved review rows.
    The roster and transport health are no substitute for verified facts.
    """
    at = at or datetime.now(timezone.utc)
    tracked = set(tracked)
    seen = {r["event_key"] for r in reviews}
    remaining = [r for r in pending if r["event_key"] not in seen]
    candidates = []
    for r in reviews:
        if r.get("status") not in ("candidate", "unverified"):
            continue
        p = r.get("payload") or {}
        key = r["event_key"]
        if p.get("session_queue")=="WATCH" and key not in tracked:continue
        tickers = affected_tickers(r, roster)
        # A headline explicitly scoped to a different issuer is not an
        # unscoped index-wide event merely because that issuer is absent.
        if str(p.get("theme") or "").startswith("company_") and not tickers:
            continue
        candidates.append({"event_key": key, "status": r["status"],
                           "priority": p.get("priority") or "UNKNOWN", "tracked": key in tracked,
                           "ticker_refs": tickers,
                           "theme": p.get("theme"), "title": str(p.get("title") or "")[:180],
                           "published_at": r.get("published_at")})
    candidates.sort(key=lambda r: (not r["tracked"], r["priority"] != "H", r["status"] != "unverified",
                                  -(observed_time(r["published_at"]).timestamp() if observed_time(r["published_at"]) else 0)))
    critical = [r for r in candidates if r["tracked"] or r["priority"] == "H"]
    # Unclassified headlines are not confirmed material. Keep their counts
    # visible, rather than inventing a blocker for every headline.
    out = {}
    selected = {}
    for ticker in roster:
        ch = {prefix[:-1]: channel_state(prefix + ticker, health, metrics, at) for prefix in CHANNELS}
        primary = any(ch[k]["usable"] for k in ("sec", "ir"))
        discovery = any(ch[k]["usable"] for k in ("company", "yahoo"))
        local = [r for r in candidates if ticker in r["ticker_refs"]]
        blockers = [r for r in critical if ticker in r["ticker_refs"]]
        for r in local[:1] + blockers[:6]:
            selected[r["event_key"]] = r
        out[ticker] = {
            "transport": "COVERED" if primary and discovery else "SOURCE_GAP",
            "channels": ch,
            "material_pending": len(blockers),
            "blocking_keys": [r["event_key"] for r in blockers[:6]],
            "pending_review": len(local),
            "unclassified": sum(ticker in affected_tickers(r, roster) for r in remaining),
        }
    # Index-wide unresolved facts must be available to the model, not assigned
    # to every company mechanically. It must link a real blocker to a stock.
    global_rows = [r for r in candidates if not r["ticker_refs"]]
    for r in global_rows[:12]:
        selected[r["event_key"]] = r
    return {"method": METHOD, "companies": out,
            "unresolved": list(selected.values()),
            "indexwide_material_pending": sum(not r["ticker_refs"] for r in critical),
            "unclassified_total": len(remaining)}


def summarize(policy, weights, health=None):
    rows = policy["companies"]
    # Measured data transport degradation, not probability of missing news.
    # Count the weight of each affected constituent once, even when multiple
    # channels fail. A working alternate keeps COVERED but not full redundancy.
    limited=[t for t,r in rows.items() if any(not c["usable"] for c in r["channels"].values())]
    gaps=[t for t,r in rows.items() if r["transport"]!="COVERED"]
    broad_limited=sorted(k for k,v in (health or {}).items() if not k.startswith(CHANNELS) and v not in USABLE)
    return {
        "source_limit_method":"measured_channel_redundancy_v1",
        "limited_channel_weight":round(sum(weights[t] for t in limited),6),
        "limited_channel_tickers":limited,
        "source_gap_weight":round(sum(weights[t] for t in gaps),6),
        "broad_limited_channels":broad_limited,
        "method": METHOD,
        "covered_count": sum(r["transport"] == "COVERED" for r in rows.values()),
        "covered_weight": round(sum(weights.get(t, 0) for t, r in rows.items() if r["transport"] == "COVERED"), 6),
        "source_gap_tickers": [t for t, r in rows.items() if r["transport"] != "COVERED"],
        "material_pending_tickers": [t for t, r in rows.items() if r["material_pending"]],
        "indexwide_material_pending": policy["indexwide_material_pending"],
        "unclassified_total": policy["unclassified_total"],
    }


def for_model(policy):
    """Compact representation: timestamps and full transport diagnostics
    are retained in the ledger, not repeated in every paid prompt."""
    return {"method": METHOD, "companies": {t:{
        "transport":r["transport"],
        "usable_channels":[k for k,v in r["channels"].items() if v["usable"]],
        "other_channels":{k:v["status"] for k,v in r["channels"].items() if not v["usable"]},
        "material_pending":r["material_pending"],"blocking_keys":r["blocking_keys"],
        "pending_review":r["pending_review"],"unclassified":r["unclassified"]}
        for t,r in policy["companies"].items()},
        "unresolved":policy["unresolved"],
        "indexwide_material_pending":policy["indexwide_material_pending"],
        "unclassified_total":policy["unclassified_total"]}

def reconcile(result, policy, events):
    """Correct a contradiction only if the model explicitly states that no
    material impulse exists. Never infer absence of an impulse from a feed.
    Keep genuine source gaps, specific unresolved facts and ambiguity unknown.
    Never promote a model's index-level signal to a directional recommendation.
    """
    known = {e["event_key"] for e in events}
    unresolved = {r["event_key"]: r for r in policy["unresolved"]}
    corrections = []
    for a in result.get("assessments", []):
        ticker = a.get("ticker")
        row = policy["companies"].get(ticker)
        if row is None:
            continue  # main validator rejects incorrect roster
        basis = a.get("daily_basis")
        supplied = a.get("blocking_event_keys")
        if not isinstance(supplied, list) or any(not isinstance(k, str) for k in supplied):
            supplied = []
        refs = [k for k in supplied if k in unresolved and
                (not unresolved[k]["ticker_refs"] or ticker in unresolved[k]["ticker_refs"])]
        a["blocking_event_keys"] = list(dict.fromkeys(refs))
        a["information_transport"] = row["transport"]
        a["daily_basis"] = basis if basis in BASES else "UNSPECIFIED"
        adequate = row["transport"] == "COVERED"
        material_pending = bool(row["material_pending"] or refs)
        # Model may not claim no impulse solely from transport. Its explicit
        # evidence assessment is necessary and the known material queue vetoes.
        if basis == "NO_MATERIAL_IMPULSE" and a.get("daily") in ("NEUTRAL", "UNKNOWN"):
            target = "NEUTRAL" if adequate and not material_pending else "UNKNOWN"
            combined = a.get("fundamental") if target == "NEUTRAL" else "UNKNOWN"
            combined_impact = a.get("fundamental_impact") if target == "NEUTRAL" else None
            changed = (a.get("daily") != target or a.get("combined") != combined
                       or a.get("combined_impact") != combined_impact)
            if changed:
                a["pre_coverage_daily"] = a.get("daily")
                a["pre_coverage_combined"] = a.get("combined")
                a.update(daily=target, combined=combined, daily_impact=0 if target=="NEUTRAL" else None,
                         combined_impact=combined_impact, impulse_event_key=None)
                if target == "NEUTRAL":
                    a["daily_reason"] = "Brak materialnego impulsu wg oceny AI; działające alternatywne kanały."
                    a["combined_reason"] = "Brak nowego materialnego impulsu; utrzymuję ocenę fundamentalną jako tło kierunkowe."
                else:
                    a["daily_reason"] = "Istotna luka źródłowa lub oczekujący materialny fakt; brak rozstrzygnięcia."
                    a["combined_reason"] = "Brak wystarczającej oceny bieżącej; nie przenoszę samego tła."
                corrections.append(ticker)
            a["coverage_diagnostic"] = "NO_IMPULSE_COVERED" if target=="NEUTRAL" else "MATERIAL_PENDING_OR_GAP"
        elif a.get("daily") == "UNKNOWN":
            # Never silently turn a failed or unsupported unknown into neutral.
            diag = "SOURCE_GAP" if not adequate else "UNRESOLVED_FACT" if material_pending else "AMBIGUOUS_EVIDENCE" if basis=="AMBIGUOUS_EVIDENCE" and any(k in known for k in a.get("event_keys",[])) else "UNSUPPORTED_UNKNOWN"
            a["coverage_diagnostic"] = diag
            if a.get("combined") == "NEUTRAL":
                a.update(combined="UNKNOWN", combined_impact=None,
                         combined_reason="Brak rozstrzygnięcia wpływu bieżącego; nie traktuję jako neutralności.")
                corrections.append(ticker)
        elif a.get("daily") == "NEUTRAL":
            # A balance claim needs actual verified facts, not an empty
            # list or a guessed rationale. A known blocker cannot be ignored.
            if basis != "VERIFIED_BALANCE" or not any(k in known for k in a.get("event_keys",[])) or material_pending:
                a.update(daily="UNKNOWN", combined="UNKNOWN", daily_impact=None, combined_impact=None,
                         impulse_event_key=None, daily_reason="Brak udokumentowanego bilansu lub nierozstrzygnięty materialny fakt.",
                         combined_reason="Niepotwierdzony bilans bieżący nie upoważnia do neutralności.",
                         coverage_diagnostic="UNSUPPORTED_NEUTRAL")
                corrections.append(ticker)
            else:
                a["coverage_diagnostic"] = "VERIFIED_BALANCE"
        elif a.get("daily") in ("UP", "DOWN") and basis != "VERIFIED_IMPULSE":
            a.update(daily="UNKNOWN", combined="UNKNOWN", daily_impact=None, combined_impact=None,
                     impulse_event_key=None, daily_reason="Niespójna kwalifikacja bieżącego impulsu.",
                     combined_reason="Brak jednoznacznego potwierdzenia bieżącego impulsu.",
                     coverage_diagnostic="INCONSISTENT_BASIS")
            corrections.append(ticker)
        else:
            # Directional assessments remain subject to the existing strict
            # verified-event/impact/weighted guard. Coverage doesn't invent one.
            a["coverage_diagnostic"] = "VERIFIED_IMPULSE"
    return sorted(set(corrections))
