# Results

## Baseline v1: rules R1-R4

Run `c94c1920-7fd0-4c06-b2a1-a56b777af1df` (rules v1), scored with `05_evaluation/01_evaluate_rules`
after the day-level split fix (PR #13). Scored from 2022-09-04 (after the warm-up):
train = Sep 4-5, validation = Sep 6-7. Test is untouched.

### Account-days
Positive account-days: 1,364 (train), 1,602 (val).

| Rule | Alerted (train / val) | Precision (train / val) | Recall (train / val) |
| --- | --- | --- | --- |
| R1 fan-out | 24 / 26 | 100% / 100% | 1.76% / 1.62% |
| R2 fan-in | 24 / 38 | 4.2% / 5.3% | 0.07% / 0.12% |
| R3 pass-through | 9 / 14 | 0% / 7.1% | 0% / 0.06% |
| R4 funnel | 6 / 9 | 0% / 11.1% | 0% / 0.06% |
| All rules | 63 / 86 | 39.7% / 33.7% | 1.83% / 1.81% |

### Transactions in alert evidence
Laundering transactions: 1,176 (train), 1,082 (val).

| Rule | Evidence (train / val) | Laundering in evidence | Evidence precision | Share of laundering |
| --- | --- | --- | --- | --- |
| R1 | 123 / 86 | 122 / 85 | 99.2% / 98.8% | 10.4% / 7.9% |
| R2 | 2,246 / 1,959 | 2 / 1 | 0.09% / 0.05% | 0.17% / 0.09% |
| R3 | 46 / 25 | 0 / 1 | 0% / 4.0% | 0% / 0.09% |
| R4 | 161 / 82 | 5 / 3 | 3.1% / 3.7% | 0.43% / 0.28% |
| All rules | 2,573 / 2,151 | 126 / 89 | 4.9% / 4.1% | 10.7% / 8.2% |

### Laundering attempts with a transaction in alert evidence (train and val, 167 attempts)

| Pattern | Attempts | All rules (all via R1) |
| --- | --- | --- |
| Scatter-gather | 21 | 47.6% |
| Fan-out | 22 | 27.3% |
| Gather-scatter | 18 | 11.1% |
| Bipartite | 17 | 5.9% |
| Stack | 26 | 0% |
| Cycle | 25 | 0% |
| Random | 21 | 0% |
| Fan-in | 17 | 0% |

R2, R3 and R4 cover no attempts.

### Findings
- R1 is perfectly precise but catches under 2% of positive account-days.
- R2, R3 and R4 add 5 true positive account-days across 124 alerts.
- Cycle, stack, random and fan-in attempts are invisible to single-account rules.
- R1's precision is likely higher than on real data: normal accounts in the simulation rarely
  pay several new receivers in one day.

## Model v0: LightGBM

`07_models/01_lgbm`: the same LightGBM model trained on two feature sets, on the train split from Sep 4
(970,109 transactions, 1,176 laundering), with validation 1,015,602 transactions (1,082 laundering).

**Setup notes**
- A first run with `scale_pos_weight` of about 824 failed: training stopped after 2-5 trees and many validation
  scores were exactly 1.0, so rankings were tied. Class weighting was removed (PR-AUC only needs a ranking), with
  up to 3,000 trees, learning rate 0.03 and early stopping after 200 rounds on validation PR-AUC.

### Transaction-level results (validation)

| Model | Features | Best iteration | Train PR-AUC | Val PR-AUC | Val best F1 | Precision / recall at best F1 | Precision top 100 / top 500 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Transaction features | 13 | 125 | 0.3925 | 0.2869 | 0.3764 | 52.0% / 29.5% | 83% / 57.8% |
| Transaction + graph features | 31 | 200 | 0.8811 | 0.5876 | 0.6190 | 85.8% / 48.4% | 100% / 92.8% |

Best F1 uses a threshold chosen on validation, so it is slightly optimistic; PR-AUC and top-K precision do not
depend on a threshold. Not directly comparable with published results, which train from Sep 1 and report test scores.

**Top features of the graph model (share of gain):** `hour` 28.5%, `has_conversion_leg` 21.3%, `is_new_pair` 8.8%,
`amount_usd` 6.0%, `dst_secs_since_prev` 5.1%.

### Shortcut test (graph model, validation)

| Model | Features | Val PR-AUC | Share of full PR-AUC |
| --- | --- | --- | --- |
| Full | 31 | 0.5876 | 100% |
| Without `hour` | 30 | 0.5834 | 99.3% |
| Without conversion legs (`is_conversion_leg`, `has_conversion_leg`) | 29 | 0.4885 | 83.1% |
| Without `payment_format` | 30 | 0.5751 | 97.9% |
| Without all three | 27 | 0.4676 | 79.6% |

- `hour` has the largest gain share but removing it costs under 1%: other features carry the same information.
- Conversion-leg flags account for most of the loss (17%).
- Without all three, the graph model (0.468) still clearly beats the transaction-only model with all features (0.287).

### Account-day comparison with Baseline v1 (validation, Sep 6-7)

Model alerts: run `41f8a94b-8e18-4833-99e5-72c2b3a2234f` (detector `gbt`, rule `GBT_v0_graph`). Each transaction's
score is given to its sender and receiver; an account-day is alerted when its highest score is at least 0.5694
(the best-F1 threshold on validation). Scored with `05_evaluation/01_evaluate_rules` (`DETECTOR = "gbt"`).
Training-split alerts are in-sample and not compared.

Run `1a11770e-8aa8-44af-adc1-3fa66f7b4a37` retrained the same model and produced the same 1,922 alerts as `41f8a94b...`
(LightGBM with a fixed seed); its transaction scores are saved in `aml_ml.transaction_scores`.

| Validation | Rules R1-R4 | LightGBM + graph |
| --- | --- | --- |
| Account-day alerts | 86 | 908 |
| Account-day precision | 33.7% | 86.3% |
| Account-day recall | 1.8% | 48.9% |
| Evidence transactions | 2,151 | 419 |
| Evidence precision | 4.1% | 83.1% |
| Share of laundering transactions in evidence | 8.2% | 32.2% |

**Same workload:** the model's 86 highest-scoring validation account-days are all positive (100%), against
29 / 86 (33.7%) for the rules.

**Validation-only attempt coverage (76 attempts):** fan-out 76.9%, cycle 72.7%, bipartite 66.7%,
scatter-gather 55.6%, stack 46.7%, fan-in 42.9%, random 33.3%, gather-scatter 33.3%; 42 / 76 (55.3%) overall.
Rules R1-R4 cover 0% of cycle, stack, fan-in and random attempts. A coverage table mixing train and val
attempts was higher (e.g. stack 69%), because training attempts are in-sample.

**Out-of-sample check (Sep 7 only):** transactions split at Sep 6 13:36 but account-days by whole day, so
Sep 6 validation account-days include training-period transactions. Sep 7 has no overlap with training:
769 positive account-days; rules 50 alerts, 18 positive (36.0% precision, 2.3% recall); model 462 alerts,
394 positive (85.3% precision, 51.2% recall); the model's top 50 are all positive (100%). The full-validation
figures above are therefore not materially inflated. The threshold was chosen on validation; final test
scoring will use it fixed.

## Graph tool: find_cycles

`05_evaluation/02_evaluate_find_cycles`: for each of the 44 CYCLE attempts in train and val, start at the
sender of the attempt's first transaction, set as_of one minute after the attempt ends (max 12 hops), and check
whether a found cycle covers the attempt.

| Check | Recovered |
| --- | --- |
| Same accounts as the attempt | 37 / 44 (84%) |
| Exactly the attempt's transactions | 22 / 44 (50%) |

- 4 of the 7 misses have hops that are not strictly later than the previous hop, so they are excluded by
  the point-in-time rule.
- Exact paths are ambiguous when accounts trade back and forth: several sets of payments form the same loop.
- This measures reconstruction from a known starting account, not detection. Rules R1-R4 cover 0% of cycle attempts.

## Retrieval of similar past cases (ideal query)

`05_evaluation/03_evaluate_retrieval`: each of the 76 validation attempts queries the 199 training archive cases
that ended before it, using the attempt's own transactions (the scheme fully known). Does the retrieved case
share the attempt's pattern type?

| Method | Top 1 | Majority vote of top 5 | Pattern among top 5 |
| --- | --- | --- | --- |
| Text embedding of the shape description (`databricks-bge-large-en`) | 23.7% | 27.6% | 75.0% |
| Numeric shape statistics (standardized, Euclidean) | 82.9% | 78.9% | 96.1% |
| Chance | 12.4% (random) / 14.5% (always "CYCLE") | - | 48.1% (5 random) |

- Comparing shape statistics as numbers beats embedding them as text by a wide margin.
- IBM generates each pattern from a template, so shape statistics of the full scheme nearly identify the pattern.
  This is an upper bound: a real query comes from an alert's evidence, which is incomplete and noisy.

## Retrieval from a case's evidence (realistic query)

`05_evaluation/04_evaluate_case_retrieval`: 636 validation cases whose evidence overlaps a laundering attempt. Shape
statistics are computed from the case's evidence only (the same way as the archive, checked on 5 attempts), and the
most similar training archive cases that ended before the evidence are retrieved.

| Query | Top 1 | Majority vote of top 5 | Pattern among top 5 |
| --- | --- | --- | --- |
| The scheme's true transactions (ideal) | 82.9% | 78.9% | 96.1% |
| The case's evidence (realistic) | 10.8% | 11.3% | 28.0% |
| Chance | 12.3% | - | 47.8% |

- Case evidence is clean but incomplete: on average 97.4% of it belongs to the scheme (median 100%), but it covers
  only the alerted account's fragment, whose shape resembles small schemes.
- Retrieval from fragments is no better than chance; it needs the scheme reconstructed first.

## Reconstruction and investigation delay

`05_evaluation/05_evaluate_reconstruction`: 636 validation cases. Reconstruction follows transactions the model
scores >= 0.3 (validation period only; training-period scores are in-sample) from the case's accounts, using only
transactions before the investigation time = alert + delay, capped at the end of validation. Each case's true
scheme is the attempt with the largest overlap (ties broken by attempt ID).

| Setting | Delay (days) | Cases capped | Reachable | Scheme recall | Precision | Top 1 | Vote top 5 | Pattern in top 5 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Evidence only | 0 | 0% | 17.5% | 13.3% | 97.4% | 11.2% | 11.9% | 28.9% |
| Evidence only | 1 | 14.5% | 34.6% | 13.3% | 97.4% | 13.2% | 13.5% | 32.4% |
| Evidence only | 2 | 65.4% | 41.7% | 13.3% | 97.4% | 10.7% | 13.1% | 35.2% |
| Follow >= 0.3 | 0 | 0% | 17.5% | 17.3% | 96.2% | 16.0% | 17.6% | 35.1% |
| Follow >= 0.3 | 1 | 14.5% | 34.6% | 25.2% | 95.5% | 23.9% | 24.4% | 44.3% |
| Follow >= 0.3 | 2 | 65.4% | 41.7% | 29.1% | 94.9% | 25.2% | 25.0% | 49.8% |

- Reachable = share of the scheme between the start of validation and the investigation time (per-case average).
  On average 40.9% of a scheme lies before validation and is excluded here.
- At the alert, most of the scheme is not yet visible; reconstruction recovers about 70% of what is reachable
  after 2 days, staying about 95% precise.
- Retrieval rises from chance level (11.2% top 1) to about twice chance (25.2%), far below the ideal query (82.9%).
- Most 2-day investigations are capped at the end of validation, so that row understates a full 2-day delay.

## Prefix archive

`08_investigation/02_build_prefix_archive` -> `aml_ml.case_archive_prefix`: snapshots of each past scheme at its first
25%, 50% and 75% of transactions (in time order) plus the full scheme, 1,192 in total (identical snapshots of small
schemes kept once). A snapshot is available only after its whole scheme ends.

`05_evaluation/06_evaluate_prefix_retrieval`: the same 636 reconstructions as above, retrieved against the full and the
prefix archive; each past scheme counts once (its best-matching snapshot).

| Setting | Delay (days) | Top 1 (full / prefix) | Vote top 5 (full / prefix) | Pattern in top 5 (full / prefix) |
| --- | --- | --- | --- | --- |
| Evidence only | 0 | 11.2% / 11.6% | 11.9% / 12.7% | 28.9% / 47.5% |
| Evidence only | 1 | 13.2% / 13.4% | 13.5% / 12.1% | 32.4% / 44.7% |
| Evidence only | 2 | 10.7% / 10.7% | 13.1% / 12.3% | 35.2% / 40.9% |
| Follow >= 0.3 | 0 | 16.0% / 17.8% | 17.6% / 19.3% | 35.1% / 56.1% |
| Follow >= 0.3 | 1 | 23.9% / 26.9% | 24.4% / 26.4% | 44.3% / 62.6% |
| Follow >= 0.3 | 2 | 25.2% / 28.9% | 25.0% / 33.8% | 49.8% / 57.4% |

Chance: 12.3% top 1, 47.8% pattern in top 5.

- The prefix archive mainly improves the shortlist (pattern in top 5, up to 62.6%); the top match improves by at most 3.7 points.
- Retrieval is useful as a shortlist of candidate typologies, not as a single answer.

**Runtime:** clearing `DataFrame.attrs` after `toPandas()` (Spark Connect metadata that pandas deep-copies into every
derived frame) cut reconstruction and retrieval from about 930 ms to about 30 ms per case; `05_evaluate_reconstruction`
now runs in 29 seconds instead of about 17 minutes, with identical results.

## Copilot evaluation

`05_evaluation/07_evaluate_copilot`: 24 validation cases (3 per pattern type, seed 42), each investigated by the
copilot (Llama 3.3 70B) 1 day after the alert, with and without the similar-cases tool. The prompt gives both
conditions the 8 IBM pattern names with one-line descriptions and asks for at most three, ranked. Results:
`aml_eval.copilot_eval_v3`, which stores each run's tool calls and messages so the validator can be rerun offline.

| | With retrieval | Without retrieval | Retrieval alone (no LLM) |
| --- | --- | --- | --- |
| True pattern ranked first | 29.2% (7/24) | 25.0% (6/24) | 41.7% (10/24) |
| True pattern in top 3 | 58.3% | 58.3% | - |
| Reports passing the validator | 62.5% | 70.8% | - |
| Mean flags per report | 0.79 | 0.88 | - |

- Flags across all 48 reports: 24 uncited factual sentences, 8 numbers not in the cited source, 8 elided citations.
- The copilot often overrides a correct shortlist (e.g. both scatter-gather cases where retrieval was right were
  ranked FAN-OUT first) and gives the same ranking with or without retrieval in many cases.
- With 24 cases, one case is 4.2 points: the with/without difference is not meaningful.
- Earlier runs (`copilot_eval`, `copilot_eval_v2`) are not comparable: the first measured vocabulary (no pattern
  names were given) and the second used a validator with parsing bugs.
- Validator rule: a sentence needs a citation only if it states a specific fact (account, date or time, or a number
  other than a small count).

## Copilot evaluation, current version (v4)

`05_evaluation/07_evaluate_copilot` re-run with the current copilot (`[trace]` source, stop rule, cleanup of appended
text) and validator; same 24 validation cases, 1 day after the alert. Results: `aml_eval.copilot_eval_v4`.

| | With retrieval | Without retrieval | Retrieval alone |
| --- | --- | --- | --- |
| True pattern ranked first | 33.3% (8/24) | 29.2% (7/24) | 45.8% (11/24) |
| True pattern in top 3 | 62.5% (15/24) | 50.0% (12/24) | - |
| Reports passing the validator | 95.8% (23/24) | 75.0% (18/24) | - |
| Mean flags per report | 0.04 | 0.42 | - |

- All 11 remaining flags are numbers not found in the cited source (1 with retrieval, 10 without).
- These 24 cases were used to develop the copilot and validator, so this is not a held-out result.
- Retrieval alone changed from 41.7% (v3) to 45.8%. The stored scores (run 1a11770e) now include the test period,
  confirmed by a check of `aml_ml.transaction_scores`; that this explains the change is likely but not verified.

## Investigator app and review queue

`apps/investigator` (Streamlit, Databricks App) shows validation cases, their evidence, a pre-generated copilot report
with flagged sentences highlighted, the similar-cases shortlist, and a decision form writing to
`aml_ml.investigator_decisions` (with the investigator's identity and time). The app's service principal can read
`aml_ml` and `aml_gold` and write only the decisions table; it has no access to `aml_eval`.

Reports for the top 30 validation cases by model score are generated in batch by
`08_investigation/05_generate_case_reports` (copilot with retrieval, 1 day after the alert) and stored with their
flags, shortlist, tool calls and messages in `aml_ml.copilot_reports`.

| Queue run | Reports passing the validator |
| --- | --- |
| First batch | 17 / 30 |
| Validator ignores transaction IDs in number checks; shortlist always computed | 19 / 30 |
| `[trace]` source added; copilot told to stop after four sections; appended text cut | 27 / 30 (3 reports with 1 flag each) |

- Each run generated new reports, so changes mix copilot variation with the fixes.
- Failure modes found: the copilot repeating its report until the length limit, and inventing a `[trace_funds]` tag.
- The queue is the 30 highest-scoring cases, not the evaluation sample; the copilot evaluation (24 cases) predates
  these changes and is not directly comparable.

## Money timing after an alert

`09_triage/00_explore_money_timing`, 636 validation cases that overlap a scheme (dollar-weighted).

| When the bank acts | Scheme money still to come (pooled) | Median per case | Cases with nothing left |
| --- | --- | --- | --- |
| Real time (first flagged transaction) | 35.4% | 49.8% | 7.9% |
| End of first alert day (daily batch) | 20.1% | 33.9% | 21.4% |
| One day later | 8.9% | 6.8% | 34.0% |

- Of the money still to come at the end of the first alert day, 12.9% moves within 6 h, 42.9% in 6-24 h,
  28.9% in 24-48 h and 15.3% later.
- Laundering money moves on somewhat faster than normal money: 52.8% vs 43.9% of incoming payments are followed
  by an outgoing payment within 24 h; 73.8% vs 54.7% within 7 days.
- Real-time timing applies to the model, which scores each transaction from earlier data only; rule alerts are
  daily. 26.5% of the money still to come falls after the validation period (labels used for measurement only).

## Scheme cases (one scheme, one case)

`09_triage/01_build_scheme_cases` links validation account cases whose accounts are connected through model-flagged
transactions or case evidence (retrospective, over the validation period); `05_evaluation/08_evaluate_scheme_cases`
scores the result against the labelled schemes.

| Linking rule | Scheme cases | Mixing 2+ schemes | Investigations of the 130 schemes | Schemes split | Non-scheme account cases inside merged scheme cases |
| --- | --- | --- | --- | --- | --- |
| All links (chosen) | 320 | 3.1% | 636 -> 221 (-65%) | 86.9% -> 20.0% | 153 |
| Direct links only | 433 | 2.6% | 636 -> 329 (-48%) | 86.9% -> 40.0% | 149 |

- Raising the link threshold to 0.5694 or using evidence links only gives the same 320 scheme cases as all links:
  grouping is driven by evidence links.
- Of the 153 non-scheme account cases inside merged scheme cases, 8.5% contain laundering; most are false alerts
  directly connected to scheme accounts. 71 merged scheme cases match no named scheme (9.9% contain laundering) and
  could be dismissed as clusters.
- Scheme money visible in evidence: best single account case 36.3%, best scheme case 42.6%.

## Urgency signals

`09_triage/02_urgency_signals` computes, for each scheme case at the end of its first alert day, signals from the
previous 24 hours (label-free); `05_evaluation/09_evaluate_urgency` ranks scheme cases against the scheme money still
to come (173 of 320 scheme cases active; 1.67 billion USD in total).

| Ordering | Spearman | Money captured by top 25% | Active schemes reached by top 25% (max 46.2%) |
| --- | --- | --- | --- |
| Urgency v1: equal-weight mean rank of account cases, money out, recent activity, model score | 0.548 | 77.2% | 43.9% |
| Highest model score | 0.486 | 38.8% | 41.6% |
| Random | -0.017 | 3.9% | 24.9% |

- Money parked (in minus out) is negatively related to money still to come (Spearman -0.214).
- The 5 largest scheme cases hold 85.8% of the money still to come, so dollar capture is concentrated; urgency v1 was
  fixed in advance (equal weights) and still needs confirming on the test period.

## Review capacity simulation

`05_evaluation/10_simulate_review_capacity`: scheme cases arrive at the end of their first alert day; a team reviews
N per day, spread evenly; a review stops the matched schemes' money that moves afterwards (each scheme counted once).
Ceiling (every case reviewed on arrival): 1,535,629,128 USD across 162 schemes.

| Capacity per day | Urgency v1 | Model score | First come | Random |
| --- | --- | --- | --- | --- |
| 20 | 78.0% (93) | 78.8% (93) | 75.0% (70) | 67.1% (76) |
| 40 | 91.7% (109) | 90.6% (114) | 82.0% (94) | 79.1% (93) |
| 80 | 99.0% (122) | 99.0% (123) | 90.3% (116) | 84.6% (117) |

Share of the ceiling stopped (schemes with money stopped). Urgency v1 does not improve on the model-score order;
both beat first-come and random; capacity has the largest effect. The static ranking advantage of urgency v1 (77% vs
39% of money in the top quarter) does not hold once the queue is simulated over time.

**Superseded:** these results use hindsight and ID-ordered ties among saturated scores; see "Point-in-time queue (validation)".

## Final test results: detection

`07_models/02_score_test` reproduced the validated LightGBM model exactly (best iteration 200, validation PR-AUC
0.5876, threshold 0.5694; largest difference from the stored scores 3.5e-13) and scored the test period (run
46265309). `05_evaluation/11_final_test_detection` evaluates both detectors under decision 7.

| Detector | Period | Alerts | Precision | Recall | Evidence precision |
| --- | --- | --- | --- | --- | --- |
| Rules R1-R4 | main (Sep 8-10) | 140 | 30.7% | 1.8% | 4.0% |
| LightGBM + graph | main | 1,263 | 86.0% | 46.0% | 88.2% |
| Rules R1-R4 | tail (from Sep 11) | 48 | 100% | 5.2% | 98.4% |
| LightGBM + graph | tail | 714 | 100% | 77.4% | 98.8% |

- Model, transaction level: PR-AUC 0.5215 on the main test period (1,143 laundering of 1,014,774), 0.9837 on the tail
  (655 of 1,108); at the threshold, precision 87.2% and recall 46.4% (main).
- Validation to test (main): account-day precision 86.3% -> 86.0%, recall 48.9% -> 46.0%, PR-AUC 0.5876 -> 0.5215.
- Sep 8 account-days include validation-period transactions (before 16:12) used for early stopping and the threshold;
  transaction-level results use test transactions only. The tail is almost 60% laundering and is not comparable.
- Clean check on Sep 9-10 only (no validation-period transactions; 1,499 positive account-days): LightGBM 826 alerts,
  precision 84.6%, recall 46.6%; rules 94 alerts, precision 28.7%, recall 1.8%.

## Final test results: investigation layer

`09_triage/10_build_test_cases`, `11_build_test_scheme_cases` and `05_evaluation/12_final_test_investigation`, with the
rules, settings and measures fixed in decision 7. Cases from the frozen runs (rules c94c1920, LightGBM 46265309);
test cases: 1,204 main (Sep 8-10), 601 tail. Nine validation cases now extend into Sep 8 and count as test.

**Corrected:** 83 test cases begin before Sep 8; nine is the net change in the validation count. See "Robustness checks on the final test results".

### Scheme cases
| | Validation | Test, main | Test, tail |
| --- | --- | --- | --- |
| Account cases -> scheme cases | 827 -> 320 | 1,204 -> 422 | 601 -> 95 |
| Mixing two or more schemes | 3.1% | 3.2% | 2.1% |
| Merged scheme cases with a non-scheme case | 30.3% | 30.5% | 2.1% |
| Investigations of the schemes reached | 636 -> 221 (-65%) | 922 -> 275 (-70%) | 599 -> 102 (-83%) |
| Schemes split across 2+ investigations | 86.9% -> 20.0% | 92.0% -> 18.4% | 97.7% -> 12.8% |

### Scheme money still to come (pooled / median per case)
| Moment of action | Validation | Test, main | Test, tail |
| --- | --- | --- | --- |
| Real time (first flagged transaction) | 35.4% / 49.8% | 16.7% / 40.1% | 16.4% / 29.3% |
| End of first alert day | 20.1% / 33.9% | 9.4% / 25.8% | 14.6% / 15.0% |
| One day later | 8.9% / 6.8% | 2.8% / 0.3% | 9.0% / 0.0% |

Every delay cuts the stoppable money roughly in half or more. Pooled dollar levels are lower on test than on
validation (16.7% vs 35.4% in real time); the reason was not measured. The median per case shows the same pattern.

**Corrected:** counted per scheme, the first delay cuts the money still to come by about a third, not in half; see "Confidence intervals for the final test results".

### Capacity simulation, test main (ceiling 1,471,682,112 USD, 174 schemes)
| Capacity per day | Urgency v1 | Model score | First come | Random |
| --- | --- | --- | --- | --- |
| 20 | 68.3% (101) | 87.9% (97) | 67.1% (67) | 62.0% (71) |
| 40 | 94.0% (123) | 96.3% (122) | 83.8% (93) | 70.4% (97) |
| 80 | 97.5% (144) | 99.9% (143) | 86.6% (117) | 72.9% (119) |

Share of the ceiling stopped (schemes with money stopped). Tail (ceiling 269,090,141 USD, 86 schemes): 94.3% for the
model score at 20 per day; every order reaches 94.6% from 40 per day. The model-score order stops the most money;
urgency v1 reaches slightly more schemes but less money, confirming the choice to order by model score.

**Superseded:** point-in-time, no order beats random and the model score adds nothing over first come at 20 per day; see "Final test: point-in-time queue (decision 9)".

## GNN experiments (validation only)

`07_models/03_gnn_feasibility`. Same rows and 31 features as LightGBM: 1,985,711 transactions (train 970,109 from
Sep 4, validation 1,015,602), 259,345 accounts, 64 edge features after encoding. Serverless CPU (4 cores).

**Feasibility.** About 4.8 seconds per training epoch with two rounds of message passing; peak memory about 5.0 GB.

| Model | Validation PR-AUC |
| --- | --- |
| GNN, 2 rounds of message passing (800 epochs) | about 0.43 (plateau from epoch 350; best reading 0.461) |
| GNN, 1 round (400 epochs) | best 0.542 (epoch 300) |
| Same network without message passing (600 epochs) | best 0.569 (epoch 300) |
| GNN, 1 round + dropout 0.3, whole validation graph | best 0.610 (epoch 275) |
| Same GNN, scored point-in-time (hourly) | 0.556 |
| Same GNN, scored with the training graph only | 0.537 |
| LightGBM, 31 features (for reference) | 0.588 |

- Two rounds of message passing overfit: training loss kept falling while validation PR-AUC fell. One round, and
  then dropout on the account representations, reduced this.
- The whole-graph score uses transactions that happen after the one being scored. Scored point-in-time, the GNN is
  below both LightGBM and the network without message passing.
- For the 2-round GNN, scoring with the training graph only roughly halved PR-AUC (0.236 vs 0.458 at epoch 400),
  so the model depends on current-period context.
- Single seed; best checkpoints selected on validation. Repeated runs varied by under 0.01 (CPU non-determinism).
- The GNN was trained on the whole training graph; point-in-time training was not tested. Not scored on test.

## Confidence intervals for the final test results

`05_evaluation/13_test_confidence_intervals`: re-analysis of `12_final_test_investigation`; schemes resampled with
replacement 1,000 times; 95% percentile intervals; the random order is run with 100 seeds. The point estimates
reproduce the recorded results. Queue schedules and scheme cases are held fixed.

### Scheme cases
| | Test, main | Test, tail |
| --- | --- | --- |
| Investigations saved | 70.2% [66.9, 73.4] (922 -> 275) | 83.0% [79.1, 85.7] (599 -> 102) |
| Mixing 2+ schemes | 3.2% [1.5, 5.2] | 2.1% [0.0, 5.3] |

### Money still to come
| Period | Moment of action | Pooled per case | Median per case | Pooled per scheme |
| --- | --- | --- | --- | --- |
| Main | Real time | 16.7% [6.9, 35.5] | 40.1% [31.6, 48.7] | 37.5% [18.8, 70.7] |
| Main | End of first alert day | 9.4% [4.0, 20.1] | 25.8% [15.9, 33.2] | 26.1% [11.0, 59.0] |
| Main | One day later | 2.8% [1.0, 6.8] | 0.3% [0.0, 8.7] | 9.7% [3.5, 23.3] |
| Tail | Real time | 16.4% [5.7, 35.9] | 29.3% [23.8, 35.3] | 15.6% [4.7, 52.5] |
| Tail | End of first alert day | 14.6% [4.5, 31.4] | 15.0% [5.4, 22.3] | 14.6% [4.2, 52.1] |
| Tail | One day later | 9.0% [2.9, 18.5] | 0.0% [0.0, 0.2] | 11.7% [1.9, 44.7] |

### Capacity simulation, test main (share of the ceiling stopped)
| Capacity per day | Model score | Urgency v1 | First come | Random (100 seeds) |
| --- | --- | --- | --- | --- |
| 20 | 87.9% [65.1, 97.1] | 68.3% [19.9, 91.1] | 67.1% [20.1, 90.6] | 68.9% [16.5, 92.3] |
| 40 | 96.3% [88.9, 99.6] | 94.0% [78.2, 99.3] | 83.8% [48.2, 97.4] | 78.0% [32.6, 98.0] |
| 80 | 99.9% [99.7, 100.0] | 97.5% [90.8, 100.0] | 86.6% [53.0, 98.6] | 85.2% [45.9, 99.3] |

Paired differences (main): model score minus first come +20.8 points [+3.2, +56.3] at 20 per day, +12.5 [+1.4, +42.9]
at 40, +13.3 [+1.2, +46.9] at 80. Model score minus urgency v1 +19.6 [+3.2, +52.8] at 20; not clearly different at 40
and 80. Urgency v1 minus first come: not clearly different at 20; positive at 40 and 80. First come minus random: not
clearly different at any capacity. Tail: no order clearly different from another.

- Consolidation is robust.
- The recorded pooled measure counts a scheme once per account case. Counting each scheme once, 37.5% of scheme
  money is still to come in real time (main). Money still to come falls with every delay on every measure; per
  scheme, the first delay cuts it by about a third, not in half.
- The model-score order stops more money than first come at every capacity; the size of the gain is uncertain.
- The recorded random result (62.0%) was a single low draw (seed 42); over 100 seeds random averages 68.9%, and first
  come is not clearly better than random.
- The queue orders still use scores computed over whole retrospective scheme cases (hindsight); superseded by the
  point-in-time queue (decision 9).

## Point-in-time queue (validation)

`05_evaluation/14_pit_queue_validation`. The queue is rebuilt every midnight from what is known by then: account
cases whose first alert day has ended, and links (score >= 0.3, and evidence of known cases) from before midnight.
Each connected group of known, unreviewed cases is one item; cases joining a group after its review form a new item.
A review stops money only of schemes matched by evidence known that day; the ceiling acts on each scheme when it
first becomes visible. Urgency v1 is not evaluated.

| | Retrospective | Point-in-time |
| --- | --- | --- |
| Ceiling (162 schemes) | 1,535,629,128 USD | 835,984,968 USD (-46%) |
| Investigations of the 130 schemes reached | 636 -> 221 (-65%) | 636 -> 305 (-52%) |
| Schemes split across 2+ investigations | 86.9% -> 20.0% | 86.9% -> 63.8% |
| Mixing 2+ schemes | 3.1% | 2.2% |

Share of the point-in-time ceiling stopped:

| Capacity per day | Model score, case-ID ties | Model score (2 decimals), oldest first | First come | Random (100 seeds) |
| --- | --- | --- | --- | --- |
| 20 | 44.5% | 55.2% | 52.8% | 45.5% (35.9-66.6) |
| 40 | 71.5% | 72.8% | 65.8% | 55.8% (43.5-79.2) |
| 80 | 92.8% | 82.1% | 79.4% | 67.2% (45.3-87.4) |

- Model scores saturate: from Sep 6, the top 20 items in the queue all score 1.0000, so ordering by score alone is
  decided by case IDs. 213 of the 320 retrospective validation scheme cases also score >= 0.99, so the recorded
  model-score results (validation and test) were largely decided by ID order among ties.
- Rounding the score to 2 decimals and serving the oldest item first was chosen as the single fix, and frozen for
  test (decision 9). The case-ID order is arbitrary; its 92.8% at 80 per day is above the random range.
- Hindsight accounted for 46% of the retrospective ceiling. Consolidation remains (-52%), with cases joining after a
  review counted as new investigations (a lower bound).

## Final test: point-in-time queue (decision 9)

`05_evaluation/15_pit_queue_test`, run once as fixed in decision 9; 95% intervals from 1,000 resamples of schemes.

| Test, main | Retrospective (recorded) | Point-in-time |
| --- | --- | --- |
| Investigations of the 163 schemes reached | 922 -> 275 (-70.2%) | 922 -> 443 (-52.0% [48.5, 55.2]) |
| Schemes split across 2+ investigations | 92.0% -> 18.4% | 92.0% -> 69.3% |
| Mixing 2+ schemes | 3.2% | 2.3% [1.0, 3.9] |
| Ceiling (174 schemes) | 1,471,682,112 USD | 778,127,009 USD (-47%) |

Share of the point-in-time ceiling stopped:

| Period | Capacity per day | Rounded model score, oldest first | First come | Random (100 seeds) |
| --- | --- | --- | --- | --- |
| Main | 20 | 29.6% [8.7, 60.8] | 29.5% [8.7, 60.8] | 32.7% [7.1, 73.9] |
| Main | 40 | 38.3% [12.6, 74.5] | 43.8% [16.4, 79.9] | 51.5% [18.7, 87.4] |
| Main | 80 | 47.4% [20.6, 84.1] | 41.7% [14.8, 78.0] | 64.1% [28.1, 95.4] |
| Tail | 20 | 68.7% [19.7, 98.8] | 68.7% [19.6, 98.8] | 72.6% [20.4, 98.7] |
| Tail | 40 | 90.9% [63.0, 99.8] | 90.9% [63.0, 99.8] | 78.3% [27.3, 99.7] |
| Tail | 80 | 91.0% [63.1, 99.8] | 91.0% [63.1, 99.8] | 90.2% [63.4, 99.8] |

- Primary comparison (rounded model score minus first come, 20 per day, main): +0.000 [-0.000, +0.000]. Most scores
  round to 1.00, so the two orders nearly coincide.
- No order is clearly better than random at any capacity or period. The only clear difference: rounded score minus
  first come at 80 per day, main, +5.7 points [+0.1, +20.7].
- Random scores highest at 40 and 80 per day (main), not clearly. One possible reason, not tested: oldest-first
  serves cases whose schemes have mostly finished moving money.
- Tail: the 7-day window (Sep 6-12) covers 253 of 601 tail cases, so the tail consolidation (599 -> 134, -77.6%)
  counts only cases inside the window and is not valid; the tail capacity results cover the same window.
- Tail ceiling: 268,843,950 USD over 86 schemes (retrospective: 269,090,141).
- The retrospective queue results (model score 87.9% at 20 per day) are superseded: they combined hindsight with
  ID-ordered ties among saturated scores.

## Robustness checks on the final test results

`05_evaluation/16_test_robustness_checks`: read-only checks on the frozen test outputs. Notebook 12's recorded tables
reproduce, and the rebuilt positive account-days match the recorded ones (main 2,359, tail 922).

### Laundering never reached (test)
| Period | Laundering USD | Named schemes active | Reached (any evidence) | USD in reached schemes | USD in schemes never reached | USD outside named schemes |
| --- | --- | --- | --- | --- | --- | --- |
| Main | 507,293,262 | 183 | 146 | 85.5% | 0.8% | 13.7% |
| Tail | 225,067,032 | 109 | 85 | 99.9% | 0.1% | 0.0% |

Counting only the main scheme of each case: 143 reached in the main period (85.4% of laundering USD).

### Stricter account-day definitions (test, main)
| Positive account-day | Positives | LightGBM precision / recall | Rules precision / recall |
| --- | --- | --- | --- |
| Any laundering transaction (recorded) | 2,359 | 86.0% / 46.0% | 30.7% / 1.8% |
| Laundering >= 10% of its transactions | 2,115 | 77.8% / 46.4% | 29.3% / 1.9% |
| Laundering >= 50% of its transactions | 1,011 | 38.5% / 48.1% | 16.4% / 2.3% |
| 2+ laundering transactions | 281 | 16.9% / 76.2% | 27.9% / 13.9% |

Tail: LightGBM precision 100% / 100% / 98.5% / 22.4% under the same four definitions; rules 100% throughout.
- Definitions fixed before running. About 1 in 10 of the model's correct alerts is an account-day where laundering is
  under 10% of its transactions; at the 50% bar, precision falls to 38.5%. The model's lead over the rules holds.
- Only 281 of 2,359 positive account-days have more than one laundering transaction.

### Boundary cases
83 test cases (77 main, 6 tail) begin before Sep 8; 78 overlap a scheme. The earlier note of "nine validation cases"
was the net change in the validation count (827 -> 818), not the number of cases crossing the boundary.

| Period | Cases | Investigations (retrospective) | Real time, pooled / median | End of first alert day | One day later |
| --- | --- | --- | --- | --- | --- |
| Main | All (recorded) | 922 -> 275 (-70.2%) | 16.7% / 40.1% | 9.4% / 25.8% | 2.8% / 0.3% |
| Main | Without the 83 | 850 -> 271 (-68.1%) | 15.8% / 36.5% | 9.0% / 23.5% | 2.8% / 0.2% |
| Tail | All (recorded) | 599 -> 102 (-83.0%) | 16.4% / 29.3% | 14.6% / 15.0% | 9.0% / 0.0% |
| Tail | Without the 6 | 593 -> 102 (-82.8%) | 15.9% / 28.8% | 14.0% / 15.0% | 8.3% / 0.0% |

The boundary cases change the results only slightly; the point-in-time queue was not rerun without them.