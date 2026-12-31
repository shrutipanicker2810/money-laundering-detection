"""Names and fixed values of the case review system."""
from aml.config import CONFIG, SPLIT

SCHEMA = f"{CONFIG.catalog}.aml_case_review{CONFIG.schema_suffix}"            # queue, evidence, decisions: never holds labels
EVAL_SCHEMA = f"{CONFIG.catalog}.aml_case_review_eval{CONFIG.schema_suffix}"  # results, computed with labels

# Existing tables, read only
EDGES = CONFIG.table(CONFIG.gold_schema, "edges")
SCORES = CONFIG.table(CONFIG.ml_schema, "transaction_scores_v1")

# New tables
REASONS, CASES = f"{SCHEMA}.transaction_reasons", f"{SCHEMA}.cases"
CASE_TXNS, DECISIONS = f"{SCHEMA}.case_transactions", f"{SCHEMA}.decisions"
RESULTS = f"{EVAL_SCHEMA}.results"

# A transaction at or above it opens a case. HI-Small: detector v1 (decision 11). HI-Medium: the threshold 07_models/05_lgbm_v1 prints
ALERT_THRESHOLD = {"HI-Small": 0.3618, "HI-Medium": 0.2963}[CONFIG.ibm_variant]
if ALERT_THRESHOLD is None:
    raise ValueError("Set the HI-Medium ALERT_THRESHOLD in src/case_review/settings.py: 07_models/05_lgbm_v1 prints it")
LINK_THRESHOLD = 0.2            # a transaction at or above it joins a case it is connected to
LOOKBACK_DAYS = 7
START, END = SPLIT.train_end, SPLIT.val_end     # validation period: v1 was not trained on it

# Moments at which the queue is built. Each queue uses only transactions before its moment.
REVIEW_TIMES = {
    "HI-Small": ["2022-09-07 00:00:00", "2022-09-08 00:00:00", END],
    "HI-Medium": ["2022-09-11 00:00:00", "2022-09-12 00:00:00", "2022-09-13 00:00:00", "2022-09-14 00:00:00", END],
}[CONFIG.ibm_variant]

# Report writer: only for cases an investigator has escalated
REPORTS, SIGNOFFS = f"{SCHEMA}.reports", f"{SCHEMA}.report_signoffs"
REPORT_RESULTS = f"{EVAL_SCHEMA}.report_results"
REPORT_MODEL = "databricks-meta-llama-3-3-70b-instruct"
