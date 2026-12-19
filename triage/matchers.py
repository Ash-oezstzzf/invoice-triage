"""Two versions of the invoice-to-PO matching agent.

These are deterministic stand-ins for the agent, so the demo runs offline in
seconds. Both return the same JSON-like record an LLM agent would be forced to
return with a schema: the chosen PO, a score, the runner-up, and evidence.
The triage and testing code does not care how the match was made.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import lru_cache

from .data import PO, Invoice


@dataclass
class Match:
    inv_id: str
    po_id: str | None
    score: float
    runner_up: str | None
    runner_up_score: float
    evidence: dict = field(default_factory=dict)


@lru_cache(maxsize=None)
def _sim(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


_SUFFIX = re.compile(r"\b(pvt|private|limited|ltd|llp|co)\b|&|\.", re.I)


@lru_cache(maxsize=None)
def norm_vendor(name: str) -> str:
    return re.sub(r"\s+", " ", _SUFFIX.sub(" ", name.lower())).strip()


@lru_cache(maxsize=None)
def vendor_score(invoice_name: str, po_vendor: str) -> float:
    a, b = norm_vendor(invoice_name), norm_vendor(po_vendor)
    if a == b:
        return 1.0
    aw, bw = a.split(), b.split()
    # "Acme Pac" style abbreviation: first word equal, second a prefix.
    if len(aw) >= 2 and len(bw) >= 2 and aw[0] == bw[0] and bw[1].startswith(aw[1][:3]):
        return 0.95
    return _sim(a, b)


def ref_distance_one(ref: str, po_id: str) -> bool:
    """True when ref is po_id with one wrong digit or two swapped digits."""
    if len(ref) != len(po_id) or ref == po_id:
        return False
    diff = [i for i, (x, y) in enumerate(zip(ref, po_id)) if x != y]
    if len(diff) == 1:
        return True
    if len(diff) == 2 and diff[1] == diff[0] + 1:
        i, j = diff
        return ref[i] == po_id[j] and ref[j] == po_id[i]
    return False


# ---------------------------------------------------------------- version 1

def match_v1(invoices: list[Invoice], pos: list[PO]) -> list[Match]:
    """Today's agent: exact PO number if present, else vendor + amount + date."""
    by_id = {p.po_id: p for p in pos}
    out = []
    for inv in invoices:
        if inv.po_ref and inv.po_ref in by_id:
            out.append(Match(inv.inv_id, inv.po_ref, 1.0, None, 0.0, {"rule": "exact_ref"}))
            continue
        scored = []
        for p in pos:
            amount_fit = max(0.0, 1 - abs(inv.amount - p.amount) / max(p.amount, 1) * 5)
            date_fit = 1.0 if p.po_date <= inv.inv_date else 0.0
            s = 0.5 * _sim(inv.vendor_text.lower(), p.vendor.lower()) + 0.4 * amount_fit + 0.1 * date_fit
            scored.append((s, p.po_id))
        scored.sort(reverse=True)
        (s1, best), (s2, second) = scored[0], scored[1]
        out.append(Match(inv.inv_id, best, round(s1, 4), second, round(s2, 4), {"rule": "scored"}))
    return out


# ---------------------------------------------------------------- version 2

def _score_v2(inv: Invoice, p: PO) -> float:
    v = vendor_score(inv.vendor_text, p.vendor)
    item = 1.0 if inv.item == p.item else 0.0
    unit = inv.amount / max(inv.qty, 1)
    price_fit = max(0.0, 1 - abs(unit - p.unit_price) / p.unit_price * 20)
    qty_fit = 1.0 if inv.qty <= p.qty else 0.0
    gap = (inv.inv_date - p.po_date).days
    date_fit = 1.0 if 0 <= gap <= 28 else (0.3 if 0 <= gap <= 45 else 0.0)
    ref_fit = 1.0 if inv.po_ref and ref_distance_one(inv.po_ref, p.po_id) else 0.0
    return 0.30 * v + 0.15 * item + 0.20 * price_fit + 0.05 * qty_fit + 0.20 * date_fit + 0.10 * ref_fit


def match_v2(invoices: list[Invoice], pos: list[PO]) -> list[Match]:
    """Next version: normalised vendors, near-miss PO numbers, unit price for
    partial shipments, a date window for monthly repeat orders, and each PO
    used at most once per day (confident matches claim their PO first)."""
    by_id = {p.po_id: p for p in pos}
    ranked: dict[str, list[tuple[float, str]]] = {}
    for inv in invoices:
        if inv.po_ref and inv.po_ref in by_id and vendor_score(inv.vendor_text, by_id[inv.po_ref].vendor) > 0.8:
            ranked[inv.inv_id] = [(2.0, inv.po_ref)]
            continue
        scores = sorted(((_score_v2(inv, p), p.po_id) for p in pos), reverse=True)
        ranked[inv.inv_id] = scores[:5]

    order = sorted(invoices, key=lambda i: -(ranked[i.inv_id][0][0] - (ranked[i.inv_id][1][0] if len(ranked[i.inv_id]) > 1 else 0)))
    used: set[str] = set()
    result: dict[str, Match] = {}
    for inv in order:
        options = [(s, pid) for s, pid in ranked[inv.inv_id] if pid not in used] or ranked[inv.inv_id]
        s1, best = options[0]
        s2, second = options[1] if len(options) > 1 else (0.0, None)
        used.add(best)
        result[inv.inv_id] = Match(inv.inv_id, best, round(min(s1, 1.0), 4), second, round(s2, 4),
                                   {"rule": "exact_ref" if s1 == 2.0 else "scored"})
    return [result[i.inv_id] for i in invoices]


MATCHERS = {"v1": match_v1, "v2": match_v2}
