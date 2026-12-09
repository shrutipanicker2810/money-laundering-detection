"""Deterministic graph tools over aml_gold.edges.

Label-free. Every result carries transaction IDs and account IDs, so any claim built on it
can be traced to records. Only transactions strictly before `as_of` are visible
(decision 2 in docs/decisions.md).
"""
from datetime import datetime, timedelta

from pyspark.sql import DataFrame, Window, functions as F


def _window_start(as_of: str, lookback_days: int) -> datetime:
    """Start of the lookback window: lookback_days before as_of."""
    return datetime.fromisoformat(as_of) - timedelta(days=lookback_days)


def visible_edges(edges: DataFrame, as_of: str, lookback_days: int = None) -> DataFrame:
    """Edges strictly before `as_of`, optionally only within the last `lookback_days`."""
    out = edges.filter(F.col("timestamp") < F.lit(as_of).cast("timestamp"))
    if lookback_days is not None:
        start = _window_start(as_of, lookback_days).strftime("%Y-%m-%d %H:%M:%S")
        out = out.filter(F.col("timestamp") >= F.lit(start).cast("timestamp"))
    return out


def neighbourhood(edges: DataFrame, account_id: str, as_of: str, hops: int = 1,
                  direction: str = "both", lookback_days: int = None, max_frontier: int = 1000):
    """Edges within `hops` of `account_id`, using only transactions before `as_of`.

    direction: "out" (money sent), "in" (money received) or "both".
    lookback_days, if given, limits the search to that many days before `as_of`.
    max_frontier caps how many new accounts are expanded per hop, so very busy accounts
    cannot blow up the search; `truncated` reports whether the cap was hit.
    Returns (edges with a `hop` column, truncated).
    """
    if hops not in (1, 2, 3):
        raise ValueError("hops must be 1, 2 or 3")
    if direction not in ("out", "in", "both"):
        raise ValueError("direction must be 'out', 'in' or 'both'")

    spark = edges.sparkSession
    visible = visible_edges(edges, as_of, lookback_days)
    frontier, visited, parts, truncated = {account_id}, {account_id}, [], False

    for hop in range(1, hops + 1):
        f = spark.createDataFrame([(a,) for a in sorted(frontier)], "account_id string")
        found = []
        if direction in ("out", "both"):
            found.append(visible.join(f.withColumnRenamed("account_id", "src_account_id"), "src_account_id", "left_semi"))
        if direction in ("in", "both"):
            found.append(visible.join(f.withColumnRenamed("account_id", "dst_account_id"), "dst_account_id", "left_semi"))
        hop_edges = found[0] if len(found) == 1 else found[0].unionByName(found[1])
        hop_edges = hop_edges.dropDuplicates(["transaction_id"]).withColumn("hop", F.lit(hop))
        parts.append(hop_edges)

        touched = {
            r["account_id"]
            for r in hop_edges.select(F.col("src_account_id").alias("account_id"))
            .union(hop_edges.select(F.col("dst_account_id").alias("account_id")))
            .distinct().collect()
        }
        new_accounts = sorted(touched - visited)
        if len(new_accounts) > max_frontier:
            truncated = True
            new_accounts = new_accounts[:max_frontier]
        visited |= set(new_accounts)
        frontier = set(new_accounts)
        if not frontier:
            break

    result = parts[0]
    for p in parts[1:]:
        result = result.unionByName(p)

    # An edge can be reached at several hops; keep the smallest
    first_hop = Window.partitionBy("transaction_id").orderBy("hop")
    result = result.withColumn("_rank", F.row_number().over(first_hop)).filter("_rank = 1").drop("_rank")
    return result, truncated


