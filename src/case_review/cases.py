"""Build the review queue: one case per group of connected suspicious transactions. Label-free, plain pandas."""
import hashlib

import pandas as pd

from case_review import settings as S
from case_review.patterns import CAN_BE, name_pattern


def _groups(senders, receivers):
    """Group number of each sender: accounts joined by any payment are in the same group."""
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for s, d in zip(senders, receivers):
        a, b = find(s), find(d)
        if a != b:
            parent[max(a, b)] = min(a, b)
    return [find(s) for s in senders]


def build_queue(txns, review_time):
    """(cases, case transactions) as seen at review_time, highest priority first.

    txns: transaction_id, timestamp, src_account_id, dst_account_id, amount_usd, payment_format, score.
    The case ID comes from the case's earliest alert, so a case keeps its ID while it grows. If two cases turn out to be
    connected, the merged case keeps the ID of the older one.
    """
    review_time = pd.Timestamp(review_time)
    seen = txns[(txns["score"] >= S.LINK_THRESHOLD) & (txns["timestamp"] < review_time)
                & (txns["timestamp"] >= review_time - pd.Timedelta(days=S.LOOKBACK_DAYS))]
    seen = seen.sort_values(["timestamp", "transaction_id"]).reset_index(drop=True)
    seen["group"] = _groups(seen["src_account_id"], seen["dst_account_id"])
    seen["is_alert"] = seen["score"] >= S.ALERT_THRESHOLD

    cases, members = [], []
    for _, g in seen.groupby("group", sort=False):
        alerts = g[g["is_alert"]]
        if alerts.empty:
            continue
        case_id = hashlib.sha256(f"case|{alerts['transaction_id'].iloc[0]}".encode()).hexdigest()[:16]
        pattern, reason = name_pattern(zip(g["timestamp"], g["src_account_id"], g["dst_account_id"]))
        cases.append({
            "case_id": case_id, "review_time": review_time, "priority": float(g["score"].sum()),
            "max_score": float(g["score"].max()), "n_alerts": len(alerts), "n_transactions": len(g),
            "n_accounts": len(set(g["src_account_id"]) | set(g["dst_account_id"])),
            "amount_usd": float(g["amount_usd"].sum()), "first_ts": g["timestamp"].iloc[0], "last_ts": g["timestamp"].iloc[-1],
            "pattern": pattern, "pattern_reason": reason, "can_be": ", ".join(CAN_BE[pattern])})
        members.append(g.drop(columns="group").assign(case_id=case_id, review_time=review_time))
    if not cases:
        raise ValueError(f"No alerts before {review_time}")
    cases = pd.DataFrame(cases).sort_values(["priority", "case_id"], ascending=[False, True], ignore_index=True)
    cases.insert(2, "queue_position", range(1, len(cases) + 1))
    return cases, pd.concat(members, ignore_index=True)
