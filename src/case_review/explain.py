"""Why detector v1 flagged a transaction, as facts an investigator can check. No AI-written text.

LightGBM splits each score into one contribution per feature, and the contributions add up to the score. Features that describe the
same fact are added together, and the largest positive facts are written out with the feature values.
"""
import numpy as np
import pandas as pd

TOP = 3

GROUPS = {
    "payment type": ["payment_format", "src_ach_out_share_7d", "dst_ach_in_share_7d", "src_same_format_share_7d",
                     "dst_same_format_share_7d"],
    "relationship": ["is_new_pair", "pair_prior_txns"],
    "receiver collecting": ["dst_n_in_24h", "dst_usd_in_24h", "dst_new_senders_24h", "dst_n_in_7d", "dst_ach_in_7d"],
    "sender paying out": ["src_n_out_24h", "src_usd_out_24h", "src_new_receivers_24h", "src_n_out_7d", "src_ach_out_7d"],
    "sender funded": ["src_n_in_24h", "src_usd_in_24h", "src_secs_since_last_in", "src_ach_in_7d", "src_ach_in_usd_7d",
                      "amount_vs_src_ach_in_7d"],
    "receiver paying out": ["dst_n_out_24h", "dst_usd_out_24h", "dst_ach_out_7d"],
    "circular or split flow": ["cyc2_7d", "cyc3_paths_7d", "sg_paths_7d"],
    "amount": ["amount_usd", "log_amount_usd", "is_round_amount", "amount_vs_src_avg_7d"],
    "currency": ["payment_currency", "receiving_currency", "is_cross_currency", "is_conversion_leg", "has_conversion_leg"],
    "bank or account": ["is_intra_bank", "is_self_transfer"],
    "timing": ["hour", "day_of_week", "src_secs_since_prev", "dst_secs_since_prev"],
}


def _count(n, thing):
    return f"{int(n):,} {thing}{'' if int(n) == 1 else 's'}"


def _ago(seconds):
    if pd.isna(seconds):
        return None
    return f"{seconds / 3600:.1f} hours" if seconds >= 3600 else f"{seconds / 60:.0f} minutes"


def fact(group, r):
    """The fact behind one group, from the transaction's own feature values r (a dict)."""
    if group == "payment type":
        share = r["dst_ach_in_share_7d"]
        extra = "" if pd.isna(share) or share < 0.5 else f"; {share:.0%} of the receiver's incoming payments in the previous 7 days were ACH"
        return f"Paid by {r['payment_format']}{extra}"
    if group == "relationship":
        n = r["pair_prior_txns"]
        return "First payment from this sender to this receiver" if r["is_new_pair"] else \
            f"{_count(n, 'earlier payment')} from this sender to this receiver"
    if group == "receiver collecting":
        return (f"The receiver got {_count(r['dst_n_in_7d'], 'payment')} in the previous 7 days, {int(r['dst_ach_in_7d']):,} by ACH, "
                f"and {_count(r['dst_new_senders_24h'], 'first-time sender')} in the previous 24 hours")
    if group == "sender paying out":
        return (f"The sender made {_count(r['src_n_out_7d'], 'payment')} in the previous 7 days, {int(r['src_ach_out_7d']):,} by ACH, "
                f"and paid {_count(r['src_new_receivers_24h'], 'new receiver')} in the previous 24 hours")
    if group == "sender funded":
        ago = _ago(r["src_secs_since_last_in"])
        if ago is None:
            return "The sender has no earlier incoming payment on record"
        return f"The sender last received money {ago} earlier; {r['src_usd_in_24h']:,.0f} USD came in during the previous 24 hours"
    if group == "receiver paying out":
        return (f"The receiver made {_count(r['dst_n_out_24h'], 'payment')} in the previous 24 hours, "
                f"{r['dst_usd_out_24h']:,.0f} USD in total")
    if group == "circular or split flow":
        found = [t for n, t in (
            (r["cyc2_7d"], f"the receiver already paid the sender {_count(r['cyc2_7d'], 'time')}"),
            (r["cyc3_paths_7d"], f"money already went from the receiver back to the sender through {_count(r['cyc3_paths_7d'], 'account')}"),
            (r["sg_paths_7d"], f"money already went from the sender to the receiver through {_count(r['sg_paths_7d'], 'other account')}"))
            if n > 0]
        return "In the previous 7 days, " + " and ".join(found) if found else "No circular or split flow in the previous 7 days"
    if group == "amount":
        ratio = r["amount_vs_src_avg_7d"]
        extra = "" if pd.isna(ratio) else f", {ratio:.1f} times the sender's average payment in the previous 7 days"
        return f"Amount of {r['amount_usd']:,.0f} USD{extra}"
    if group == "currency":
        return f"Paid in {r['payment_currency']}, received in {r['receiving_currency']}"
    if group == "bank or account":
        return "Sender and receiver are the same account" if r["is_self_transfer"] else \
            f"Sender and receiver are at {'the same bank' if r['is_intra_bank'] else 'different banks'}"
    ago = _ago(r["src_secs_since_prev"])
    return f"Made at {int(r['hour']):02d}:00-{int(r['hour']):02d}:59" + (f", {ago} after the sender's previous transaction" if ago else "")


def explain(features, contributions, columns, top=TOP):
    """The main reasons for each transaction.

    features: one row per transaction with the v1 feature columns. contributions: the matching output of
    predict(pred_contrib=True), whose last column is the base value. Returns (reasons, coverage): a list of sentences per
    transaction, and the share of all positive evidence those sentences stand for.
    """
    grouped_columns = [c for cols in GROUPS.values() for c in cols]
    if sorted(grouped_columns) != sorted(columns):
        raise ValueError("GROUPS does not match the model's features")
    position = {c: i for i, c in enumerate(columns)}
    names = list(GROUPS)
    totals = np.column_stack([contributions[:, [position[c] for c in GROUPS[g]]].sum(axis=1) for g in names])
    reasons, coverage = [], []
    for row, total in zip(features.to_dict("records"), totals):
        chosen = [i for i in np.argsort(-total, kind="stable")[:top] if total[i] > 0]
        reasons.append([fact(names[i], row) for i in chosen])
        positive = total[total > 0].sum()
        coverage.append(float(total[chosen].sum() / positive) if positive else 0.0)
    return reasons, coverage
