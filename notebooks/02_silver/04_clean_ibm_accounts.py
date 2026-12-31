# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %md
# MAGIC # Silver: IBM accounts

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

from aml.config import CONFIG

# COMMAND ----------

from pyspark.sql import functions as F

source_table = CONFIG.table(CONFIG.bronze_schema, "ibm_accounts")
target_table = CONFIG.table(CONFIG.silver_schema, "ibm_accounts")

bronze = spark.table(source_table)
transactions = spark.table(CONFIG.table(CONFIG.silver_schema, "ibm_transactions"))

# COMMAND ----------

# The accounts file writes bank ids without leading zeros (210 instead of 0210), and some banks
# in the transactions only differ by their zeros (010 and 0010), so the transaction format is
# looked up by matching on the bank id without zeros plus the account number
tx_account_formats = (
    transactions.select(F.col("from_bank").alias("bank_id"), F.col("from_account").alias("account_number"),
                        F.col("from_account_id").alias("account_id"))
    .union(transactions.select(F.col("to_bank").alias("bank_id"), F.col("to_account").alias("account_number"),
                               F.col("to_account_id").alias("account_id")))
    .distinct()
    .withColumn("bank_key", F.regexp_replace("bank_id", "^0+", ""))
)

other_cols = [c for c in bronze.columns if c not in ("bank_id", "account_number") and not c.startswith("_")]

silver = (
    bronze.select(
        F.trim("bank_id").alias("file_bank_id"),
        F.trim("account_number").alias("account_number"),
        *[F.trim(c).alias(c) for c in other_cols],
    )
    .withColumn("bank_key", F.regexp_replace("file_bank_id", "^0+", ""))
    .join(tx_account_formats, ["bank_key", "account_number"], "left")
    .select(
        # Accounts with no transactions keep the bank id from the accounts file
        F.coalesce("account_id", F.concat_ws("_", "file_bank_id", "account_number")).alias("account_id"),
        F.coalesce("bank_id", "file_bank_id").alias("bank_id"),
        "account_number",
        "file_bank_id",
        F.col("account_id").isNotNull().alias("in_transactions"),
        *other_cols,
    )
)

print(f"accounts file rows with no transactions: {silver.where(~F.col('in_transactions')).count():,}")

# COMMAND ----------

# Data quality checks
checks = silver.agg(
    F.count("*").alias("rows"),
    F.countDistinct("account_id").alias("distinct_ids"),
    F.sum((F.col("bank_id").isNull() | (F.col("bank_id") == "")).cast("int")).alias("missing_bank_id"),
    F.sum((F.col("account_number").isNull() | (F.col("account_number") == "")).cast("int")).alias("missing_account_number"),
).first().asDict()

for name, value in checks.items():
    print(f"{name}: {value:,}")

failures = [name for name in ("missing_bank_id", "missing_account_number") if checks[name] > 0]
if checks["distinct_ids"] != checks["rows"]:
    failures.append("duplicate_account_id")

if failures:
    raise ValueError(f"Data quality checks failed: {failures}")

# COMMAND ----------

# Accounts in transactions that are missing from the accounts file
tx_accounts = (
    transactions.select(F.col("from_account_id").alias("account_id"))
    .union(transactions.select(F.col("to_account_id").alias("account_id")))
    .distinct()
)
missing = tx_accounts.join(silver, "account_id", "left_anti")

n_tx_accounts = tx_accounts.count()
n_missing = missing.count()
print(f"transaction accounts: {n_tx_accounts:,}, missing from accounts file: {n_missing:,}")

# A large gap usually means the bank ids are formatted differently, e.g. without leading zeros
if n_missing > 0.01 * n_tx_accounts:
    display(missing.limit(10))
    raise ValueError("More than 1% of transaction accounts are missing from the accounts file")

# COMMAND ----------

(
    silver.write
    .mode("overwrite")
    .option("overwriteSchema", "true")
    .saveAsTable(target_table)
)

# COMMAND ----------

result = spark.table(target_table)
print(f"{target_table}: {result.count():,} rows")
display(result.limit(5))
