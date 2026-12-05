"""Rule-based detector.

Each rule takes the edges DataFrame and returns (alerts, parameters). Alerts follow
ALERT_COLUMNS, the shared format of aml_ml.alerts. Thresholds come from full training
days only, so no labels are used and no validation or test data informs them.
"""
import json
import uuid
from datetime import datetime, timedelta, timezone

from pyspark.sql import DataFrame, Window, functions as F

from aml.config import SPLIT
from aml.splits import day_split_col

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
        day_split_col(F.col("day")).alias("split"),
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

PASS_THROUGH_MINUTES = 60
AMOUNT_TOLERANCE = 0.10
MIN_PASS_THROUGH_SHARE = 0.5
MIN_PASS_THROUGH_COUNT = 2


def r3_rapid_pass_through(edges: DataFrame, run_id: str, rule_id: str, percentile: float = 0.999):
    """Account passes money on quickly: an incoming payment is followed, at least one minute and at
    most PASS_THROUGH_MINUTES later, by the account's next outgoing payment of a similar amount
    (within AMOUNT_TOLERANCE, in USD).

    Counted on the day the onward payment happens, so no data after the alert time is used. To avoid
    flagging busy accounts on coincidental matches, at least MIN_PASS_THROUGH_SHARE of the account's
    incoming payments that day must pass through. Self-transfers are excluded.

    Known limit: pass-throughs are counted on the onward payment's day but incoming payments on their
    own day, so near midnight the share can exceed 1. The fixed values above are final: do not re-tune
    them on validation or test.
    """
    e = edges.filter(~F.col("is_self_transfer") & F.col("amount_usd").isNotNull())

    events = (
        e.select(F.col("dst_account_id").alias("account_id"), "timestamp", "transaction_id",
                 "amount_usd", F.lit("in").alias("direction"))
        .unionByName(
            e.select(F.col("src_account_id").alias("account_id"), "timestamp", "transaction_id",
                     "amount_usd", F.lit("out").alias("direction"))
        )
        .withColumn("ts_s", F.col("timestamp").cast("long"))
    )

    # The earliest outgoing payment from 1 minute to PASS_THROUGH_MINUTES after each event
    following = (
        Window.partitionBy("account_id").orderBy("ts_s")
        .rangeBetween(60, PASS_THROUGH_MINUTES * 60)
    )
    outgoing = F.when(
        F.col("direction") == "out",
        F.struct(F.col("timestamp").alias("ts"), F.col("amount_usd").alias("amount"),
                 F.col("transaction_id").alias("txn_id")),
    )
    passes = (
        events.withColumn("next_out", F.min(outgoing).over(following))
        .filter((F.col("direction") == "in") & F.col("next_out").isNotNull())
        .filter(F.abs(F.col("next_out.amount") - F.col("amount_usd")) <= AMOUNT_TOLERANCE * F.col("amount_usd"))
        .withColumn("day", F.to_date("next_out.ts"))
    )

    daily = passes.groupBy("account_id", "day").agg(
        F.count("*").alias("n_pass_through"),
        F.array_union(F.collect_set("transaction_id"), F.collect_set("next_out.txn_id")).alias("evidence_txn_ids"),
    )

    # Share of the account's incoming payments that day that passed through
    incoming = (
        e.withColumn("day", F.to_date("timestamp"))
        .groupBy(F.col("dst_account_id").alias("account_id"), "day")
        .agg(F.count("*").alias("n_incoming"))
    )
    daily = (
        daily.join(incoming, ["account_id", "day"], "left")
        .withColumn("share", F.col("n_pass_through") / F.col("n_incoming"))
    )

    # Mule-like pass-through is low-volume, so a percentile count threshold does not fit here:
    # require a small fixed minimum count plus a high share (chosen from the behaviour distribution).
    threshold = MIN_PASS_THROUGH_COUNT - 1
    hits = daily.filter(
        (F.col("n_pass_through") >= MIN_PASS_THROUGH_COUNT) & (F.col("share") >= MIN_PASS_THROUGH_SHARE)
    )
    alerts = to_alerts(
        hits, run_id, rule_id, "account_id", "n_pass_through", threshold,
        "Passed on %d payments within 60 minutes at a similar amount on %s (threshold: more than %d)",
    )
    return alerts, {
        "min_count": MIN_PASS_THROUGH_COUNT, "min_share": MIN_PASS_THROUGH_SHARE,
        "window_minutes": PASS_THROUGH_MINUTES, "amount_tolerance": AMOUNT_TOLERANCE,
    }

