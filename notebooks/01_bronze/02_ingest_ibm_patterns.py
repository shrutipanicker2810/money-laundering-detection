# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %md
# MAGIC # Bronze: IBM laundering patterns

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
from aml.patterns import PATTERN_COLUMNS, parse_patterns

# COMMAND ----------

from pyspark.sql import functions as F
from pyspark.sql.types import StructType, StructField, StringType, IntegerType

# Attempt columns first, then the raw transaction columns kept as strings
schema = StructType(
    [
        StructField("attempt_id", IntegerType()),
        StructField("pattern_type", StringType()),
        StructField("pattern_detail", StringType()),
        StructField("row_in_attempt", IntegerType()),
    ]
    + [StructField(c, StringType()) for c in PATTERN_COLUMNS[4:]]
)

target_table = CONFIG.table(CONFIG.bronze_schema, "ibm_patterns")

# COMMAND ----------

# The file is small and depends on line order, so it is parsed in Python
with open(CONFIG.ibm_patterns_path) as f:
    records = parse_patterns(f)

df = (
    spark.createDataFrame(records, schema)
    .withColumn("_source_file", F.lit(CONFIG.ibm_patterns_path))
    .withColumn("_ingested_at", F.current_timestamp())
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
print(f"{target_table}: {bronze.count():,} rows, "
      f"{bronze.select('attempt_id').distinct().count():,} attempts")

if bronze.where(F.col("is_laundering") != "1").count() > 0:
    raise ValueError("All pattern rows should be labelled as laundering")

display(
    bronze.groupBy("pattern_type")
    .agg(F.countDistinct("attempt_id").alias("attempts"), F.count("*").alias("transactions"))
    .orderBy("pattern_type")
)
