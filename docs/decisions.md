# Project decisions

Status: **provisional**, pending review by @shrutipanicker2810. Each decision is easy to reverse.

## 1. Research question
**Decision:** Does retrieving similar historical cases help investigators reconstruct and decide
laundering schemes faster and more accurately than investigating each alert alone?
**Why:** Detection models, explanation checks and LLM investigation agents on IBM HI-Small already
exist in prior work; historical case retrieval and a human-in-the-loop evaluation do not appear to.

## 2. Point-in-time rule
**Decision:** Features and rules use only transactions strictly earlier than the time they are
computed for (at least one minute earlier; timestamps have one-minute resolution).
**Why:** Same-minute data can leak the conversion-then-payment pattern. All rules (R1-R4) follow it.

## 3. Where labels and ground truth live
**Decision:** A separate `aml_eval` schema holds read-only copies of the labels and the
laundering-attempt membership, built from `aml_silver`. Only evaluation notebooks read `aml_eval`;
silver notebooks are unchanged.
**Why:** One clear rule ("only evaluation reads `aml_eval`") makes label leakage hard by accident,
without changing existing code. Reversible by dropping the schema.

## 4. Prediction unit
**Decision:** Detectors raise account-day alerts with evidence transaction IDs (`aml_ml.alerts`).
Evaluation scores both account-days and transactions (via the evidence).
**Why:** Investigations start from accounts; IBM labels transactions; this supports both.

## 5. Conventions
**Decision (pending):** ownership as proposed in the decisions document; notebook format (`.py` vs
`.ipynb`) to be agreed.

## Known label properties
- Labels are per transaction; account-level positives need a stated rule.
- Some scheme steps are labelled 0 (same-minute conversion self-transfers).
- The patterns file covers about 62% of laundering transactions.
- After `SPLIT.main_period_end`, normal activity stops; report results with and without the tail.
- Synthetic labels are cleaner than real ones; results are an upper bound.

## Data findings that affect detection
- Rules need a 3-day warm-up for "new counterparty" logic (R1, R2).
- Fan-in is naturally much broader than fan-out (99.9th percentile 57 vs 2 per day).
- Activity is strongly weekly: Fridays carry much more volume; weekends very little.