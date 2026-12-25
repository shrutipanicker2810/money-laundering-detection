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

## Decision 7: final test evaluation protocol (frozen 2026-12-14, before any test result was computed)

Everything below was fixed on validation and is not changed after seeing test results.

- Test period: account-days from 2022-09-08 (day-level split); transactions after 2022-09-08 16:12. Results are
  reported for the main test period (to 2022-09-10) and the tail (after 2022-09-10) separately.
- Detectors: rules R1-R4 with their training-period thresholds; LightGBM with graph features, trained on the training
  split only with the validation-chosen number of trees, alert threshold 0.5694. No retraining or re-tuning on
  validation or test data.
- Cases: alert days at most 1 day apart, per account. Scheme cases: "all links" rule (model score >= 0.3 plus case
  evidence). Urgency v1: equal-weight mean rank of account cases, money out, recent activity and model score.
- Capacity simulation: 20, 40 and 80 reviews per day; orders urgency v1, model score, first come, random.
- Measures: as on validation (account-day precision and recall, evidence precision, PR-AUC, investigations per scheme,
  money stopped as a share of the ceiling).
- Any result computed on test is reported, whether favorable or not.

## Decision 8: GNN detector evaluated on validation, not adopted

**Context.** The original plan compared three detectors: rules, LightGBM and a GNN. The GNN was descoped in favour of
the investigation layer, then revisited once that work was complete.

**What was done.** `07_models/03_gnn_feasibility`: a GraphSAGE-style edge classifier in plain PyTorch (accounts as
nodes, transactions as edges, messages from incoming and outgoing money), on the same rows and 31 features as
LightGBM (train from Sep 4, validation). Full-batch training on serverless CPU; class weighting (pos_weight 28.7,
the square root of the class ratio), Adam (learning rate 0.003), gradient clipping, seed 42. Rule set in advance:
the GNN is adopted only if it beats the same network without message passing on validation.

**Result.** With one round of message passing and dropout on the account representations, the GNN reached 0.610
validation PR-AUC when scored on the whole validation graph, which includes later transactions. Scored point-in-time
(each hour's transactions using only earlier transactions), it reached 0.556, below the same network without message
passing (0.569) and LightGBM (0.588).

**Decision.** The GNN is not adopted, and it is not scored on test. LightGBM with graph features remains the detector.

**Not tested.** Point-in-time training (the GNN was trained on the whole training graph and only scored
point-in-time); more than one seed; architectures adapted for AML from published work.

## Decision 9: point-in-time queue for the final test

**Context.** The retrospective scheme cases and review queue used hindsight: scheme cases contained account cases
that had not yet arrived, their scores and urgency signals covered those cases, and a review "stopped" schemes only
matched by later alerts. Model scores also saturate, so ordering by score alone was decided by IDs. On validation
(`05_evaluation/14_pit_queue_validation`), a point-in-time queue lowered the ceiling by 46% and consolidation from
-65% to -52%.

**Protocol, fixed before the test period is scored:**
- The queue is rebuilt every midnight. Known cases: account cases whose first alert day has ended. Known links:
  transactions scored >= 0.3 (run 1a11770e, which also holds the frozen model's test-period scores) and evidence
  transactions of known cases, from before midnight. Each connected group of known, unreviewed cases is one item;
  cases joining a group after its review form a new item.
- Orders: model score rounded to 2 decimals, then oldest first (the proposed order); first come; random (100 seeds).
  Urgency v1 is not evaluated.
- Capacity: 20, 40 and 80 reviews per day, spread evenly, for 7 days from each period's first decision day. Main
  period and tail are evaluated separately.
- Outcome: a review stops the money, moving after it, of schemes matched by evidence known that day. Ceiling: each
  scheme acted on when it first becomes visible.
- Measures: share of the ceiling stopped, USD stopped and schemes with money stopped; consolidation (investigations of
  the schemes reached when every item is reviewed the day it appears) and mixing; 95% intervals from 1,000 resamples
  of schemes, and paired differences between orders.
- Primary comparison: rounded model score minus first come, at 20 reviews per day, main period.
- Run once; results are reported as they come. The retrospective test results stay recorded as an upper bound.

**Note.** The frozen model's alerts run is 46265309; its transaction scores are stored under run 1a11770e.

## Decision 10: detector v1 adopted (2026-12-25)

**Decision.** LightGBM v1 replaces v0 as the detector to build on: stronger regularisation (`reg_lambda=10` and related
settings, 500 fixed trees), the three pattern features, and ten payment-habit features.

**Why.** On validation, PR-AUC rose from 0.592 to 0.665 and account-day precision / recall from 83.6% / 51.6% to 95.2% / 53.7%.
The gain repeated on a second period inside the train split (0.555 to 0.632). Other model types did not beat LightGBM.

**What stays the same.**
- v0 remains the frozen model of decisions 7 and 9, and all recorded test results are v0's.
- v1 is scored on test only once, under decision 11.
- v1 scores go to their own table, `aml_ml.transaction_scores_v1`. Cases, scheme cases, the queue and the copilot stay on v0
  until the steps in `docs/detector_v1.md` are done, including choosing the 0.3 link threshold again.

**Reversible** by not publishing v1 alerts; no existing table or notebook was changed.

## Decision 11: final test protocol for detector v1 (written 2026-12-25, before any v1 test result)

Everything below is fixed before v1 is scored on the test period and is not changed afterwards.

- **Model.** v1 exactly as in `07_models/05_lgbm_v1`: 44 features, fixed settings, 500 trees, seed 42, trained on the train split
  from Sep 4 only. Alert threshold 0.3618, from the Databricks validation run of 2026-12-25. No retraining or re-tuning
  on validation or test data.
- **Comparison.** v0 rebuilt in the same notebook with the `01_lgbm` settings (early stopping and best-F1 threshold on validation),
  so both models score the same rows. It is not the frozen v0 run, whose recorded test results (decision 7) are shown as a reference.
- **Periods.** As in decision 7. Transactions: after 2022-09-08 16:12. Account-days: from Sep 8. Main period (to Sep 10) and tail
  (from Sep 11) are reported separately, and Sep 9-10 alone, which shares no day with validation.
- **Primary comparison.** Transaction PR-AUC, v1 minus rebuilt v0, main period, with a 95% interval from 500 resamples of sender
  accounts. v1 counts as better on test only if the whole interval is above zero.
- **Also reported.** Account-day precision and recall with paired 95% intervals from 1,000 resamples of accounts; transaction
  precision and recall; recall by laundering pattern.
- **Run once** (`07_models/06_score_test_v1`). The result is recorded whether it is favourable or not.
- **If v1 is not better,** its adoption (decision 10) is reconsidered. v1 is not adjusted and scored on test again.

**Outcome (added after the run, 2026-12-25).** PR-AUC +0.101 [0.081, 0.127] on the main period, so v1 is better on test and its adoption
stands. A first attempt failed on the save step before any score was saved or label read; only that line was changed.

**Known limitation.** v0's test results were known when v1 was built. v1 was chosen on validation only, and its experiments
never loaded the test period, but the test period is not completely unseen by the project.
