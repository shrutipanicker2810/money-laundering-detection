# Money Laundering Detection

Detecting money laundering transactions with Databricks.

## Dataset

[IBM Transactions for Anti Money Laundering (AML)](https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml) - Altman et al., *Realistic Synthetic Financial Transactions for Anti-Money Laundering Models*, NeurIPS 2023.

## Setup

1. Clone the repo into a Databricks Git folder.
2. Run `notebooks/00_setup/00_create_catalog_objects.py`.
3. Upload `HI-Small_Trans.csv`, `HI-Small_Patterns.txt` and `HI-Small_accounts.csv` to `/Volumes/workspace/aml_raw/landing/ibm/`.

## Running the pipeline

Run the notebooks in this order (all under `notebooks/`). Later notebooks read tables written by earlier ones.

1. `00_setup/00_create_catalog_objects`, then the `01_bronze` and `02_silver` notebooks.
2. `03_gold`: `01_transaction_features`, `02_edges`, `03_accounts`, `04_transaction_graph_features`.
3. `05_evaluation/00_build_eval_tables` (labels, used only for evaluation).
4. Detection: `04_detection/00_create_alert_tables`, `04_detection/01_run_rules`, `07_models/01_lgbm`.
5. Investigation: `08_investigation/00_build_cases`, `01_build_case_archive`, `02_build_prefix_archive`.
6. Triage: `09_triage/00_explore_money_timing`, `01_build_scheme_cases`, `02_urgency_signals`.
7. Copilot: `08_investigation/03_check_copilot_tools`, `04_run_copilot`, `05_generate_case_reports`.
8. Validation evaluations: `05_evaluation/01` to `10`, and the checks in `06_graph_tools`.
9. Final test: `07_models/02_score_test`, `09_triage/10_build_test_cases`, `09_triage/11_build_test_scheme_cases`,
   then `05_evaluation/11_final_test_detection` and `12_final_test_investigation`.
10. Robustness: `05_evaluation/13` to `16` (13 and 16 run notebook 12 first, so keep them in the same folder).
11. Optional: `07_models/03_gnn_feasibility` (GNN experiments, validation only).
12. Detector v1: `03_gold/05_transaction_habit_features`, then `07_models/05_lgbm_v1`. The steps above
    still use v0; see `docs/detector_v1.md` before switching them.
13. Final test of v1 (decision 11): `07_models/06_score_test_v1`. Already scored; later runs show the saved results.

`08_investigation/00_build_cases` uses the latest run of each detector; after step 9 adds a newer model run,
re-running it changes the validation cases. Test notebooks keep their own copies of shared logic on purpose, so a
later code change cannot alter a recorded test result.

## Limitations

- A GraphSAGE-style GNN was evaluated on validation and not adopted: scored point-in-time, it reached 0.556 PR-AUC, below LightGBM (0.588). Details in `docs/results.md` (decision 8).