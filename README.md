# invoice-triage

A small test bench for one question: an agent matches 300 invoices a day to purchase orders at about 94% accuracy.
How do you find the ~18 likely errors without checking all 300, and how do you test whether the next version reaches 99%?

All data is synthetic (made up). Since the generator creates each invoice from a PO, I know which PO each invoice
really belongs to, so every match can be checked and the numbers below are measured, not guessed.

## What's in it

- `triage/data.py`: makes "days" of 300 invoices and ~420 open POs, with messy cases: vendor name variants,
  missing or mistyped PO numbers, partial shipments, rounding, price rises, late invoices, monthly repeat orders.
- `triage/matchers.py`: v1 (the "94%" agent) and v2 (the next version). Both are rule-based stand-ins for an
  agent, not an LLM. Each match returns its evidence: chosen PO, score, runner-up.
- `triage/flagger.py`: cheap checks that compare the chosen PO with the invoice (vendor, item, unit price,
  quantity, date window, PO number, duplicates, close runner-up, a second simple matcher). They add up to a risk
  score; risk ≥ 3 goes to a person.
- `triage/evaluate.py`: runs both versions on 10 held-out days (3,000 invoices), reports accuracy with a 95%
  interval, triage recall, a random audit of unflagged invoices, a threshold sweep, and the 99% release gate.
  Exits with code 1 if the gate fails, so it can run in CI.
- `triage/report.py`: turns the results into `report.html`.
- `record-video.mjs`: records `report.html` as a short walkthrough video with Playwright (borrows Playwright from my pinwall repo next to this one; the video itself isn't committed).

## Run it

Python 3.10+ only, no packages needed.

```
python -m triage.evaluate > run-output.txt
python -m triage.report
```

## Results (held-out days)

- v1: 92.6% correct, ~22 wrong a day. The checks flag ~26 invoices a day and those include 219 of the 222 wrong matches.
- v2: 99.73% correct (95% interval 99.47–99.86%). Passes the gate: lower bound ≥ 99%, no slice worse than v1,
  and the gain isn't luck (fixed 217, broke 3).

## Limits

- Synthetic data, and the same person wrote the data and the checks, so the checks look better than they would on
  real invoices. The random audit of unflagged invoices is there to measure that on real data.
- Not production code and no real users. It's a demo for a job application exercise.
