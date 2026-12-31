# Switching between HI-Small and HI-Medium
This guide explains how to run the LightGBM v1 pipeline on HI-Small or HI-Medium. The `DATASET` line in `src/aml/config.py` decides which dataset the notebooks read and write. Each dataset has its own tables, so once both are built, switching needs no rerun.

## What differs between the datasets

| Setting | HI-Small | HI-Medium | Where it is set |
| --- | --- | --- | --- |
| Raw files | `HI-Small_Trans.csv`, `HI-Small_Patterns.txt`, `HI-Small_accounts.csv` | `HI-Medium_Trans.csv`, `HI-Medium_Patterns.txt`, `HI-Medium_accounts.csv` | `config.py` |
| Table schemas | `aml_bronze`, `aml_silver`, `aml_gold`, `aml_ml`, `aml_eval` | The same names ending in `_medium` | `config.py` |
| Transactions | 5,078,345 | 31,898,238 | From the data |
| Training ends (`train_end`) | 2022-09-06 13:36 | 2022-09-09 20:43 | `config.py` |
| Validation ends (`val_end`) | 2022-09-08 16:12 | 2022-09-14 05:46 | `config.py` |
| Normal activity ends (`main_period_end`) | 2022-09-11 00:00 | 2022-09-17 00:00 | `config.py` |
| LightGBM v1 alert threshold | 0.3618 | 0.2963 | `src/case_review/settings.py` |
| Case review schemas | `aml_case_review`, `aml_case_review_eval` | `aml_case_review_medium`, `aml_case_review_eval_medium` | `settings.py` |

Both datasets keep their raw files in `/Volumes/workspace/aml_raw/landing/ibm/`, and only the file names tell them apart. Keep the original names. HI-Medium files saved under HI-Small names would be loaded into the HI-Small tables.

## Switch datasets

The steps are the same in both directions.

1. In Databricks, open `src/aml/config.py` and set the dataset. Leave everything else in the file as it is.

   ```python
   DATASET = "HI-Medium"     # or "HI-Small"
   ```
2. Restart the Python session in **every open notebook**. A notebook that isn’t restarted keeps using the previous dataset and can overwrite its tables.

   ```python
   dbutils.library.restartPython()
   ```
3. Run the notebook’s setup cell again (the one with `_repo_root`), then check the dataset in a temporary cell:

   ```python
   from aml.config import CONFIG, SPLIT, DATASET
   
   print(DATASET, SPLIT.train_end, SPLIT.val_end)
   for schema, name in [
       (CONFIG.bronze_schema, "ibm_transactions"),
       (CONFIG.silver_schema, "ibm_transactions"),
       (CONFIG.gold_schema, "transaction_features"),
       (CONFIG.eval_schema, "transaction_labels"),
   ]:
       table = CONFIG.table(schema, name)
       print(table, f"{spark.table(table).count():,}")
   ```

   Every table should show the same count: **5,078,345** for HI-Small or **31,898,238** for HI-Medium. If a table is missing, build the dataset first. If a count belongs to the other dataset, see “Tables contain the wrong dataset” at the end.
4. If you use the case review app, change `SCHEMA` near the top of `apps/case_review/app.py` and deploy the app again. The app doesn’t read `config.py`.

   ```python
   SCHEMA = "workspace.aml_case_review_medium"     # HI-Small: "workspace.aml_case_review"
   ```

The alert threshold and review times in `settings.py` follow `DATASET`, so they need no edit.

The app needs access to each case review schema once. For a new schema, replace `<app-id>` with the app’s service principal client ID:

```sql
GRANT USE SCHEMA, SELECT ON SCHEMA workspace.aml_case_review_medium TO `<app-id>`;
GRANT MODIFY ON TABLE workspace.aml_case_review_medium.decisions TO `<app-id>`;
GRANT MODIFY ON TABLE workspace.aml_case_review_medium.report_signoffs TO `<app-id>`;
```

## Build or rebuild a dataset

