# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %md
# MAGIC # Bronze: IBM accounts

# COMMAND ----------

dbutils.library.restartPython()

# COMMAND ----------

import os, re, sys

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

target_table = CONFIG.table(CONFIG.bronze_schema, "ibm_accounts")

# COMMAND ----------

# Read the CSV with all columns as strings so bank ids keep their leading zeros
raw = (
    spark.read
    .option("header", "true")
    .option("mode", "FAILFAST")
    .csv(CONFIG.ibm_accounts_path)
)

# Header names to snake_case, e.g. "Bank ID" -> bank_id
names = {c: re.sub(r"[^0-9a-z]+", "_", c.strip().lower()).strip("_") for c in raw.columns}
print(names)

missing = {"bank_id", "account_number"} - set(names.values())
if missing:
    raise ValueError(f"Accounts file is missing columns: {missing}")

# Add source file and load time to each row
df = raw.select(
    *[F.col(f"`{c}`").alias(n) for c, n in names.items()],
    F.col("_metadata.file_path").alias("_source_file"),
    F.current_timestamp().alias("_ingested_at"),
)

# COMMAND ----------

# Overwrite so re-runs replace the table instead of duplicating rows
(
    df.write
    .mode("overwrite")
    .option("overwriteSchema", "true")
    .saveAsTable(target_table)
)

# COMMAND ----------

# Basic checks
bronze = spark.table(target_table)
print(f"{target_table}: {bronze.count():,} rows")
display(bronze.limit(5))
