"""Find the likely wrong matches without reviewing every invoice.

Each check compares the invoice with the PO the agent picked, using facts the
agent's choice must agree with. No check needs the right answer. Checks add
up to a risk score; only invoices above a threshold go to a human.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from .data import PO, Invoice
from .matchers import Match, ref_distance_one, vendor_score

# Weight of each check in the risk score. Chosen on tuning days only.
WEIGHTS = {
    "vendor_mismatch": 3.0,   # PO is from a different supplier than the invoice
    "item_mismatch": 2.0,     # invoice is for a different item
    "unit_price_off": 2.0,    # amount / qty differs from the PO unit price by >1%
    "qty_over_po": 2.0,       # billed more units than were ordered
    "date_out_of_window": 1.5,# invoice not 0-28 days after the PO
    "ref_conflict": 2.0,      # invoice names a different PO than the one chosen
    "duplicate_po": 1.5,      # two invoices matched to one PO today
    "close_runner_up": 1.0,   # second-best PO scored almost the same
    "second_opinion": 1.5,    # an independent simple matcher disagrees
}
THRESHOLD = 3.0   # picked on tuning days: catches every error there, with one step of safety margin (4 also did, 5 missed some)


@dataclass
class Flag:
    inv_id: str
    risk: float
    reasons: list[str]


def second_opinion(inv: Invoice, pos: list[PO]) -> str | None:
    """A deliberately different, simple matcher: same supplier, same item,
    same unit price, PO dated 0-28 days before the invoice. If it finds
    exactly one PO, return it; else stay silent."""
    hits = [p for p in pos
            if vendor_score(inv.vendor_text, p.vendor) > 0.8 and p.item == inv.item
            and abs(inv.amount / max(inv.qty, 1) - p.unit_price) <= p.unit_price * 0.01
            and 0 <= (inv.inv_date - p.po_date).days <= 28 and inv.qty <= p.qty]
    if len(hits) > 1 and inv.po_ref:
        near = [p for p in hits if p.po_id == inv.po_ref or ref_distance_one(inv.po_ref, p.po_id)]
        hits = near or hits
    return hits[0].po_id if len(hits) == 1 else None


def flag_matches(invoices: list[Invoice], pos: list[PO], matches: list[Match]) -> list[Flag]:
    by_id = {p.po_id: p for p in pos}
    po_count = Counter(m.po_id for m in matches)
    flags = []
    for inv, m in zip(invoices, matches):
        p = by_id.get(m.po_id)
        reasons: list[str] = []
        if p is None:
            flags.append(Flag(inv.inv_id, 99.0, ["no_po"]))
            continue
        if vendor_score(inv.vendor_text, p.vendor) < 0.8:
            reasons.append("vendor_mismatch")
        if inv.item != p.item:
            reasons.append("item_mismatch")
        if abs(inv.amount / max(inv.qty, 1) - p.unit_price) > p.unit_price * 0.01:
            reasons.append("unit_price_off")
        if inv.qty > p.qty:
            reasons.append("qty_over_po")
        if not 0 <= (inv.inv_date - p.po_date).days <= 28:
            reasons.append("date_out_of_window")
        if inv.po_ref and inv.po_ref != p.po_id and not ref_distance_one(inv.po_ref, p.po_id):
            reasons.append("ref_conflict")
        if po_count[m.po_id] > 1:
            reasons.append("duplicate_po")
        if m.runner_up and m.score - m.runner_up_score < 0.03:
            reasons.append("close_runner_up")
        other = second_opinion(inv, pos)
        if other and other != m.po_id:
            reasons.append("second_opinion")
        risk = sum(WEIGHTS[r] for r in reasons)
        flags.append(Flag(inv.inv_id, risk, reasons))
    return flags


def triage_summary(invoices: list[Invoice], matches: list[Match], flags: list[Flag],
                   threshold: float = THRESHOLD) -> dict:
    wrong = {i.inv_id for i, m in zip(invoices, matches) if m.po_id != i.true_po}
    flagged = {f.inv_id for f in flags if f.risk >= threshold}
    caught = wrong & flagged
    return {
        "invoices": len(invoices),
        "wrong": len(wrong),
        "flagged": len(flagged),
        "caught": len(caught),
        "missed": len(wrong - flagged),
        "false_alarms": len(flagged - wrong),
        "recall": len(caught) / len(wrong) if wrong else 1.0,
        "precision": len(caught) / len(flagged) if flagged else 1.0,
    }