Do this the first time you use a dataset, or when its raw files or a feature notebook change. Upload the three raw files to the landing folder under their original names, set `DATASET`, then run the notebooks in this order. Each run replaces the tables of the dataset that is set.

### Data steps

| Order | Notebooks | What they write |
| --- | --- | --- |
| 1 | `00_setup/00_create_catalog_objects` | Schemas and landing folder |
| 2 | `01_bronze` 01, 02, 03 | Raw files as tables |
| 3 | `02_silver` 01, 03, 04 | Clean transactions, laundering attempts, accounts |
| 4 | `03_gold` 01, 02, 03, 04, 05 | Features, edges, accounts |
| 5 | `05_evaluation/00_build_eval_tables` | Labels and attempts |

`02_silver/03` compares the split dates with the data. If they differ, it stops and prints the right date. Put that date in `config.py` under the right dataset, restart the session and run it again.

The train, validation and test split is saved in the gold and label tables. After changing a split date, rerun everything from `02_silver/03` onwards.

### LightGBM v1 steps

| Order | Step | Notes |
| --- | --- | --- |
| 6 | Run `07_models/05_lgbm_v1` | Replaces `transaction_scores_v1` and prints v0 against v1. Use high memory for HI-Medium |
| 7 | Update `ALERT_THRESHOLD` in `src/case_review/settings.py` | Use the threshold step 6 prints, under the right dataset |
| 8 | Run `10_case_review` 01, 02, 03 | Use high memory for 01 on HI-Medium |
| 9 | Run `10_case_review/04_draft_reports` | Drafts reports for escalated cases |
| 10 | Run `07_models/06_score_test_v1` | Final test, scored once per dataset. Needs only step 6. Use high memory for HI-Medium |

Run the final test with `RUN_TEST = False` first. This only checks that the model matches step 6. If the check passes, set `RUN_TEST = True` and run all cells. The scores are saved, so later runs show the same results. The rules are in `docs/decisions.md`: decision 11 for HI-Small and decision 12 for HI-Medium.

These parts of the repo currently run on HI-Small only. None of them is needed for the steps above.

- `07_models/01_lgbm` and `02_score_test`, the earlier v0 model. Don’t rerun `01_lgbm` on HI-Small: it replaces the saved v0 scores that other notebooks look up by run ID.
- `05_evaluation` 01 to 17, `08_investigation`, `09_triage` and the investigator app, which are built on v0.

## Common problems

| What you see | Cause | Fix |
| --- | --- | --- |
| `train_end` or `val_end in SplitConfig does not match the data` | Wrong dataset set, wrong raw file, or split dates not filled in yet for this dataset | Check `DATASET` and the row count before changing any date |
| Table names have the wrong ending | The session wasn’t restarted after the switch | Restart the session and run from the first cell |
| `TABLE_OR_VIEW_NOT_FOUND` in a `_medium` schema | An earlier notebook hasn’t been run for HI-Medium | Run the shared steps in order |
| `TABLE_OR_VIEW_NOT_FOUND` in the app | `SCHEMA` in `app.py` points to the other dataset | Change `SCHEMA` and deploy again |
| `No module named 'aml'` when running `settings.py` | The file is only meant to be imported | Save it and run the notebook instead |
| GPU environment is incompatible with CPU | The notebook uses a GPU base environment | Choose the standard one in the Environment panel |

### Tables contain the wrong dataset

This happens when raw files are saved under the other dataset’s name, or a notebook wasn’t restarted after a switch. Databricks keeps earlier versions of each table, so you can usually go back. Find the last good version of each affected table, then restore it:

```sql
DESCRIBE HISTORY workspace.aml_silver.ibm_transactions;

-- Replace 3 with the last version from before the wrong data was loaded
RESTORE TABLE workspace.aml_silver.ibm_transactions TO VERSION AS OF 3;
```

Check every table written by the notebooks you ran, not only the four in the count check.

Restore within seven days. By default, Databricks may delete older versions after that. If they are gone, upload the correct raw files, set `DATASET`, and rebuild the affected tables in the order above.
