"""Standard OpenAI text pricing, including implicit 30-minute cache writes.

Sources: OpenAI model/pricing and prompt-caching documentation (2026-12-22).
Reserve the maximum output and all input at the default cache-write rate;
never assume a cache hit before receiving actual usage. Search context is
still an estimate, unlike an exact tool-free Responses input token count.
"""
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP

METHOD = "standard_cache_v1"
D = Decimal
RATES = {
    "gpt-6.2-sol": (D("2"), D("10"), D(".10")),
    "gpt-6-luna": (D(".1"), D(".5"), D(".01")),
}
LONG_INPUT = 272000  # documented short/long pricing boundary


def rates(model, tokens):
    ip, op, hit = RATES[model]
    if tokens > LONG_INPUT:
        ip, op, hit = ip*2, op*D("1.5"), hit*2
    return ip, op, hit, ip*D("1.25"), ip*D("2.5")


def reserve(model, input_tokens, max_output, search_calls=0, uncached=False):
    """Upper bound for a tool-free request; preserve existing safety margin."""
    ip, op, _, write30, _ = rates(model, input_tokens)
    cost = (input_tokens*(ip if uncached else write30) + max_output*op)/D(1000000) + search_calls*D(".01") + D(".005")
    return float(cost.quantize(D(".00001"), rounding=ROUND_CEILING))


def is_count(v):
    return type(v) is int and v >= 0


def settled_cost(model, usage, searches=0, uncached=False):
    """Measured token consumption priced by cache class. None retains reserve."""
    if not isinstance(usage, dict):
        return None
    n, out = usage.get("input_tokens"), usage.get("output_tokens")
    if not is_count(n) or not is_count(out):
        return None
    ip, op, hit_rate, write30, write12 = rates(model, n)
    details = usage.get("input_tokens_details")
    # No cache breakdown: do not claim a discount. The request uses the
    # default 30-minute lifetime; treat all input as potential writes.
    in_cost = n*(ip if uncached else write30)
    if isinstance(details, dict):
        hit = details.get("cached_tokens", 0)
        wr = details.get("cache_write_tokens", 0)
        breakdown = details.get("cache_write_tokens_details") or {}
        wr12 = breakdown.get("ttl_12h_tokens", 0) if isinstance(breakdown, dict) else None
        wr30 = breakdown.get("ttl_30m_tokens", wr-wr12 if is_count(wr) and is_count(wr12) else None) if isinstance(breakdown, dict) else None
        if all(is_count(x) for x in (hit, wr, wr12, wr30)) and hit+wr <= n and wr12+wr30 == wr:
            in_cost = (n-hit-wr)*ip + hit*hit_rate + wr30*write30 + wr12*write12
    cost = (in_cost + out*op)/D(1000000) + searches*D(".01")
    return float(cost.quantize(D(".000001"), rounding=ROUND_HALF_UP))
