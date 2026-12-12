"""Deterministic tools the copilot calls for one case.

Each tool is scoped to the case's investigation time (as_of) and returns plain data with
transaction IDs. The LLM cannot change as_of or the lookback window; hops are capped; every
call is logged with exactly the transaction IDs it returned, for evidence validation.
Label-free, apart from past case outcomes in the archive (decision 6).
"""
from datetime import timedelta

import numpy as np
import pandas as pd
from pyspark.sql import functions as F

from aml.config import CONFIG
from aml.graph_tools import trace_funds
from aml.reconstruction import build_adjacency, component_before
from aml.retrieval import shape_from_transactions, shape_vectors

MAX_ROWS = 50
SCORE_THRESHOLD = 0.3
LOOKBACK_DAYS = 7
MAX_HOPS = 4
K = 5
TXN_COLS = ["transaction_id", "timestamp", "src_account_id", "dst_account_id", "amount_usd", "payment_format"]


def _pdf(df):
    """toPandas without Spark Connect metadata (pandas deep-copies it into every derived frame)."""
    p = df.toPandas()
    p.attrs = {}
    return p


def _records(pdf):
    """At most MAX_ROWS transactions as plain dicts, oldest first."""
    out = pdf.sort_values("timestamp").head(MAX_ROWS).copy()
    out["timestamp"] = out["timestamp"].astype(str)
    out["transaction_id"] = out["transaction_id"].astype(str)
    return out.to_dict("records")


def _ids(records):
    """The transaction IDs in a list of returned records."""
    return [r["transaction_id"] for r in records]


class CaseTools:
    def __init__(self, spark, case_id, delay_days=0):
        self.spark = spark
        self.case = spark.table(CONFIG.table(CONFIG.ml_schema, "cases")).filter(F.col("case_id") == case_id).first()
        if self.case is None:
            raise ValueError(f"Unknown case {case_id}")
        # Investigation time: end of the case's last alert day, plus an optional delay
        self.as_of = pd.Timestamp(self.case["last_day"]) + timedelta(days=1 + delay_days)
        self.edges = spark.table(CONFIG.table(CONFIG.gold_schema, "edges")).select(*TXN_COLS)
        self.calls = []
        self._evidence = None
        self._recon = None

    def _log(self, tool, args, transaction_ids):
        self.calls.append({"tool": tool, "args": args, "transaction_ids": sorted(set(map(str, transaction_ids)))})

    def _visible(self, df):
        start = self.as_of - timedelta(days=LOOKBACK_DAYS)
        return df.filter((F.col("timestamp") < F.lit(self.as_of)) & (F.col("timestamp") >= F.lit(start)))

    def evidence(self):
        if self._evidence is None:
            ids = [int(x) for x in self.case["evidence_txn_ids"]]
            self._evidence = _pdf(self.edges.filter(F.col("transaction_id").isin(ids)))
        return self._evidence

    def get_case(self):
        ev = self.evidence()
        records = _records(ev)
        result = {
            "case_id": self.case["case_id"], "account_id": self.case["account_id"],
            "first_day": str(self.case["first_day"]), "last_day": str(self.case["last_day"]),
            "investigation_time": str(self.as_of), "detectors": list(self.case["detectors"]),
            "rules": list(self.case["rule_ids"]), "n_evidence": len(ev), "evidence": records,
            "evidence_amount_usd": {"total": round(float(ev["amount_usd"].sum()), 2),
            "min": round(float(ev["amount_usd"].min()), 2),
            "max": round(float(ev["amount_usd"].max()), 2)},
        }
        self._log("get_case", {}, _ids(records))
        return result

    def reconstruct_case(self):
        ev = self.evidence()
        scores = self.spark.table(CONFIG.table(CONFIG.ml_schema, "transaction_scores")).select("transaction_id", "score")
        pool = _pdf(self._visible(scores.join(self.edges, "transaction_id")).filter(F.col("score") >= SCORE_THRESHOLD))
        seeds = set(ev["src_account_id"]) | set(ev["dst_account_id"])
        ids, truncated = component_before(seeds, build_adjacency(pool), self.as_of.value) if len(pool) else (set(), False)
        recon = pd.concat([ev[TXN_COLS], pool[pool["transaction_id"].isin(ids)][TXN_COLS]]).drop_duplicates("transaction_id")
        self._recon = recon
        records = _records(recon)
        result = {
            "n_transactions": len(recon), "n_added": len(recon) - len(ev), "truncated": truncated,
            "shape": {k: float(v) for k, v in shape_from_transactions(recon).items()},
            "amount_usd": {"total": round(float(recon["amount_usd"].sum()), 2),
            "min": round(float(recon["amount_usd"].min()), 2),
            "max": round(float(recon["amount_usd"].max()), 2)},
            "transactions": records,
        }
        self._log("reconstruct_case", {"score_threshold": SCORE_THRESHOLD}, _ids(records))
        return result

    def similar_cases(self):
        if self._recon is None:
            self.reconstruct_case()
        prefix = _pdf(self.spark.table(CONFIG.table(CONFIG.ml_schema, "case_archive_prefix")))
        prefix = prefix[prefix["available_at"] < self.as_of]
        x = shape_vectors(prefix)
        mu, sd = x.mean(axis=0), x.std(axis=0) + 1e-9
        q = (shape_vectors(shape_from_transactions(self._recon).to_frame().T) - mu) / sd
        dist = np.linalg.norm((x - mu) / sd - q, axis=1)
        full = _pdf(self.spark.table(CONFIG.table(CONFIG.ml_schema, "case_archive")).select("attempt_id", "shape_text"))
        text_of = dict(zip(full["attempt_id"], full["shape_text"]))
        seen, out = set(), []
        for i in np.argsort(dist):
            row = prefix.iloc[i]
            if row["attempt_id"] in seen:
                continue
            seen.add(row["attempt_id"])
            out.append({"archive_case_id": f"hist_{row['attempt_id']}", "pattern_type": row["pattern_type"],
                        "matched_snapshot": float(row["fraction"]), "distance": round(float(dist[i]), 3),
                        "past_case": text_of.get(row["attempt_id"], "")})
            if len(out) == K:
                break
        self._log("similar_cases", {"k": K}, [])
        return {"available_past_cases": int(prefix["attempt_id"].nunique()), "similar": out}

    def trace_funds(self, account_id, direction="forward", max_hops=3):
        if direction not in ("forward", "backward"):
            direction = "forward"
        max_hops = max(1, min(int(max_hops), MAX_HOPS))
        edges, truncated = trace_funds(self.edges, account_id, self.as_of.strftime("%Y-%m-%d %H:%M:%S"),
                                       direction=direction, max_hops=max_hops, lookback_days=LOOKBACK_DAYS)
        pdf = _pdf(edges.select(*TXN_COLS, "hop"))
        records = _records(pdf)
        result = {"account_id": account_id, "direction": direction, "max_hops": max_hops,
                  "n_transactions": len(pdf), "truncated": truncated,
                  "transactions_by_hop": pdf.groupby("hop").size().astype(int).to_dict(),
                  "transactions": records}
        self._log("trace_funds", {"account_id": account_id, "direction": direction, "max_hops": max_hops},
                  _ids(records))
        return result