def trace_funds(edges: DataFrame, account_id: str, as_of: str, direction: str = "forward",
                max_hops: int = 3, lookback_days: int = 7, max_frontier: int = 1000):
    """Follow money from (forward) or into (backward) `account_id`, hop by hop in time order.

    Forward: hop 1 is the account's outgoing payments in the window; each later hop follows a
    receiver's outgoing payments made strictly after the money first reached it.
    Backward: hop 1 is the account's incoming payments; each later hop follows a sender's
    incoming payments made strictly before it paid on.
    Uses only transactions in [as_of - lookback_days, as_of); self-transfers are excluded.
    Each account is expanded once; max_frontier caps accounts per hop.
    Returns (edges with a `hop` column, truncated).
    """
    if direction not in ("forward", "backward"):
        raise ValueError("direction must be 'forward' or 'backward'")
    if not 1 <= max_hops <= 12:
        raise ValueError("max_hops must be between 1 and 12")

    spark = edges.sparkSession
    visible = visible_edges(edges, as_of, lookback_days).filter(~F.col("is_self_transfer"))

    if direction == "forward":
        here, there, pick_bound, later = "src_account_id", "dst_account_id", F.min, True
        first_bound = _window_start(as_of, lookback_days) - timedelta(seconds=1)
    else:
        here, there, pick_bound, later = "dst_account_id", "src_account_id", F.max, False
        first_bound = datetime.fromisoformat(as_of)

    frontier, visited, parts, truncated = [(account_id, first_bound)], {account_id}, [], False

    for hop in range(1, max_hops + 1):
        f = spark.createDataFrame(frontier, "account_id string, bound timestamp").withColumnRenamed("account_id", here)
        in_order = F.col("timestamp") > F.col("bound") if later else F.col("timestamp") < F.col("bound")
        hop_edges = visible.join(f, here).filter(in_order).drop("bound").withColumn("hop", F.lit(hop))
        parts.append(hop_edges)

        # Next frontier: each newly reached account, with the time money first reached it
        # (forward) or last left it (backward)
        reached = hop_edges.groupBy(F.col(there).alias("account_id")).agg(pick_bound("timestamp").alias("bound")).collect()
        nxt = [(r["account_id"], r["bound"]) for r in reached if r["account_id"] not in visited]
        if len(nxt) > max_frontier:
            truncated = True
            nxt = sorted(nxt, key=lambda x: x[1], reverse=not later)[:max_frontier]
        visited |= {a for a, _ in nxt}
        frontier = nxt
        if not frontier:
            break

    result = parts[0]
    for p in parts[1:]:
        result = result.unionByName(p)
    return result, truncated

def find_cycles(edges: DataFrame, account_id: str, as_of: str, max_hops: int = 6,
                lookback_days: int = 7, max_frontier: int = 1000, max_cycles: int = 20):
    """Money that leaves `account_id` and returns to it through other accounts, in time order.

    Builds on a forward trace: a cycle closes when a payment at hop 2 or later goes back into
    `account_id`. Each cycle is reconstructed by walking back hop by hop through the earliest
    payment into each account. Returns (cycles, truncated); each cycle is a list of edge dicts
    (hop, timestamp, src_account_id, dst_account_id, amount_usd, transaction_id), first hop first.
    """
    traced, truncated = trace_funds(edges, account_id, as_of, "forward", max_hops, lookback_days, max_frontier)
    rows = [
        r.asDict()
        for r in traced.select("hop", "timestamp", "src_account_id", "dst_account_id",
                               "amount_usd", "transaction_id").collect()
    ]

    # Index edges by (hop, receiving account) for walking back
    into = {}
    for r in rows:
        into.setdefault((r["hop"], r["dst_account_id"]), []).append(r)

    closing = sorted(
        (r for r in rows if r["dst_account_id"] == account_id and r["hop"] >= 2),
        key=lambda r: r["timestamp"],
    )

    cycles = []
    for c in closing[:max_cycles]:
        path, node, t = [c], c["src_account_id"], c["timestamp"]
        for h in range(c["hop"] - 1, 0, -1):
            candidates = [e for e in into.get((h, node), []) if e["timestamp"] < t]
            if not candidates:
                path = None
                break
            e = max(candidates, key=lambda e: e["timestamp"])
            path.append(e)
            node, t = e["src_account_id"], e["timestamp"]
        if path and node == account_id:
            cycles.append(list(reversed(path)))
    return cycles, truncated