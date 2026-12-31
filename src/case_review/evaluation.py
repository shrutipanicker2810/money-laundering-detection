"""Measure the queue and the pattern names against the labels. The only module here that uses labels."""
import numpy as np
import pandas as pd

from case_review.patterns import CAN_BE, NO_PATTERN


def label_cases(members, laundering_ids, scheme_of, pattern_of):
    """Per case: laundering transactions, its schemes, and the true pattern of the scheme with most transactions."""
    rows = []
    for case_id, ids in members.groupby("case_id")["transaction_id"]:
        counts = {}
        for t in ids:
            for a in scheme_of.get(t, ()):
                counts[a] = counts.get(a, 0) + 1
        main = min(counts, key=lambda a: (-counts[a], a)) if counts else None
        rows.append((case_id, sum(t in laundering_ids for t in ids), sorted(counts), pattern_of.get(main)))
    return pd.DataFrame(rows, columns=["case_id", "n_laundering", "schemes", "true_pattern"])


def queue_quality(cases, order, budgets):
    """What an investigator finds after reviewing the first k cases in a given order."""
    c = cases.iloc[order]
    total = c["n_laundering"].sum()
    rows = []
    for k in budgets:
        top = c.head(k)
        rows.append({"cases reviewed": k, "real cases": (top["n_laundering"] > 0).mean(),
                     "laundering transactions found": top["n_laundering"].sum() / total,
                     "schemes found": len({a for s in top["schemes"] for a in s})})
    return pd.DataFrame(rows)


def compare_orders(cases, budgets, seed=42, draws=500):
    """The queue's order against other orders and against random order (average of many draws)."""
    orders = {"priority (sum of scores)": np.argsort(-cases["priority"].to_numpy(), kind="stable"),
              "highest score": np.argsort(-cases["max_score"].to_numpy(), kind="stable"),
              "amount": np.argsort(-cases["amount_usd"].to_numpy(), kind="stable")}
    out = [queue_quality(cases, o, budgets).assign(order=name) for name, o in orders.items()]
    rng = np.random.default_rng(seed)
    random = pd.concat([queue_quality(cases, rng.permutation(len(cases)), budgets) for _ in range(draws)])
    out.append(random.groupby("cases reviewed").mean().reset_index().assign(order="random"))
    return pd.concat(out, ignore_index=True)[["order", "cases reviewed", "real cases", "laundering transactions found", "schemes found"]]


def pattern_quality(cases):
    """How often a pattern is named, and how often the true pattern is the name or one of the listed possibilities."""
    big = cases[cases["n_transactions"] >= 3]
    named = cases[cases["pattern"] != NO_PATTERN]
    allowed = [t in CAN_BE[p] for t, p in zip(named["true_pattern"], named["pattern"])]
    return {"cases": len(cases), "cases with 3+ transactions": len(big), "cases with a named pattern": len(named),
            "of cases with 3+ transactions, named": (big["pattern"] != NO_PATTERN).mean(),
            "name is exactly the true pattern": (named["true_pattern"] == named["pattern"]).mean(),
            "true pattern is among the listed possibilities": float(np.mean(allowed))}
