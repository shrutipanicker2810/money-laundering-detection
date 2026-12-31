# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %md
# MAGIC # Silver: IBM laundering attempts
# MAGIC These tables come from the labels, so they are only used for evaluation, not as model inputs.

# COMMAND ----------

dbutils.library.restartPython()

# COMMAND ----------

import os, sys

# Add the repo's src folder to the path so the aml package can be imported
def _repo_root(start: str) -> str:
    path = os.path.abspath(start)
    while path != os.path.dirname(path):
        if os.path.exists(os.path.join(path, "src", "aml", "config.py")):
            return path
        path = os.path.dirname(path)
    raise RuntimeError("Repo root not found")

sys.path.insert(0, os.path.join(_repo_root(os.getcwd()), "src"))

from aml.config import CONFIG, SPLIT
from aml.patterns import RAW_COLUMNS
from aml.splits import split_col, is_tail_col

# COMMAND ----------

from pyspark.sql import functions as F, Window

patterns = spark.table(CONFIG.table(CONFIG.bronze_schema, "ibm_patterns"))
bronze = spark.table(CONFIG.table(CONFIG.bronze_schema, "ibm_transactions"))
transactions = spark.table(CONFIG.table(CONFIG.silver_schema, "ibm_transactions"))

links_table = CONFIG.table(CONFIG.silver_schema, "ibm_transaction_attempts")
attempts_table = CONFIG.table(CONFIG.silver_schema, "ibm_attempts")

# COMMAND ----------

# Check the split cut-offs in the config against the 60% and 80% points of the data
per_minute = (
    transactions.groupBy("timestamp").count()
    .withColumn("cum", F.sum("count").over(Window.orderBy("timestamp")))
)
total = transactions.count()

for name, frac in [("train_end", 0.6), ("val_end", 0.8)]:
    cut = per_minute.where(F.col("cum") > int(frac * total)).agg(F.min("timestamp")).first()[0]
    print(f"{name}: data {cut}, config {getattr(SPLIT, name)}")
    if str(cut) != getattr(SPLIT, name):
        raise ValueError(f"{name} in SplitConfig does not match the data")

# COMMAND ----------

# Same transaction id as the silver transactions table
dup_window = Window.partitionBy(*RAW_COLUMNS).orderBy(F.lit(1))

tx_ids = (
    bronze
    .withColumn("dup_rank", F.row_number().over(dup_window))
    .withColumn("transaction_id", F.xxhash64(*RAW_COLUMNS, "dup_rank"))
    .select(*RAW_COLUMNS, "transaction_id")
)

# COMMAND ----------

# Every pattern row should match exactly one transaction
joined = patterns.join(tx_ids, RAW_COLUMNS, "left")

bad_matches = (
    joined.groupBy("attempt_id", "row_in_attempt")
    .agg(F.count("transaction_id").alias("matches"))
    .where(F.col("matches") != 1)
    .count()
)
pattern_rows = patterns.count()
print(f"pattern rows: {pattern_rows:,}, not matching exactly one transaction: {bad_matches:,}")

if bad_matches > 0:
    raise ValueError("Pattern rows do not match transactions one to one")

# COMMAND ----------

# regexp_extract returns "" when there is no match, so turn that into null before casting
def _extract_int(col, pattern):
    value = F.regexp_extract(col, pattern, 1)
    return F.when(value != "", value).cast("int")

links = (
    joined
    .select("transaction_id", "attempt_id", "pattern_type", "pattern_detail", "row_in_attempt")
    .join(transactions.select("transaction_id", "timestamp", "from_account_id", "to_account_id"),
          "transaction_id")
    .withColumn("pattern_max_degree", _extract_int("pattern_detail", r"Max (\d+)-degree"))
    .withColumn("pattern_max_hops", _extract_int("pattern_detail", r"Max (\d+) hops"))
    .withColumn("split", split_col(F.col("timestamp")))
    .withColumn("is_tail", is_tail_col(F.col("timestamp")))
)

if links.select("transaction_id").distinct().count() != pattern_rows:
    raise ValueError("A transaction is linked to more than one attempt")

(
    links.write
    .mode("overwrite")
    .option("overwriteSchema", "true")
    .saveAsTable(links_table)
)

# COMMAND ----------

# One row per attempt; attempt_split uses the attempt's start time
links = spark.table(links_table)

accounts = (
    links.select("attempt_id", F.col("from_account_id").alias("account_id"))
    .union(links.select("attempt_id", F.col("to_account_id").alias("account_id")))
    .groupBy("attempt_id")
    .agg(F.countDistinct("account_id").alias("n_accounts"))
)

attempts = (
    links.groupBy("attempt_id", "pattern_type", "pattern_detail", "pattern_max_degree", "pattern_max_hops")
    .agg(
        F.count("*").alias("n_transactions"),
        F.min("timestamp").alias("start_ts"),
        F.max("timestamp").alias("end_ts"),
        (F.countDistinct("split") > 1).alias("crosses_cutoff"),
        F.max("is_tail").alias("ends_in_tail"),
    )
    .join(accounts, "attempt_id")
    .withColumn("span_days", (F.unix_timestamp("end_ts") - F.unix_timestamp("start_ts")) / 86400)
    .withColumn("attempt_split", split_col(F.col("start_ts")))
)

(
    attempts.write
    .mode("overwrite")
    .option("overwriteSchema", "true")
    .saveAsTable(attempts_table)
)

# COMMAND ----------

# Basic checks
attempts = spark.table(attempts_table)
laundering = transactions.where(F.col("is_laundering") == 1).count()
print(f"{attempts_table}: {attempts.count():,} attempts")
print(f"laundering transactions in an attempt: {pattern_rows:,} of {laundering:,} ({pattern_rows / laundering:.1%})")

display(
    attempts.groupBy("pattern_type")
    .agg(
        F.count("*").alias("attempts"),
        F.sum("n_transactions").alias("transactions"),
        F.expr("percentile(span_days, 0.5)").alias("median_span_days"),
        F.max("span_days").alias("max_span_days"),
    )
    .orderBy("pattern_type")
)
display(attempts.groupBy("attempt_split", "crosses_cutoff", "ends_in_tail").count().orderBy("attempt_split"))
