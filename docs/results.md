# Results

Final results on IBM HI-Small (synthetic data). Test = held-out period, scored once under protocols fixed in
advance (decisions 7 and 9 in `docs/decisions.md`). The full record of every run, including results later
corrected, is in this file's Git history (the versions before Dec 18, 2026), and every number can be reproduced
from the notebooks in `notebooks/05_evaluation`.

## Summary

| Question | Answer |
| --- | --- |
| Do graph features beat rules? | Yes: 86.0% vs 30.7% precision, 46.0% vs 1.8% recall (test). |
| Does a GNN do better? | No: 0.556 PR-AUC point-in-time vs 0.588 for LightGBM (validation); not adopted. |
| Does detector v1 improve on v0? | Yes: against the frozen v0 on test, PR-AUC +0.087 [0.066, 0.108], account-day precision +9.6 points [7.6, 11.6] and recall +4.2 [3.1, 5.3], with slightly fewer alerts. v1 is Shruti Panicker's detector (decision 10). |
| Does acting fast matter? | Yes: money still to come falls with every delay. |
| How early are schemes caught? | The frozen v0 in real time catches 75% of schemes, at least half of them at the scheme's first transaction; v1 catches 98.9%, but the 21 extra schemes hold 0.1% of the money, so money moved before detection is unchanged (19.2%). Daily alerts add about 13 hours; the rules catch 26%, about 3 days late. |
| How much does hindsight inflate results? | Little for detector scores (+0.020 PR-AUC, not in every seed); more for the investigation layer (stoppable money overstated by 89%, consolidation by 18 points, and the queue's model-score advantage disappears). |
| Do scheme cases reduce duplicate work? | Yes: 52% fewer investigations of the same schemes (test, point-in-time). |
| Does ordering the queue by model score help? | No: point-in-time, no order beats random. |
| Can past cases identify the pattern from an alert? | Barely: 10.8% from alert evidence vs 82.9% from the complete scheme. |
| Does the LLM copilot help? | Its reports are grounded (95.8%); retrieval ranks patterns better in this sample (45.8% vs 33.3%), but the difference is not statistically clear on 24 cases. |

## Detection (test)

| Main period (Sep 8-10) | Rules R1-R4 | LightGBM + graph features |
| --- | --- | --- |
| Account-day precision / recall [95% CI] | 30.7% [21.6, 40.0] / 1.8% [1.2, 2.6] | 86.0% [84.1, 88.0] / 46.0% [43.8, 48.4] |
| Sep 9-10 only (no overlap with validation) | 28.7% / 1.8% | 84.6% / 46.6% |
| Positive = laundering >= 10% of the account-day | 29.3% / 1.9% | 77.8% / 46.4% |
| Positive = laundering >= 50% of the account-day | 16.4% / 2.3% | 38.5% / 48.1% |
| Transaction PR-AUC [95% CI] | - | 0.522 [0.494, 0.551] |
| Transaction F1 at the frozen threshold [95% CI] | - | 60.5% [57.8, 63.4] |

- Validation to test: precision 86.3% -> 86.0%, recall 48.9% -> 46.0%; PR-AUC 0.588 -> 0.5215.
- Tail (from Sep 11, almost 60% laundering, not comparable): LightGBM 100% precision, 77.4% recall; rules 100%, 5.2%.
- Graph features (validation): PR-AUC 0.287 with transaction features only, 0.588 with the 18 graph features added.
- Attempt coverage (validation): the model's evidence touches 55.3% of laundering attempts; rules R1-R4 touch none
  of the cycle, stack, fan-in or random attempts.
- Shortcut test (validation): without suspected simulator artifacts (hour, conversion legs, payment format), PR-AUC
  0.468, still well above transaction features alone.
- GNN (validation): 0.610 PR-AUC when it could see later transactions, 0.556 point-in-time; the same network without
  message passing 0.569. Not adopted (decision 8).
- Pattern features (validation): adding point-in-time cycle and two-step path counts raised PR-AUC in every one of
  four seeds, by +0.009 to +0.027 (mean 0.595 -> 0.611); cycle recall 63% -> 82% in one run. Not yet tested on
  held-out data.

## Detector v1

v1 is LightGBM with stronger regularisation, plus the pattern features and 10 payment-habit features (decision 10). It was
scored once on test (decision 11) and beat v0. Every other result in this file uses v0. Details: `docs/detector_v1.md`.

| Test, main period (Sep 8-10) | v0 rebuilt | v1 | v1 minus v0 |
| --- | --- | --- | --- |
| Transaction PR-AUC (primary) | 0.507 [0.434, 0.574] | 0.608 [0.534, 0.680] | **+0.101 [0.081, 0.127]** |
| Account-day precision | 78.4% [76.1, 80.5] | 95.6% [94.4, 96.6] | +17.2 points [14.9, 19.4] |
| Account-day recall | 47.5% [45.3, 49.7] | 50.2% [48.0, 52.4] | +2.7 points [1.6, 3.9] |
| Account-days alerted | 1,430 | 1,240 | |

- v0 was rebuilt in the same notebook so both score the same rows; its frozen results are in the table under "Detection (test)".
  Against the frozen v0 (86.0% precision, 0.522 PR-AUC) the gains are smaller: about 10 points and 0.09.
- Main-period recall is higher on all eight named patterns. Laundering outside them (40% of the total) is still missed: 0.4% and
  0.7% recall.

**Against the frozen v0** (`05_evaluation/13_test_confidence_intervals`, cell 7; paired, resampling sender accounts for
transactions and accounts for account-days)

| Test, main period | Frozen v0 | v1 | v1 minus frozen v0 |
| --- | --- | --- | --- |
| Transaction PR-AUC | 0.522 [0.446, 0.588] | 0.608 [0.532, 0.676] | +0.087 [0.066, 0.108] |
| Transaction precision / recall | 87.2% / 46.4% | 95.8% / 52.1% | +8.6 [5.9, 11.4] / +5.7 [3.7, 7.9] points |
| Transaction F1 | 60.5% | 67.5% | +6.9 points [4.9, 9.0] |
| Account-day precision | 86.0% | 95.6% | +9.6 points [7.6, 11.6] |
| Account-day recall | 46.0% | 50.2% | +4.2 points [3.1, 5.3] |
| Account-day alerts | 1,263 | 1,240 | |

- Against the frozen v0, v1's gain is smaller than against the rebuilt v0 (+0.101 PR-AUC, +17.2 points of precision),
  mainly because the rebuilt v0 is weaker and uses a lower threshold.
- Resampling sender accounts gives wider intervals than resampling transactions (frozen v0 PR-AUC [0.446, 0.588]
  here, [0.494, 0.551] in "Detection (test)"), because laundering transactions of one account are linked.
- Reproduction: `03_gold/05`, `07_models/05_lgbm_v1` and `06_score_test_v1` were rerun unchanged in a second Databricks
  workspace and reproduced every validation and test number exactly (validation PR-AUC 0.6654; test primary
  comparison +0.1014 [0.081, 0.127]). The rerun scored the test period a second time, with no change of model or
  setting.

**Validation**

| Validation, Databricks run | v0 | v1 |
| --- | --- | --- |
| Transaction PR-AUC | 0.592 | 0.665 |
| Account-day precision / recall | 83.6% / 51.6% | 95.2% / 53.7% |

- On a second period inside the train split, PR-AUC rose from 0.555 to 0.632.
- XGBoost tied LightGBM; CatBoost, forests, a neural network and logistic regression scored lower.
- Validation recall rose on seven of the eight named patterns and was level on bipartite. Laundering outside them (36% of the total) is
  still missed: 0.5% recall for both.

## Investigation layer (test, main period; 95% intervals over schemes)

**Money still to come**

| Moment of action | Per scheme | Median per case |
| --- | --- | --- |
| First flagged transaction | 37.5% [18.8, 70.7] | 40.1% [31.6, 48.7] |
| End of the first alert day | 26.1% [11.0, 59.0] | 25.8% [15.9, 33.2] |
| A day later | 9.7% [3.5, 23.3] | 0.3% [0.0, 8.7] |

**Scheme cases and review queue (point-in-time, decision 9)**

| Measure | Result |
| --- | --- |
| Investigations of the 163 schemes reached | 922 -> 443 (-52.0% [48.5, 55.2]) |
| Scheme cases mixing 2+ schemes | 2.3% [1.0, 3.9] |
| Stoppable money (ceiling) | 778 million USD over 174 schemes |

| Reviews per day | Model score (rounded), oldest first | First come | Random (100 seeds) |
| --- | --- | --- | --- |
| 20 | 29.6% | 29.5% | 32.7% |
| 40 | 38.3% | 43.8% | 51.5% |
| 80 | 47.4% | 41.7% | 64.1% |

- Primary comparison (model score minus first come, 20 per day): +0.000 [-0.000, +0.000]. No order is clearly better
  than random; model scores saturate at 1.0.
- Hindsight: the retrospective version gave 70% fewer investigations and a ceiling of 1.47 billion USD (-47%
  point-in-time).
- Coverage: the schemes reached hold 85.5% of laundering USD; named schemes never reached 0.8%; laundering outside
  named schemes 13.7%.

## Investigation tools (validation)

| Query | Pattern ranked first |
| --- | --- |
| The complete scheme (ideal) | 82.9% |
| The alert's evidence | 10.8% (chance 12.3%) |
| Evidence plus reconstruction, 2 days after the alert | 25.2% (28.9% with the prefix archive) |

- Alert evidence is clean (97.4% belongs to the scheme) but covers only about 13% of it at alert time.
- Numeric shape statistics retrieve the right pattern far better than text embeddings of the scheme (82.9% vs 23.7%
  top 1, complete schemes).
- Cycle finding (`find_cycles`): recovers the accounts of 37 of 44 cycle attempts (84%); rules cover 0% of cycles.

## Time to detection (test, main period; 95% intervals over schemes)

88 schemes whose first transaction is in the main test period. A scheme never detected counts as all its money moved.

| Detector | Detected | Within 24 h | Median hours (detected) | Money moved before detection, pooled |
| --- | --- | --- | --- | --- |
| Model, real time (score >= 0.5694) | 75.0% [65.9, 84.1] | 67.0% [58.0, 77.3] | 0.0 | 19.2% [6.3, 43.4] |
| Model, daily alert | 75.0% [65.9, 84.1] | 61.4% [51.1, 71.6] | 12.8 | 27.6% [12.8, 57.2] |
| Rules, daily alert | 26.1% [17.0, 35.2] | 4.5% [1.1, 9.1] | 77.5 | 81.0% [38.2, 99.3] |
| v1, real time (score >= 0.3618) | 98.9% [96.6, 100] | 93.2% [87.5, 97.7] | 0.0 | 19.2% [6.2, 43.4] |

- At least half of the schemes the model detects are flagged at the scheme's first transaction (median 0 hours).
- Real time vs daily alerts: 19.2% vs 27.6% of money moved before detection (point estimates; the intervals overlap).
- v1 detects 23.9 points more schemes than the frozen v0 [14.8, 33.0]: 21 more schemes, holding 0.10% of the schemes'
  money, so money moved before detection is unchanged. The large schemes were already caught at their first
  transaction; the money still counted as moved left at or before that transaction.
- v1 rows use its test scores from `07_models/06_score_test_v1`; daily-batch times for v1 are derived from its scores
  (`05_evaluation/17_time_to_detection`, last cell).

## Hindsight audit

How much each result changes when future information is available, against the point-in-time version.

| Component | With future information | Point-in-time | Effect |
| --- | --- | --- | --- |
| LightGBM features (validation PR-AUC, mean of 4 seeds) | 0.615 | 0.595 | +0.020 (3 of 4 seeds higher) |
| GNN (validation PR-AUC) | 0.610 | 0.556 | +0.054 |
| Scheme consolidation (test, main) | -70.2% | -52.0% | Overstated by 18 points |
| Stoppable money (test, main ceiling) | 1.47 billion USD | 0.78 billion USD | Overstated by 89% |
| Queue: model score minus first come (test, 20 per day) | +20.8 points | +0.0 points | Advantage disappears |
| Retrieval, pattern ranked first (validation) | 82.9% (complete scheme) | 10.8% (alert evidence) | Near chance |

- Future-data features: the same 18 graph features with windows looking backwards and forwards, and pair features
  over the whole period (`07_models/04_pattern_features`); same rows and settings, seeds 42 and 1-3.
- Hindsight matters little for detector scores built on backward-looking features, but changes several conclusions
  of the investigation layer. Two rows mix hindsight with other effects: the retrospective queue also broke ties
  among saturated scores by ID, and alert evidence is incomplete partly because it covers only the alerted account.
  The GNN (one seed) and LightGBM (four seeds) rows should not be compared with each other.

## Copilot (24 development cases, not held out; 95% intervals over cases)

| | With retrieval | Without retrieval | Retrieval alone |
| --- | --- | --- | --- |
| True pattern ranked first | 33.3% [16.7, 50.0] | 29.2% [12.5, 45.8] | 45.8% [29.1, 62.5] |
| True pattern in top 3 | 62.5% | 50.0% | - |
| Reports passing the evidence check | 95.8% [87.5, 100] | 75.0% [58.3, 91.7] | - |

- No difference is statistically clear: copilot with retrieval minus retrieval alone (top 1) -12.5 points
  [-29.2, +4.2]; with minus without retrieval (top 1) +4.2 [0.0, +12.5]; (evidence check) +20.8 [0.0, +41.7].
- Version 3 to version 4: reports passing the evidence check 62.5% -> 95.8% (with retrieval).

## Superseded results

- **Retrospective review queue** (model score 87.9% vs first come 67.1%): used hindsight and ID-ordered ties among
  saturated scores. Replaced by the point-in-time queue.
- **"Every delay halves the stoppable money":** per scheme, the first delay cuts it by about a third.
- **"Nine boundary cases":** 83 test cases begin before Sep 8; results change only slightly without them.