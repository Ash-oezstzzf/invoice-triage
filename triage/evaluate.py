"""Evaluate both matcher versions and the triage step.

Tuning days (1-7) were used to pick weights and the threshold.
Held-out days (101-110) were never looked at while tuning: all reported
numbers come from them.

Run:  python -m triage.evaluate
Exit code 1 if the new version fails the release gate (for CI).
"""
from __future__ import annotations

import json
import math
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

from .data import make_day
from .flagger import THRESHOLD, flag_matches, triage_summary
from .matchers import MATCHERS

TUNE_DAYS = list(range(1, 8))
HOLDOUT_DAYS = list(range(101, 111))   # 10 days x 300 = 3,000 invoices
TARGET = 0.99
AUDIT_PER_DAY = 20                     # random unflagged invoices a human spot-checks


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for a proportion (Wilson score)."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value: is the change in errors real or luck?"""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def run_version(name: str, days: list[int]) -> dict:
    match = MATCHERS[name]
    rows, t_total = [], 0.0
    triage = defaultdict(int)
    audit_errors = audit_n = 0
    for d in days:
        pos, invs = make_day(d)
        t0 = time.perf_counter()
        ms = match(invs, pos)
        t_total += time.perf_counter() - t0
        flags = flag_matches(invs, pos, ms)
        s = triage_summary(invs, ms, flags)
        for k in ("invoices", "wrong", "flagged", "caught", "missed", "false_alarms"):
            triage[k] += s[k]
        unflagged = [(i, m) for i, m, f in zip(invs, ms, flags) if f.risk < THRESHOLD]
        sample = random.Random(d).sample(unflagged, min(AUDIT_PER_DAY, len(unflagged)))
        audit_n += len(sample)
        audit_errors += sum(m.po_id != i.true_po for i, m in sample)
        for i, m, f in zip(invs, ms, flags):
            rows.append({"inv": i.inv_id, "ok": m.po_id == i.true_po, "tags": i.tags,
                         "risk": f.risk, "reasons": f.reasons})
    n = len(rows)
    k = sum(r["ok"] for r in rows)
    lo, hi = wilson(k, n)
    slices = defaultdict(lambda: [0, 0])
    for r in rows:
        for t in r["tags"] or ("clean",):
            slices[t][0] += r["ok"]
            slices[t][1] += 1
    return {
        "version": name, "n": n, "correct": k, "accuracy": k / n, "ci95": [lo, hi],
        "ms_per_invoice": 1000 * t_total / n,
        "slices": {t: {"correct": a, "n": b, "accuracy": a / b} for t, (a, b) in sorted(slices.items())},
        "triage": dict(triage, recall=triage["caught"] / max(triage["wrong"], 1),
                       flagged_per_day=triage["flagged"] / len(days),
                       wrong_per_day=triage["wrong"] / len(days)),
        "audit": {"checked": audit_n, "errors_found": audit_errors},
        "rows": rows,
    }


def threshold_sweep(rows: list[dict], days: int) -> list[dict]:
    out = []
    wrong = sum(not r["ok"] for r in rows)
    for t in (1.0, 1.5, 2.0, 3.0, 4.0, 5.0):
        flagged = [r for r in rows if r["risk"] >= t]
        caught = sum(not r["ok"] for r in flagged)
        out.append({"threshold": t, "flagged_per_day": len(flagged) / days,
                    "recall": caught / max(wrong, 1)})
    return out


def main() -> int:
    res = {v: run_version(v, HOLDOUT_DAYS) for v in MATCHERS}
    old, new = res["v1"], res["v2"]
    b = sum(o["ok"] and not w["ok"] for o, w in zip(old["rows"], new["rows"]))   # v2 broke
    c = sum(not o["ok"] and w["ok"] for o, w in zip(old["rows"], new["rows"]))   # v2 fixed
    worse_slices = [t for t, s in new["slices"].items()
                    if t in old["slices"] and s["accuracy"] < old["slices"][t]["accuracy"] - 0.01]
    gate = {
        "target": TARGET,
        "lower_bound": new["ci95"][0],
        "meets_target": new["ci95"][0] >= TARGET,
        "no_slice_regression": not worse_slices,
        "worse_slices": worse_slices,
        "mcnemar": {"v2_broke": b, "v2_fixed": c, "p_value": mcnemar_exact(b, c)},
        # Rule of three: with zero errors in n invoices, the 95% upper bound
        # on the error rate is about 3/n, so n >= 300 is needed just to show 99%.
        "min_n_zero_errors": 300,
    }
    gate["pass"] = gate["meets_target"] and gate["no_slice_regression"] and gate["mcnemar"]["p_value"] < 0.05
    sweep = threshold_sweep(old["rows"], len(HOLDOUT_DAYS))

    print(f"Held-out set: {len(HOLDOUT_DAYS)} days x 300 = {old['n']} labelled invoices (synthetic)\n")
    for r in (old, new):
        t = r["triage"]
        print(f"{r['version']}: accuracy {r['accuracy']:.2%}  95% CI {r['ci95'][0]:.2%}-{r['ci95'][1]:.2%}  "
              f"({r['ms_per_invoice']:.2f} ms/invoice)")
        print(f"    wrong/day {t['wrong_per_day']:.1f}  flagged/day {t['flagged_per_day']:.1f}  "
              f"caught {t['caught']}/{t['wrong']} ({t['recall']:.0%})  "
              f"audit of unflagged: {r['audit']['errors_found']} errors in {r['audit']['checked']}")
    print("\nThreshold sweep (v1): flags per day vs share of errors caught")
    for s in sweep:
        print(f"    risk >= {s['threshold']:<4} -> {s['flagged_per_day']:5.1f} flagged/day, recall {s['recall']:.0%}")
    print("\nRelease gate for v2:")
    print(f"    95% lower bound {gate['lower_bound']:.2%} >= {TARGET:.0%}: {gate['meets_target']}")
    print(f"    no slice worse than v1: {gate['no_slice_regression']} {worse_slices or ''}")
    m = gate["mcnemar"]
    print(f"    McNemar: v2 fixed {m['v2_fixed']}, broke {m['v2_broke']}, p = {m['p_value']:.2g}")
    print(f"    RESULT: {'PASS' if gate['pass'] else 'FAIL'}")

    out = Path(__file__).resolve().parent.parent / "results.json"
    slim = {v: {k: x for k, x in r.items() if k != "rows"} for v, r in res.items()}
    out.write_text(json.dumps({"versions": slim, "gate": gate, "sweep": sweep,
                               "holdout_days": len(HOLDOUT_DAYS), "threshold": THRESHOLD}, indent=2))
    return 0 if gate["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