MIN_FUNNEL_COUNTERPARTIES = 4
FUNNEL_RATIO_MIN = 0.5
FUNNEL_RATIO_MAX = 1.5


def r4_funnel_account(edges: DataFrame, run_id: str, rule_id: str):
    """Funnel account (gather-scatter): in one calendar day the account receives from at least
    MIN_FUNNEL_COUNTERPARTIES distinct senders AND pays at least as many distinct receivers, and the
    money paid out is between FUNNEL_RATIO_MIN and FUNNEL_RATIO_MAX of the money received (in USD).

    The money condition separates accounts that pass on what they collect from busy accounts whose
    inflows and outflows are unrelated. Values were chosen from the behaviour distribution, not labels,
    and are final: do not re-tune them on validation or test. Self-transfers are excluded.

    Evidence is every transaction the account made that day, so transaction-level precision is low
    by design.
    """
    e = edges.filter(~F.col("is_self_transfer")).withColumn("day", F.to_date("timestamp"))

    inflow = e.groupBy(F.col("dst_account_id").alias("account_id"), "day").agg(
        F.countDistinct("src_account_id").alias("n_senders"), F.sum("amount_usd").alias("usd_in"))
    outflow = e.groupBy(F.col("src_account_id").alias("account_id"), "day").agg(
        F.countDistinct("dst_account_id").alias("n_receivers"), F.sum("amount_usd").alias("usd_out"))

    flagged = (
        inflow.join(outflow, ["account_id", "day"])
        .filter((F.col("n_senders") >= MIN_FUNNEL_COUNTERPARTIES)
                & (F.col("n_receivers") >= MIN_FUNNEL_COUNTERPARTIES))
        .withColumn("out_in_ratio", F.col("usd_out") / F.col("usd_in"))
        .filter(F.col("out_in_ratio").between(FUNNEL_RATIO_MIN, FUNNEL_RATIO_MAX))
        .withColumn("n_counterparties", F.least("n_senders", "n_receivers"))
    )

    # Evidence: the account's incoming and outgoing transactions that day, collected only for flagged days
    keys = flagged.select("account_id", "day")
    evidence = (
        e.join(keys.withColumnRenamed("account_id", "dst_account_id"), ["dst_account_id", "day"])
        .select(F.col("dst_account_id").alias("account_id"), "day", "transaction_id")
        .unionByName(
            e.join(keys.withColumnRenamed("account_id", "src_account_id"), ["src_account_id", "day"])
            .select(F.col("src_account_id").alias("account_id"), "day", "transaction_id")
        )
        .groupBy("account_id", "day").agg(F.collect_set("transaction_id").alias("evidence_txn_ids"))
    )
    hits = flagged.join(evidence, ["account_id", "day"])

    alerts = to_alerts(
        hits, run_id, rule_id, "account_id", "n_counterparties", MIN_FUNNEL_COUNTERPARTIES - 1,
        "Received from and paid at least %d different accounts each on %s (threshold: more than %d)",
    )
    return alerts, {
        "min_counterparties": MIN_FUNNEL_COUNTERPARTIES,
        "out_in_ratio_min": FUNNEL_RATIO_MIN, "out_in_ratio_max": FUNNEL_RATIO_MAX,
    }

# Every rule in the current rule set. Adding a rule = one function + one line here.
RULES = {
    "R1_fan_out_new_receivers": r1_fan_out_new_receivers,
    "R2_fan_in_new_senders": r2_fan_in_new_senders,
    "R3_rapid_pass_through": r3_rapid_pass_through,
    "R4_funnel_account": r4_funnel_account,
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