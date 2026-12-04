"""Deterministic graph tools over aml_gold.edges.

Label-free. Every result carries transaction IDs and account IDs, so any claim built on it
can be traced to records. Only transactions strictly before `as_of` are visible
(decision 2 in docs/decisions.md).
"""
from pyspark.sql import DataFrame, Window, functions as F


def visible_edges(edges: DataFrame, as_of: str) -> DataFrame:
    """Edges that existed before `as_of` (strictly earlier)."""
    return edges.filter(F.col("timestamp") < F.lit(as_of).cast("timestamp"))


def neighbourhood(edges: DataFrame, account_id: str, as_of: str, hops: int = 1,
                  direction: str = "both", max_frontier: int = 1000):
    """Edges within `hops` of `account_id`, using only transactions before `as_of`.

    direction: "out" (money sent), "in" (money received) or "both".
    max_frontier caps how many new accounts are expanded per hop, so very busy accounts
    cannot blow up the search; `truncated` reports whether the cap was hit.
    Returns (edges with a `hop` column, truncated).
    """
    if hops not in (1, 2, 3):
        raise ValueError("hops must be 1, 2 or 3")
    if direction not in ("out", "in", "both"):
        raise ValueError("direction must be 'out', 'in' or 'both'")

    spark = edges.sparkSession
    visible = visible_edges(edges, as_of)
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