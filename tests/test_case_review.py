import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from case_review import evaluation as E
from case_review.cases import build_queue
from case_review.explain import GROUPS, explain
from case_review.patterns import CAN_BE, NO_PATTERN, name_pattern


def flow(*pairs):
    """Payments one minute apart, written as "AB" for A pays B."""
    return [(pd.Timestamp("2022-09-07") + pd.Timedelta(minutes=i), p[0], p[1]) for i, p in enumerate(pairs)]


@pytest.mark.parametrize("pairs, expected", [
    (["AB", "BC", "CA"], "CYCLE"),
    (["CA", "BC", "AB"], NO_PATTERN),                       # returns to the start, but not in time order
    (["AB", "AC", "AD"], "FAN-OUT"),
    (["BA", "CA", "DA"], "FAN-IN"),
    (["AB", "AC", "BD", "CD"], "SCATTER-GATHER"),
    (["AX", "BX", "XC", "XD"], "GATHER-SCATTER"),
    (["AB", "BC", "CD"], "CHAIN"),
    (["AB", "AC"], NO_PATTERN),                             # too little evidence
    (["AA", "AB", "AB", "AB"], NO_PATTERN),                 # one pair, repeated
])
def test_name_pattern(pairs, expected):
    name, reason = name_pattern(flow(*pairs))
    assert name == expected and reason and name in CAN_BE


def queue_input(rows):
    df = pd.DataFrame(rows, columns=["transaction_id", "timestamp", "src_account_id", "dst_account_id", "score"])
    return df.assign(timestamp=pd.to_datetime(df["timestamp"]), amount_usd=100.0, payment_format="ACH")


ROWS = [(1, "2022-09-06 14:00", "A", "B", 0.9), (2, "2022-09-06 15:00", "B", "C", 0.25), (3, "2022-09-06 16:00", "X", "Y", 0.5),
        (4, "2022-09-06 17:00", "P", "Q", 0.25), (5, "2022-09-07 10:00", "C", "D", 0.9), (6, "2022-09-06 18:00", "B", "E", 0.1)]


def test_queue_links_ranks_and_ignores_the_future():
    cases, members = build_queue(queue_input(ROWS), "2022-09-07")
    assert cases["n_transactions"].tolist() == [2, 1]       # A-B-C is joined; P-Q has no alert; 5 is later; 6 scores too low
    assert cases["priority"].is_monotonic_decreasing
    assert sorted(members["transaction_id"]) == [1, 2, 3]


def test_case_keeps_its_id_while_it_grows():
    early, _ = build_queue(queue_input(ROWS), "2022-09-07")
    late, _ = build_queue(queue_input(ROWS), "2022-09-08")
    assert early["case_id"].iloc[0] == late["case_id"].iloc[0]
    assert late["n_transactions"].iloc[0] == 3


def test_explain_adds_up_related_features():
    columns = [c for cols in GROUPS.values() for c in cols]
    row = {c: 0 for c in columns} | {"is_new_pair": 1, "payment_format": "ACH", "dst_ach_in_share_7d": 0.75, "amount_usd": 1234.5,
                                     "amount_vs_src_avg_7d": np.nan}
    contributions = np.zeros((1, len(columns) + 1))
    contributions[0, columns.index("is_new_pair")] = 1.0
    contributions[0, columns.index("dst_ach_in_share_7d")] = 2.0
    contributions[0, columns.index("payment_format")] = 1.0
    contributions[0, columns.index("hour")] = -5.0
    contributions[0, -1] = 9.0                              # the base value is not a reason
    reasons, coverage = explain(pd.DataFrame([row]), contributions, columns)
    assert reasons[0] == ["Paid by ACH; 75% of the receiver's incoming payments in the previous 7 days were ACH",
                          "First payment from this sender to this receiver"]
    assert coverage == [1.0]
    with pytest.raises(ValueError):
        explain(pd.DataFrame([row]), contributions, columns[1:])


def test_every_group_can_be_written():
    from case_review.explain import fact
    row = {c: 1 for cols in GROUPS.values() for c in cols}
    empty = row | {c: np.nan for c in ("src_secs_since_last_in", "src_secs_since_prev", "amount_vs_src_avg_7d", "dst_ach_in_share_7d")}
    assert all("nan" not in fact(g, r) for g in GROUPS for r in (row, empty))


def test_evaluation():
    members = pd.DataFrame({"case_id": ["a", "a", "b", "c"], "transaction_id": [1, 2, 3, 4]})
    labels = E.label_cases(members, {1, 2, 4}, {1: {"s1"}, 2: {"s2"}}, {"s1": "CYCLE", "s2": "STACK"})
    assert labels["n_laundering"].tolist() == [2, 0, 1] and labels["true_pattern"].iloc[0] == "CYCLE"
    found = E.queue_quality(labels, [0, 1, 2], [1, 3])
    assert found["laundering transactions found"].round(3).tolist() == [0.667, 1.0] and found["schemes found"].tolist() == [2, 2]
