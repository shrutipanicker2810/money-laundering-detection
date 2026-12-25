# Detector v1

Everything about the v1 laundering detector: how it differs from v0, every feature it uses, how it was chosen and tested, how to
run it and what is still open. v0 is the model in `07_models/01_lgbm`; v1 is the model in `07_models/05_lgbm_v1`.
Adopted on 2026-12-25 (decision 10 in `docs/decisions.md`). Chosen on **validation**, then scored once on the **test** period, where
it beat v0.

**Contents:** [Summary](#summary) | [How the model differs](#how-the-model-differs) | [What makes v1 better](#what-makes-v1-better) |
[Features](#features) | [How it was chosen](#how-it-was-chosen) | [Final test](#final-test-run-once) |
[Where it helps](#where-it-helps-and-where-it-does-not) | [Checks](#checks) | [How to run](#how-to-run) |
[Switching to v1](#switching-the-rest-of-the-project-to-v1) | [Limits](#limits) | [Files](#files)

## Summary

v1 is still LightGBM, with stronger limits against overfitting and 44 features instead of 31.

| Test (Sep 8-10) | v0 retrained | v1 |
| --- | --- | --- |
| Transaction PR-AUC | 0.507 | **0.608** |
| Account-day precision | 78.4% | **95.6%** |
| Account-day recall | 47.5% | **50.2%** |
| Account-days alerted | 1,430 | 1,240 |
| False alerts (approx.) | 309 | 55 |

The recorded results of the original v0 run are better than this retrained copy; see [Final test](#final-test-run-once).

| Validation (Sep 6 13:36 to Sep 8 16:12) | v0 | v1 |
| --- | --- | --- |
| Transaction PR-AUC | 0.592 | **0.665** |
| Account-day precision | 83.6% | **95.2%** |
| Account-day recall | 51.6% | **53.7%** |
| Account-days alerted | 1,072 | 979 |
| Transaction precision / recall | 85.6% / 51.5% | 94.9% / 56.3% |
| Alert threshold | 0.5416 | 0.3618 |

From the Databricks run of `07_models/05_lgbm_v1` on 2026-12-25 (seed 42), both models on the same rows. Precision and recall
are at each model's own best-F1 threshold on validation, so they are slightly optimistic. v1 raises fewer alerts, far fewer of
them false, and still finds slightly more laundering.

## How the model differs

Both versions are LightGBM: many small decision trees, each correcting the ones before it.

| Setting | v0 | v1 | What the change does |
| --- | --- | --- | --- |
| `reg_lambda` | 0 | 10 | Makes each tree more cautious when few examples support a decision |
| `min_child_samples` | 50 | 200 | Each final group in a tree needs at least 200 transactions |
| `num_leaves` | 31 | 63 | Allows more detailed trees, kept in check by the two settings above |
| `colsample_bytree` | 0.8 | 0.5 | Each tree sees a random half of the features, so it relies less on a few |
| `learning_rate` | 0.03 | 0.02 | Each tree changes the result a little less |
| Number of trees | Up to 3,000, stopped early using validation (223 in the local run) | 500, fixed | v1's training does not look at validation |
| `subsample`, `subsample_freq` | 0.8, 1 | 0.8, 1 | No change |
| Random seed | 42 | 42 | No change |

Other differences:

- **Alert threshold.** v1 raises an alert at a score of 0.3618 or more. The original v0 used 0.5694. Each was chosen as the best F1 on
  validation. Scores of the two versions are not on the same scale.
- **Repeatable order.** v1 sorts the rows before training, because row order changes the trees slightly. The LightGBM version is fixed
  at 4.7.0.
- **Separate output.** v1 writes to `aml_ml.transaction_scores_v1` and raises no alerts unless `PUBLISH_ALERTS = True`.

**What did not change:** the data, the time split, the training rows (from Sep 4), the labels, and the way results are measured.

## What makes v1 better

Validation PR-AUC, adding one change at a time (averaged over seeds, local runs; gains are calculated before rounding):

| Step | PR-AUC | Gain |
| --- | --- | --- |
| v0 | 0.590 | |
| + v1 settings | 0.640 | +0.049 |
| + 3 pattern features | 0.656 | +0.016 |
| + 10 habit features = v1 | 0.665 | +0.009 |

1. **The settings matter most.** They give about two thirds of the gain, and `reg_lambda` alone gives nearly all of that (0.639).
   Laundering is about 1 in 1,000 transactions, so a model with weak limits can learn details of a few examples that do not repeat.
   This is the likely reason, not something tested separately.
2. **The pattern features help** by showing shapes that involve more than the two accounts in a transaction.
3. **The habit features add a little.** Their gain was not statistically clear on the second period.

**Most used features in v1** (share of total gain, Databricks run): `pair_prior_txns` 18.6%, `is_new_pair` 12.9%,
`has_conversion_leg` 8.6%, `amount_usd` 6.3%, `dst_secs_since_prev` 5.8%, `log_amount_usd` 5.7%, `payment_format` 5.7%,
`src_same_format_share_7d` 3.7%, `hour` 3.0%. These show what the model relies on, not what causes laundering.

## Features

| Feature group | Number | v0 | v1 | Built by |
| --- | --- | --- | --- | --- |
| Transaction | 13 | yes | yes | `03_gold/01_transaction_features` |
| Account and pair activity | 18 | yes | yes | `03_gold/04_transaction_graph_features` |
| Patterns | 3 | no | **new in the model** | `03_gold/04_transaction_graph_features` (already built, not used by v0) |
| Payment habits | 10 | no | **new** | `03_gold/05_transaction_habit_features` |

**How to read the names.** `src` is the sender and `dst` the receiver. `n` is a number of transactions and `usd` an amount in US
dollars. `out` is money sent and `in` is money received. `24h` and `7d` are the previous 24 hours and 7 days.

**No future information.** Activity, pattern and habit features use only transactions from before the current transaction's minute
(decision 2). The two conversion flags are the exception: they compare transactions within the same minute. No feature uses the
laundering label.

### Transaction features (13, in v0 and v1)

Facts about the transaction itself.

| Feature | Meaning |
| --- | --- |
| `amount_usd` | Amount paid, converted to US dollars with the median rate of the training period |
| `log_amount_usd` | The same amount on a log scale (base 10, after adding 1) |
| `is_round_amount` | The amount paid, in its own currency, is a multiple of 100 |
| `payment_format` | How it was paid, for example ACH or cheque (category) |
| `payment_currency` | Currency paid (category) |
| `receiving_currency` | Currency received (category) |
| `is_cross_currency` | The two currencies differ |
| `is_self_transfer` | Sender and receiver are the same account |
| `is_conversion_leg` | A currency conversion inside one account, with a payment of the converted amount leaving that account in the same minute |
| `has_conversion_leg` | A payment to another account whose amount was converted inside the sender's account in the same minute |
| `is_intra_bank` | Both accounts are at the same bank |
| `hour` | Hour of the day |
| `day_of_week` | Day of the week |

### Account and pair activity features (18, in v0 and v1)

What the sender, the receiver and the two together were doing just before the transaction.

| Feature | Meaning |
| --- | --- |
| `src_n_out_24h` | Transactions the sender sent in the previous 24 hours |
| `src_usd_out_24h` | US dollars the sender sent in the previous 24 hours |
| `src_n_in_24h` | Transactions the sender received in the previous 24 hours |
| `src_usd_in_24h` | US dollars the sender received in the previous 24 hours |
| `src_secs_since_prev` | Seconds since the sender's last transaction, in either direction |
| `src_new_receivers_24h` | First-ever payments to a receiver that the sender made in the previous 24 hours |
| `src_n_out_7d` | Transactions the sender sent in the previous 7 days |
| `src_secs_since_last_in` | Seconds since the sender last received money |
| `amount_vs_src_avg_7d` | This amount divided by the sender's average payment in the previous 7 days |
| `dst_n_out_24h` | Transactions the receiver sent in the previous 24 hours |
| `dst_usd_out_24h` | US dollars the receiver sent in the previous 24 hours |
| `dst_n_in_24h` | Transactions the receiver received in the previous 24 hours |
| `dst_usd_in_24h` | US dollars the receiver received in the previous 24 hours |
| `dst_secs_since_prev` | Seconds since the receiver's last transaction, in either direction |
| `dst_new_senders_24h` | First-ever payments from a sender that the receiver got in the previous 24 hours |
| `dst_n_in_7d` | Transactions the receiver received in the previous 7 days |
| `pair_prior_txns` | Earlier transactions from this sender to this receiver |
| `is_new_pair` | This sender has never paid this receiver before |

### Pattern features (3, added in v1)

Whether this transaction completes a known laundering shape. All cover the previous 7 days.

| Feature | Meaning | Shape it can show |
| --- | --- | --- |
| `cyc2_7d` | Earlier payments from the receiver back to the sender | Money going back and forth |
| `cyc3_paths_7d` | Accounts through which money already went from the receiver to the sender in two steps | A cycle of three accounts |
| `sg_paths_7d` | Accounts through which money already went from the sender to the receiver in two steps | Scatter-gather: split up, then collected |

Very busy middle accounts (more than 100 payments in 7 days on the side used) are left out of the two-step paths.

### Payment habit features (10, added in v1)

How the two accounts usually move money, over the previous 7 days. ACH is a type of electronic bank transfer.

| Feature | Meaning |
| --- | --- |
| `src_ach_out_7d` | ACH payments the sender made |
| `src_ach_in_7d` | ACH payments the sender received |
| `dst_ach_in_7d` | ACH payments the receiver received |
| `dst_ach_out_7d` | ACH payments the receiver made |
| `src_ach_in_usd_7d` | US dollars the sender received by ACH from other accounts |
| `amount_vs_src_ach_in_7d` | This amount divided by `src_ach_in_usd_7d`. Near 1 means the sender is passing on about what came in |
| `src_ach_out_share_7d` | Share of the sender's payments that were ACH |
| `dst_ach_in_share_7d` | Share of the receiver's incoming payments that were ACH |
| `src_same_format_share_7d` | Share of the sender's payments that used the same format as this one |
| `dst_same_format_share_7d` | Share of the receiver's incoming payments that used the same format as this one |

Shares and ratios are empty when the account has no such history. LightGBM handles empty values itself.

### Features tried but not used

| Group | Number | What it described | Why it was left out |
| --- | --- | --- | --- |
| Money flow | 11 | Whether the amount matches money that recently came in | Smaller gain than patterns or habits |
| Counterparty history | 17 | How many partners the accounts have, account age, usual amounts, bank size | Smaller gain, and none on the second period |
| Neighbours | 14 | Activity of the accounts one step away | Smaller gain |
| Currency habits | 2 | How often the accounts used this currency | No gain, and may reflect how the simulator converts currency |

## How it was chosen

Every option was trained on the train split from Sep 4 and compared on two periods:

- **Main:** the validation period, as in `01_lgbm` (1,015,602 transactions, 1,082 laundering).
- **Second:** train before Sep 5 14:00, score the rest of the train split. It shows whether a gain repeats elsewhere.

Values are PR-AUC, averaged over 2-3 seeds unless marked.

| Model | Features | Main | Second |
| --- | --- | --- | --- |
| LightGBM, v0 settings | 31 | 0.590 | 0.555 |
| LightGBM, v0 + `reg_lambda=10` | 31 | 0.639 | 0.610 |
| LightGBM, v1 settings | 31 | 0.640 | 0.612 |
| XGBoost | 31 | 0.641 | 0.611 |
| CatBoost (1 seed) | 31 | 0.629 | - |
| Extra trees (1 seed) | 31 | 0.623 | - |
| Random forest (1 seed) | 31 | 0.620 | - |
| Neural network (1 seed) | 31 | 0.596 | - |
| Logistic regression (1 seed) | 31 | 0.546 | - |
| LightGBM, v1 settings | + patterns | 0.656 | 0.624 |
| LightGBM, v1 settings | + habits, with currency habits | 0.663 | 0.627 |
| LightGBM, v1 settings | + money flow | 0.653 | 0.619 |
| LightGBM, v1 settings | + counterparty history | 0.651 | 0.612 |
| LightGBM, v1 settings | + neighbours | 0.650 | 0.614 |
| LightGBM, v1 settings | + patterns + habits, with currency habits | 0.665 | 0.629 |
| **LightGBM, v1 settings** | **+ patterns + habits (v1)** | **0.665** | **0.632** |
| LightGBM, v1 settings | all groups (88 features) | 0.670 | 0.624 |

Paired differences, with 95% intervals from resampling sender accounts:

| Comparison | Main | Second |
| --- | --- | --- |
| v1 settings minus v0 settings (31 features) | +0.049 [0.038, 0.061] | +0.055 [0.039, 0.073] |
| v1 minus v1 settings with 31 features | +0.026 [0.012, 0.042] | +0.019 [0.008, 0.031] |
| v1 minus the same without habits | +0.009 [0.002, 0.015] | +0.007 [-0.002, 0.017] |
| v1 minus the same with currency habits | +0.000 [-0.003, 0.003] | +0.002 [-0.004, 0.008] |

- **Why not XGBoost:** it ties LightGBM, so there is no reason to switch library.
- **Why not all features:** the gain on the main period did not repeat on the second. The groups left out are described above.
- **Why no currency habits:** they might reflect how the simulator converts currency, and removing them costs nothing.
- **Weakest part:** the habit features' own gain is small and not clear on the second period.

## Final test (run once)

`07_models/06_score_test_v1` scores v1 on the test period, next to v0 rebuilt on the same rows. The rules were fixed before any
v1 test result (decision 11).

1. Run it with `RUN_TEST = False`. It checks that the rebuilt v1 matches the stored run of `05_lgbm_v1` and reads no test row.
2. If the check passes, set `RUN_TEST = True` and run all cells once. It saves the scores in `aml_ml.transaction_scores_v1_test`.
3. While that table exists, every later run reuses the saved scores and shows the same results, whatever `RUN_TEST` says. The test
   period is not scored a second time.

The results are also stored in `aml_eval.detector_v1_test_results`, one row per measure and period.

The first attempt (2026-12-25) stopped with an error on the save step, before any test score was saved or test label read. Only
that line was changed.

**Result (2026-12-25, Databricks): v1 is better on test.** The whole interval of the primary comparison is above zero.

| Test, main period (Sep 8-10) | v0 rebuilt | v1 | v1 minus v0 |
| --- | --- | --- | --- |
| Transaction PR-AUC (primary) | 0.507 [0.434, 0.574] | 0.608 [0.534, 0.680] | **+0.101 [0.081, 0.127]** |
| Account-day precision | 78.4% [76.1, 80.5] | 95.6% [94.4, 96.6] | +17.2 points [14.9, 19.4] |
| Account-day recall | 47.5% [45.3, 49.7] | 50.2% [48.0, 52.4] | +2.7 points [1.6, 3.9] |
| Account-days alerted | 1,430 | 1,240 | |

- Sep 9-10 only (no overlap with validation): precision 73.0% to 95.9%, recall 47.4% to 50.4%.
- Tail (from Sep 11, 655 of 1,108 transactions are laundering, so not comparable): both 100% account-day precision; recall 78.7% to 86.3%.
- Main-period recall is higher on all eight named patterns, for example stack 68.2% to 82.2% and random 66.7% to 82.2%.
- Laundering outside the named patterns is 459 of the 1,143 laundering transactions (40%). Recall there is 0.4% for v0 and 0.7% for v1.
- v1's PR-AUC fell from 0.665 on validation to 0.608 on test. v0's fell from 0.592 to 0.507.

**Which v0.** The v0 here was retrained in the same notebook. The frozen v0 has recorded test results of 0.522 PR-AUC, 86.0% precision
and 46.0% recall. Against those, v1's precision gain is smaller, about 10 points, and the PR-AUC gain about 0.09.
No paired interval was computed for that comparison.

## Where it helps and where it does not

Recall on validation laundering transactions, at each model's threshold:

| Laundering pattern | Transactions | v0 | v1 |
| --- | --- | --- | --- |
| Scatter-gather | 147 | 85.0% | 92.5% |
| Fan-out | 65 | 89.2% | 93.8% |
| Gather-scatter | 100 | 83.0% | 92.0% |
| Fan-in | 64 | 81.2% | 89.1% |
| Random | 45 | 68.9% | 88.9% |
| Cycle | 65 | 72.3% | 83.1% |
| Stack | 157 | 76.4% | 82.2% |
| Bipartite | 50 | 78.0% | 76.0% |
| Not in a named pattern | 389 | 0.5% | 0.5% |

Databricks run. v1 is better on seven of the eight named patterns; bipartite is level (one transaction fewer here, two more in the
local run). **Neither model finds laundering outside the named patterns**, which is 36% of the laundering transactions
here. That, not the choice of model, now limits recall most.

## Checks

- **No future data.** Deleting every later transaction and rebuilding changed none of the 54 experimental features
  (457,080 rows). The notebook repeats a point-in-time check on sampled rows.
- **No label leak.** With shuffled training labels, PR-AUC falls to 0.002.
- **The notebooks match the experiments.** The habit notebook gives the same values as the experiment on all 1,985,711
  rows, and the model notebook the same PR-AUC (0.6646).
- **Reproduced on Databricks** (2026-12-25): v1 PR-AUC 0.6654, against 0.6646 locally. Publishing alerts has not been run there;
  locally it was tested with the alert reason text replaced, because the local PySpark stand-in lacks `format_string`.
- **Similar results in both places.** Run locally, the model notebook gave PR-AUC 0.589 for v0 and 0.665 for v1, and account-day
  precision / recall of 88.1% / 49.4% and 95.4% / 53.8%. v1 barely moves between the two runs; v0 moves more.

## How to run

1. `03_gold/04_transaction_graph_features`, if `aml_gold.transaction_pattern_features` does not exist yet.
2. `03_gold/05_transaction_habit_features`. Writes `aml_gold.transaction_habit_features`.
3. `07_models/05_lgbm_v1` with `PUBLISH_ALERTS = False`. Trains v0 and v1, prints the tables above and writes
   `aml_ml.transaction_scores_v1`. It stops if v1 does not beat v0 by at least 0.03.

**Expect small differences from the numbers above.** LightGBM samples rows by position, so row order changes the model
even with a fixed seed: shuffling the rows moved v0 between 0.588 and 0.591. The notebook sorts by `transaction_id` to
make reruns repeatable, but those IDs differ between Databricks and the local run. This may also be why v0 reruns gave
0.5876 and 0.5928; that was not confirmed.

## Switching the rest of the project to v1

Merging this changes no existing table or result. v0 stays the detector behind the cases, scheme cases, review queue
and copilot until these steps are taken:

1. **Publish alerts.** Set `PUBLISH_ALERTS = True`. `08_investigation/00_build_cases` and
   `05_evaluation/01_evaluate_rules` use the latest `gbt` run, so the validation cases will change when they are rerun.
2. **Choose the link threshold again.** Scheme cases, the queue and reconstruction link transactions scored 0.3 or
   more. That was chosen for v0, and v1's scores are on a different scale (alert threshold 0.36 against 0.54 to 0.72 for
   v0), so 0.3 does not mean the same thing.
3. **Point the readers at the new scores.** `05_evaluation/05`, `05_evaluation/06` and `src/aml/copilot_tools.py` read
   `aml_ml.transaction_scores` without choosing a run. Do not add v1 rows to that table: they would be mixed with v0's.
   Notebooks with a fixed `SCORES_RUN_ID` need the new table and run ID.
4. **Rerun the validation evaluations** of the investigation layer.

`01_lgbm` is not needed for v1. Every run of it replaces the whole `aml_ml.transaction_scores` table with one new run ID, so
notebooks that name an earlier run, such as 1a11770e, then find no scores.

## Limits

- **Chosen on one validation period.** About 20 models and settings and 8 feature sets were compared on the same validation period, so
  expect a smaller gain on new data. (On the one test run the gain held.) The number of trees was also informed by that period.
- **The test period is now used.** It was not completely unseen by the project: v0's test results were known when v1 was built.
  Any later change to v1 needs new held-out data for a fair test.
- **Missed laundering.** v1 still misses almost all laundering outside the named patterns: it found 0.7% of it on test.
- **Short history.** Data starts on Sep 1, so the 7-day features cover fewer than 7 days for transactions before Sep 8.
- **Synthetic data.** Some strong features, such as `has_conversion_leg`, `payment_format` and `hour`, may reflect the
  simulator (see the shortcut test in `docs/results.md`). That test was not repeated for v1.

## Files

| Path | Content |
| --- | --- |
| `notebooks/03_gold/05_transaction_habit_features.ipynb` | Habit features |
| `notebooks/07_models/05_lgbm_v1.ipynb` | Training, comparison with v0, scores and optional alerts |
| `notebooks/07_models/06_score_test_v1.ipynb` | The one-time test of v1 (decision 11) |
