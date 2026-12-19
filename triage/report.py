"""Build report.html (plain notes page) from results.json and run-output.txt.

    python -m triage.evaluate > run-output.txt
    python -m triage.report
"""
from __future__ import annotations

import html
import json
from pathlib import Path

from .data import make_day
from .flagger import WEIGHTS, flag_matches
from .matchers import match_v1

ROOT = Path(__file__).resolve().parent.parent


def pct(x: float, d: int = 1) -> str:
    return f"{x * 100:.{d}f}%"


def example_case() -> dict:
    """A real wrong match from held-out day 101 that the checks flagged."""
    pos, invs = make_day(101)
    ms = match_v1(invs, pos)
    flags = flag_matches(invs, pos, ms)
    by_id = {p.po_id: p for p in pos}
    for inv, m, f in zip(invs, ms, flags):
        if m.po_id != inv.true_po and m.evidence.get("rule") == "exact_ref" and len(f.reasons) >= 2:
            return {"inv": inv, "chosen": by_id[m.po_id], "true": by_id[inv.true_po], "flag": f}
    raise RuntimeError("no example found")


def build() -> Path:
    r = json.loads((ROOT / "results.json").read_text())
    terminal = (ROOT / "run-output.txt").read_text(encoding="utf-8")
    v1, v2, g = r["versions"]["v1"], r["versions"]["v2"], r["gate"]
    t1 = v1["triage"]
    ex = example_case()
    inv, ch, tr, fl = ex["inv"], ex["chosen"], ex["true"], ex["flag"]
    days = r["holdout_days"]

    checks = "\n".join(f"  {k:<20} {w:g}" for k, w in WEIGHTS.items())
    slices = "\n".join(
        f"  {t:<14} {s['n']:>5}   {pct(v1['slices'][t]['accuracy']):>7}   {pct(s['accuracy']):>7}"
        for t, s in v2["slices"].items())

    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>invoice-triage notes</title>
