"""Synthetic invoices and purchase orders (POs) with known right answers.

Everything here is made up, so the demo uses no real company data.
Each invoice comes from one true PO. Noise makes matching hard the way
real invoices are: vendor name variants, missing or mistyped PO numbers,
partial shipments, rounding, price rises, late invoices, and suppliers that send the same order every
month for the same amount.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, timedelta

SUPPLIER_BASES = [
    "Acme Packaging", "Blue River Foods", "Northwind Textiles", "Sunrise Plastics",
    "Kestrel Logistics", "Orchid Cosmetics", "Granite Hardware", "Lotus Paper Mills",
    "Peak Beverages", "Silverline Electricals", "Monsoon Spices", "Harbor Glassware",
    "Cedar Furniture", "Falcon Labels", "Indigo Dyes", "Maple Snacks",
    "Coral Home Care", "Summit Tools", "Willow Organics", "Zenith Batteries",
]
SUFFIXES = ["Pvt Ltd", "Private Limited", "LLP", "& Co", ""]
ITEMS = ["cartons", "labels", "bottles", "pouches", "caps", "trays", "rolls", "jars"]


@dataclass(frozen=True)
class PO:
    po_id: str
    vendor: str
    item: str
    qty: int
    unit_price: float
    po_date: date

    @property
    def amount(self) -> float:
        return round(self.qty * self.unit_price, 2)


@dataclass(frozen=True)
class Invoice:
    inv_id: str
    vendor_text: str      # how the vendor wrote its own name
    po_ref: str | None    # PO number on the invoice; may be missing or mistyped
    item: str
    qty: int
    amount: float
    inv_date: date
    true_po: str          # right answer, used only for scoring
    tags: tuple[str, ...] # what noise was applied (for slice reports)


def _vendor_variant(rng: random.Random, base: str) -> str:
    choice = rng.random()
    if choice < 0.35:
        return base.upper()
    if choice < 0.55:
        words = base.split()
        return words[0] + " " + words[1][:3] + "."
    if choice < 0.75:
        return f"{base} {rng.choice(SUFFIXES)}".strip()
    return base


def _typo(rng: random.Random, ref: str) -> str:
    digits = list(ref[3:])
    i = rng.randrange(len(digits) - 1)
    if rng.random() < 0.5:
        digits[i], digits[i + 1] = digits[i + 1], digits[i]   # swapped digits
    else:
        digits[i] = str((int(digits[i]) + 1) % 10)             # one wrong digit
    out = "PO-" + "".join(digits)
    return out if out != ref else "PO-" + "".join(reversed(digits))


def make_day(seed: int, n_invoices: int = 300) -> tuple[list[PO], list[Invoice]]:
    """One working day: the open POs and the invoices that arrive."""
    rng = random.Random(seed)
    start = date(2026, 11, 1) + timedelta(days=seed % 28)
    suppliers = rng.sample(SUPPLIER_BASES, 14)
    pos: list[PO] = []
    serial = 10000 + seed * 1000

    def new_po(vendor: str, item: str, qty: int, price: float, d: date) -> PO:
        nonlocal serial
        serial += rng.randint(1, 3)
        po = PO(f"PO-{serial}", vendor, item, qty, price, d)
        pos.append(po)
        return po

    # Recurring orders: same vendor, item, qty and price, one PO per month.
    for vendor in suppliers[:6]:
        item = rng.choice(ITEMS)
        qty, price = rng.choice([100, 200, 250, 500]), rng.choice([12.5, 18.0, 22.4, 40.0])
        for k in range(3):
            new_po(vendor, item, qty, price, start - timedelta(days=30 * (2 - k) + rng.randint(0, 3)))
    # One-off orders.
    while len(pos) < int(n_invoices * 1.4):
        vendor = rng.choice(suppliers)
        new_po(vendor, rng.choice(ITEMS), rng.randint(20, 900),
               round(rng.uniform(4, 120), 2), start - timedelta(days=rng.randint(0, 60)))

    invoices: list[Invoice] = []
    billable = rng.sample(pos, n_invoices)
    for idx, po in enumerate(billable):
        tags: list[str] = []
        if po.vendor in suppliers[:6] and sum(p.vendor == po.vendor and p.item == po.item for p in pos) > 1:
            tags.append("recurring")
        r = rng.random()
        if r < 0.55:
            ref = po.po_id
        elif r < 0.665:
            ref, _ = _typo(rng, po.po_id), tags.append("ref_typo")
        else:
            ref, _ = None, tags.append("ref_missing")
        qty = po.qty
        if rng.random() < 0.10:
            qty = max(1, int(po.qty * rng.choice([0.5, 0.6, 0.75])))
            tags.append("partial")
        amount = round(qty * po.unit_price, 2)
        if rng.random() < 0.20:
            amount = round(amount * (1 + rng.uniform(-0.004, 0.004)), 2)
            tags.append("rounding")
        if rng.random() < 0.05:   # supplier raised its price after the PO (legitimate)
            amount = round(amount * rng.uniform(1.02, 1.06), 2)
            tags.append("price_change")
        days_after = rng.randint(2, 25)
        if rng.random() < 0.05:   # invoice arrives late
            days_after = rng.randint(30, 50)
            tags.append("late")
        invoices.append(Invoice(
            inv_id=f"INV-{seed:03d}-{idx:03d}",
            vendor_text=_vendor_variant(rng, po.vendor),
            po_ref=ref, item=po.item, qty=qty, amount=amount,
            inv_date=po.po_date + timedelta(days=days_after),
            true_po=po.po_id, tags=tuple(tags),
        ))
    return pos, invoices
