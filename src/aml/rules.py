"""Rule-based detector.

Each rule takes the edges DataFrame and returns (alerts, parameters). Alerts follow
ALERT_COLUMNS, the shared format of aml_ml.alerts. Thresholds come from full training
days only, so no labels are used and no validation or test data informs them.
"""
import json
import uuid
from datetime import datetime, timedelta, timezone

from pyspark.sql import DataFrame, functions as F

from aml.config import SPLIT
from aml.splits import split_col

ALERT_COLUMNS = [
    "alert_id", "run_id", "detector", "rule_id", "account_id", "alert_ts",
    "window_start", "score", "evidence_txn_ids", "reason", "split",
]


# ---------- Shared helpers ----------

WARMUP_DAYS = 3


def first_usable_day(edges: DataFrame):
    """First calendar day rules may use. The first WARMUP_DAYS days are warm-up: with little history,
    most counterparties still look new. Measured: new-receiver counts settle from the fourth day."""
    first = edges.agg(F.min(F.to_date("timestamp"))).first()[0]
    return first + timedelta(days=WARMUP_DAYS)


def first_payments(edges: DataFrame) -> DataFrame:
    """Each sender-receiver pair's first transaction, with its calendar day as `day`.
    The first payment is known at the moment it happens, so no future data is used."""
    pair_first = edges.groupBy("src_account_id", "dst_account_id").agg(F.min("timestamp").alias("first_ts"))
    return (
        edges.join(pair_first, ["src_account_id", "dst_account_id"])
        .filter(F.col("timestamp") == F.col("first_ts"))
        .withColumn("day", F.to_date("timestamp"))
    )


def daily_threshold(daily: DataFrame, value_col: str, percentile: float, start_day) -> int:
    """Percentile of value_col over full training days from start_day onward. At least 1."""
    train = daily.filter(
        (F.col("day") >= F.lit(start_day)) & (F.col("day") < F.to_date(F.lit(SPLIT.train_end)))
    )
    t = train.agg(F.expr(f"percentile_approx({value_col}, {percentile})").alias("t")).first()["t"]
    return max(int(t or 0), 1)


def to_alerts(hits: DataFrame, run_id: str, rule_id: str, account_col: str,
              value_col: str, threshold: int, reason_fmt: str) -> DataFrame:
    """Shape a rule's daily hits (one row per account and day) into alert rows.

    `hits` needs: account_col, `day`, value_col and `evidence_txn_ids`.
    reason_fmt gets three values: the count, the day, the threshold.
    """
    return hits.select(
        F.expr("uuid()").alias("alert_id"),
        F.lit(run_id).alias("run_id"),
        F.lit("rules").alias("detector"),
        F.lit(rule_id).alias("rule_id"),
        F.col(account_col).alias("account_id"),
        F.date_add("day", 1).cast("timestamp").alias("alert_ts"),
        F.col("day").cast("timestamp").alias("window_start"),
        (F.col(value_col) / F.lit(threshold)).cast("double").alias("score"),
        "evidence_txn_ids",
        F.format_string(reason_fmt, F.col(value_col), F.col("day").cast("string"), F.lit(threshold)).alias("reason"),
        split_col(F.col("day").cast("timestamp")).alias("split"),
    )


# ---------- Rules ----------

def r1_fan_out_new_receivers(edges: DataFrame, run_id: str, rule_id: str, percentile: float = 0.999):
    """Account pays unusually many receivers it has never paid before, in one calendar day.

    'New' = the first payment ever from this sender to this receiver, which is known at the
    moment it happens, so no future data is used. Self-transfers are excluded.
    """
    e = edges.filter(~F.col("is_self_transfer"))
    start_day = first_usable_day(e)

    daily = (
        first_payments(e).groupBy("src_account_id", "day")
        .agg(
            F.countDistinct("dst_account_id").alias("n_new_receivers"),
            F.collect_set("transaction_id").alias("evidence_txn_ids"),
        )
        .filter(F.col("day") >= F.lit(start_day))
    )

    threshold = daily_threshold(daily, "n_new_receivers", percentile, start_day)
    hits = daily.filter(F.col("n_new_receivers") > F.lit(threshold))
    alerts = to_alerts(
        hits, run_id, rule_id, "src_account_id", "n_new_receivers", threshold,
        "Paid %d new receivers on %s (threshold: more than %d)",
    )
    return alerts, {"percentile": percentile, "threshold": threshold,
                    "warmup_days": WARMUP_DAYS, "first_usable_day": str(start_day)}

def r2_fan_in_new_senders(edges: DataFrame, run_id: str, rule_id: str, percentile: float = 0.999):
    """Account receives from unusually many senders that have never paid it before, in one calendar day.

    A typical collection point. 'New' = the first payment ever from this sender to this receiver.
    Self-transfers are excluded; warm-up days are skipped, as in R1.
    """
    e = edges.filter(~F.col("is_self_transfer"))
    start_day = first_usable_day(e)

    daily = (
        first_payments(e).groupBy("dst_account_id", "day")
        .agg(
            F.countDistinct("src_account_id").alias("n_new_senders"),
            F.collect_set("transaction_id").alias("evidence_txn_ids"),
        )
        .filter(F.col("day") >= F.lit(start_day))
    )

    threshold = daily_threshold(daily, "n_new_senders", percentile, start_day)
    hits = daily.filter(F.col("n_new_senders") > F.lit(threshold))
    alerts = to_alerts(
        hits, run_id, rule_id, "dst_account_id", "n_new_senders", threshold,
        "Received from %d new senders on %s (threshold: more than %d)",
    )
    return alerts, {"percentile": percentile, "threshold": threshold,
                    "warmup_days": WARMUP_DAYS, "first_usable_day": str(start_day)}
    
# Every rule in the current rule set. Adding a rule = one function + one line here.
RULES = {
    "R1_fan_out_new_receivers": r1_fan_out_new_receivers,
    "R2_fan_in_new_senders": r2_fan_in_new_senders,
}


# ---------- Runner ----------

def run_rules(spark, edges: DataFrame, alerts_table: str, runs_table: str, version: str = "v1") -> str:
    """Run every rule in RULES under one run_id, save their alerts, then record the run.

    The run record is written last, so a run that failed part-way has alerts but no record
    and is easy to spot and ignore.
    """
    run_id = str(uuid.uuid4())
    started_at = datetime.now(timezone.utc)
    parameters = {}

    for rule_id, rule in RULES.items():
        alerts, params = rule(edges, run_id, rule_id)
        alerts.select(*ALERT_COLUMNS).write.mode("append").saveAsTable(alerts_table)
        parameters[rule_id] = params

    n_alerts = spark.table(alerts_table).filter(F.col("run_id") == run_id).count()
    run_row = spark.createDataFrame(
        [(run_id, "rules", version, json.dumps(parameters), "all",
          started_at, datetime.now(timezone.utc), n_alerts)],
        spark.table(runs_table).schema,
    )
    run_row.write.mode("append").saveAsTable(runs_table)
    return run_id