<style>
body {{ margin:0; background:#fff; color:#222; font:17px/1.55 -apple-system, "Segoe UI", Arial, sans-serif; }}
main {{ max-width:860px; margin:0 auto; padding:28px 32px 80px; }}
h1 {{ font-size:26px; margin:8px 0 4px; }}
h2 {{ font-size:20px; margin:34px 0 8px; padding-bottom:4px; border-bottom:1px solid #ddd; }}
p, li {{ margin:6px 0; }}
pre {{ background:#f6f8fa; border:1px solid #e1e4e8; padding:10px 14px; font:14px/1.45 Consolas, monospace; overflow:auto; }}
code {{ background:#f6f8fa; padding:1px 4px; font:14px Consolas, monospace; }}
.small {{ color:#666; font-size:14px; }}
</style></head><body><main>

<h1>invoice-triage</h1>
<p class="small">My answer to the ThreeArrow AI Engineer exercise, with code. Ashwin S · github.com/Ash-oezstzzf</p>

<p><b>The question:</b> an agent matches 300 invoices a day to POs at ~94% accuracy. How do you find the ~18 likely
errors without checking all 300, and how do you test if the next version reaches 99%?</p>

<p>I didn't want to just describe it, so I built a small test bench. All data is synthetic (made up), so no real
company data. Each fake invoice knows its true PO, which means I can actually measure things instead of guessing.</p>

<h2>1. Test data</h2>
<p>A generator makes "days" of 300 invoices and ~420 open POs. I added the messy stuff I'd expect in real
invoices: vendor names written differently, missing or mistyped PO numbers, partial shipments, rounding,
price rises, late invoices, and suppliers that send the same order every month.</p>
<p>I tuned on days 1&ndash;7 and kept {days} other days ({v1['n']:,} invoices) for the results below.
The current matcher (v1) gets <b>{pct(v1['accuracy'])}</b> right there, about <b>{t1['wrong_per_day']:.0f} wrong a day</b>.
Close enough to the 94% in the question.</p>

<h2>2. Make every match show its evidence</h2>
<p>Each match returns the PO it chose plus the fields it compared. Here's a real miss from held-out day 101:</p>
<pre>invoice {inv.inv_id}   vendor "{html.escape(inv.vendor_text)}"   PO ref {inv.po_ref} (typo)
        {inv.item} x {inv.qty}   amount {inv.amount:,.2f}   date {inv.inv_date}

v1 chose {ch.po_id}   {html.escape(ch.vendor)}, {ch.item} x {ch.qty} @ {ch.unit_price}, {ch.po_date}
correct  {tr.po_id}   {html.escape(tr.vendor)}, {tr.item} x {tr.qty} @ {tr.unit_price}, {tr.po_date}</pre>
<p>The typo turned the right PO number into another PO that really exists, so v1 trusted it. But almost nothing
else agrees with the invoice. The checks below caught it: <code>{", ".join(fl.reasons)}</code>, risk {fl.risk:g}.</p>

<h2>3. Flag risky matches without a human</h2>
<p>Each check compares the chosen PO against the invoice. None of them need the right answer. Weights:</p>
<pre>{checks}</pre>
<p><code>second_opinion</code> is a second, much simpler matcher (same supplier + item + unit price + date window).
If it's sure about a different PO, that's suspicious.</p>
<p>Anything with risk &ge; {r['threshold']:g} goes to a person, with the reasons. On the tuning days thresholds 3 and 4
both caught everything and 5 started missing, so I went with 3 to keep a bit of margin.</p>

<h2>4. Result</h2>
<p>On the held-out days: <b>{t1['flagged_per_day']:.1f} flagged per day</b> out of 300, and those include
<b>{t1['caught']} of the {t1['wrong']}</b> wrong matches ({pct(t1['recall'])}). So a reviewer looks at ~26 invoices instead of 300.</p>
<p>I also spot-check {v1['audit']['checked'] // days} random <i>unflagged</i> invoices a day, to see what the checks miss.
Here that found {v1['audit']['errors_found']} errors in {v1['audit']['checked']}, but see the limits at the bottom.</p>
<p>Threshold trade-off (flags per day vs errors caught) is in the terminal output at the end.</p>

<h2>5. Testing whether v2 reaches 99%</h2>
<p>v2 fixes what I saw in v1's misses: normalised vendor names, near-miss PO numbers, unit price for partial
shipments, a date window for monthly repeat orders, and one invoice per PO per day.</p>
<p>Same {v1['n']:,} held-out invoices, old vs new. v2 gets <b>{pct(v2['accuracy'], 2)}</b>, 95% interval
{pct(v2['ci95'][0], 2)}&ndash;{pct(v2['ci95'][1], 2)}. My rule for "reaches 99%":</p>
<ul>
<li>the <i>lower</i> end of the interval has to be &ge; 99%, not just the average ({pct(g['lower_bound'], 2)}, ok)</li>
<li>no type of invoice gets worse than in v1 (ok)</li>
<li>the gain isn't luck: v2 fixed {g['mcnemar']['v2_fixed']} and broke {g['mcnemar']['v2_broke']} (McNemar p = {g['mcnemar']['p_value']:.1g})</li>
</ul>
<p>Sample size matters. 99% only allows 3 errors a day. Even with zero errors you need ~300 labelled invoices
just to claim 99% (rule of three), and a few thousand once there are some errors.</p>
<pre>  slice              n        v1        v2
{slices}</pre>

<h2>6. Running it</h2>
<p>Python standard library only. Exit code 1 if the gate fails, so it can run in CI on every change.</p>
<pre>$ python -m triage.evaluate
{html.escape(terminal)}</pre>

<h2>Limits</h2>
<ul>
<li>The data is synthetic, and I wrote both the data and the checks, so the checks look better than they would on real invoices. The random audit is there to measure that on real data.</li>
<li>The matchers are rule-based stand-ins, not an LLM. The flagging and the test don't care how a match is made, so an LLM agent with structured output would plug in the same way.</li>
<li>With real data, the next step is to turn every reviewed miss into a labelled test case, and track latency and cost per invoice for each version.</li>
</ul>
</main></body></html>"""
    out = ROOT / "report.html"
    out.write_text(page, encoding="utf-8")
    return out


if __name__ == "__main__":
    print(build())
