# Project decisions

Status: **provisional**, pending review by @shrutipanicker2810. Each decision is easy to reverse.

## 1. Research question
**Decision:** Does retrieving similar historical cases help investigators reconstruct and decide
laundering schemes faster and more accurately than investigating each alert alone?
**Why:** Detection models, explanation checks and LLM investigation agents on IBM HI-Small already
exist in prior work. In our search we found no work on historical case retrieval or on measuring
investigators with versus without a copilot.

## 2. Point-in-time rule
**Decision:** New features and rules use only transactions at least one minute earlier than the time
they are computed for (timestamps have one-minute resolution).
**Why:** Same-minute data can leak the conversion-then-payment pattern.
**Current state:** rules R1-R4 follow this. Exception: `is_conversion_leg` and
`has_conversion_leg` (from silver) pair transactions within the same minute; report results with
and without them.

## 3. Where labels and ground truth live
**Decision:** A separate `aml_eval` schema will hold read-only copies of the labels and the
laundering-attempt membership, built from `aml_silver`. Only evaluation notebooks will read
`aml_eval`; silver notebooks stay unchanged.
**Why:** One clear rule ("only evaluation reads `aml_eval`") makes label leakage hard by accident,
without changing existing code. Reversible by dropping the schema.
**Current state:** built by `05_evaluation/00_build_eval_tables`: `transaction_labels`,
`account_day_labels`, `attempts` and `attempt_membership`.
**Amendment (model training):** training notebooks read labels from `aml_eval` for the training split only,
since supervised models need them. Validation labels are used only for early stopping, threshold choice and
scoring; test labels are used once, for the final comparison.

## 4. Prediction unit
**Decision:** Detectors raise account-day alerts with evidence transaction IDs (`aml_ml.alerts`).
Evaluation will score both account-days and transactions (via the evidence).
**Why:** Investigations start from accounts; IBM labels transactions; this supports both.
**Positive account-day:** the account sent or received at least one laundering transaction that
calendar day.
**Split of a day-level result:** an alert or account-day label is raised at the end of its day, so
it takes the split of that moment (`aml.splits.day_split_col`): train up to Sep 5, validation Sep 6-7,
test from Sep 8. Otherwise alerts for Sep 8 would count as validation while using test-period data.
**Warm-up:** rule evaluation starts after the warm-up days, so all rules are scored on the same days.

## 5. Conventions
**Pending:** ownership as proposed in the decisions document; notebook format (`.py` vs `.ipynb`).

## Known label properties
- Labels are per transaction; account-level positives need a stated rule.
- Same-minute conversion self-transfers that are part of laundering are labelled 0 (silver EDA finding).
- The patterns file covers 62.0% of laundering transactions (silver pattern linking).
- After `SPLIT.main_period_end`, normal activity stops and remaining rows are mostly laundering;
  report results with and without the tail.
- Synthetic labels are cleaner than real ones; results are an upper bound.

## Data findings that affect detection
- "New counterparty" logic needs a 3-day warm-up: new-receiver counts were extreme on Sep 2
  (up to 3,318 for one account) and stable from Sep 4 onward.
- At the same percentile (99.9th, training days Sep 4-5), fan-in thresholds are much higher than
  fan-out: 57 new senders vs 2 new receivers per day.
- R4 funnel alerts cluster on Fridays (24 on Sep 2, 19 on Sep 9; none on Sep 3-4). One large
  account's daily receivers also peaked on both Fridays. Whether this is a wider weekly pattern
  has not been measured yet.
- R3 and R4 limits were chosen from the behaviour distribution and are fixed; they are not re-tuned
  on validation or test.
- R4 evidence is every transaction the account made that day, so its transaction-level precision is
  low by design.
- R3's pass-through share can exceed 1 near midnight (pass-throughs counted on the onward payment's
  day, incoming payments on their own day).

  ## 6. Historical case archive

**Decision:** `aml_ml.case_archive` holds one closed case per laundering attempt (pattern type, shape statistics,
end time, evidence IDs and an embedded shape description), playing the role of a bank's database of past
confirmed cases. It is derived from labels, so it is an exception to decision 3, under two rules:
- the embedded description excludes the pattern type, so retrieval matches on shape, not on labels;
- retrieval returns only cases that ended before the case being investigated, and in evaluation only training-period cases.