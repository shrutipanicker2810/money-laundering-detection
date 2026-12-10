"""Retrieve similar closed cases from aml_ml.case_archive (decision 6).

Point-in-time: only archive cases that ended before `as_of` are eligible. Similarity is the
cosine similarity between shape embeddings; the embedded descriptions exclude the pattern type.
"""
import pandas as pd
import numpy as np
from pyspark.sql import functions as F

ARCHIVE_COLUMNS = ["archive_case_id", "attempt_id", "pattern_type", "attempt_split", "start_ts", "end_ts",
                   "n_transactions", "n_accounts", "duration_hours", "max_receivers_per_sender",
                   "max_senders_per_receiver", "n_pass_through_accounts", "shape_text", "shape_embedding"]


def load_archive(spark, archive_table: str, as_of: str = None, splits: list = None):
    """Archive cases as pandas, optionally only those ended before `as_of` and in `splits`."""
    df = spark.table(archive_table).select(*ARCHIVE_COLUMNS)
    if as_of is not None:
        df = df.filter(F.col("end_ts") < F.lit(as_of).cast("timestamp"))
    if splits is not None:
        df = df.filter(F.col("attempt_split").isin(splits))
    return df.toPandas()


def similar_cases(query_embedding, archive_pdf, k: int = 5):
    """The k archive cases most similar to the query, with their cosine similarity."""
    if len(archive_pdf) == 0:
        return archive_pdf.drop(columns=["shape_embedding"]).assign(similarity=[])
    m = np.vstack(archive_pdf["shape_embedding"].values).astype(float)
    q = np.asarray(query_embedding, dtype=float)
    sims = (m @ q) / (np.linalg.norm(m, axis=1) * np.linalg.norm(q) + 1e-12)
    top = np.argsort(-sims)[:k]
    out = archive_pdf.iloc[top].drop(columns=["shape_embedding"]).copy()
    out["similarity"] = sims[top]
    return out.reset_index(drop=True)

SHAPE_COLUMNS = ["n_transactions", "n_accounts", "duration_hours", "max_receivers_per_sender",
                 "max_senders_per_receiver", "n_pass_through_accounts"]


def shape_vectors(pdf):
    """Numeric shape features per case: log counts and duration, plus two structural ratios."""
    d = pdf[SHAPE_COLUMNS].astype(float)
    x = pd.DataFrame({
        "log_txns": np.log1p(d["n_transactions"]),
        "log_accounts": np.log1p(d["n_accounts"]),
        "log_hours": np.log1p(d["duration_hours"].clip(lower=0)),
        "log_max_out": np.log1p(d["max_receivers_per_sender"]),
        "log_max_in": np.log1p(d["max_senders_per_receiver"]),
        "pass_through_share": d["n_pass_through_accounts"] / d["n_accounts"],
        "accounts_per_txn": d["n_accounts"] / d["n_transactions"],
    })
    return x.to_numpy(dtype=float)


def similar_cases_numeric(query_row, archive_pdf, mean, std, k: int = 5):
    """The k archive cases closest to the query in standardized shape features (Euclidean)."""
    q = (shape_vectors(query_row.to_frame().T) - mean) / std
    m = (shape_vectors(archive_pdf) - mean) / std
    dist = np.linalg.norm(m - q, axis=1)
    top = np.argsort(dist)[:k]
    out = archive_pdf.iloc[top].drop(columns=["shape_embedding"]).copy()
    out["distance"] = dist[top]
    return out.reset_index(drop=True)