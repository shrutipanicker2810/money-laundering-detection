import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from case_review.report import case_facts, check_report, draft_report, plain_report

FIRST = ["First payment from this sender to this receiver", "Paid by ACH"]
TXNS = pd.DataFrame({
    "transaction_id": [11, 12, 13], "timestamp": pd.to_datetime(["2022-09-06 10:00", "2022-09-06 11:00", "2022-09-07 12:30"]),
    "src_account_id": ["1_AA", "1_AA", "1_AA"], "dst_account_id": ["2_BB", "3_CC", "4_DD"], "amount_usd": [1000.0, 2500.5, 300.0],
    "payment_format": "ACH", "is_alert": [True, True, False], "reasons": [FIRST, FIRST, []]})
CASE = {"n_accounts": 4, "pattern": "FAN-OUT", "pattern_reason": "1_AA pays 3 accounts", "can_be": "FAN-OUT, SCATTER-GATHER"}
FACTS = case_facts(CASE, TXNS, "New receivers. Owner [F1] unclear!")
ID = {f["topic"]: f["id"] for f in FACTS}
PAY = {f["transaction_ids"][0]: f["id"] for f in FACTS if f["topic"] == "payment"}


def report(moved):
    return (f"Summary\nThe case has 3 payments between 4 accounts [{ID['overview']}]. The flow looks like a fan-out [{ID['pattern']}].\n"
            f"How the money moved\n{moved}\nWhy it was escalated\nThe reason given was new receivers [{ID['escalation']}].")


GOOD = f"On 06 Sep 2022 at 11:00, account 1_AA paid account 3_CC 2,500.50 USD [{PAY['12']}]."


def test_facts_are_linked_to_payments():
    assert all(f["transaction_ids"] for f in FACTS)
    assert next(f for f in FACTS if f["topic"] == "overview")["text"].startswith("The case has 3 payments between 4 accounts, 3,800.50 USD")
    assert "[" not in next(f for f in FACTS if f["topic"] == "escalation")["text"]


def test_good_and_code_written_reports_pass():
    assert check_report(report(GOOD), FACTS) == []
    assert check_report(report(GOOD.replace(f" [{PAY['12']}].", f". [{PAY['12']}]")), FACTS) == []     # citation after the full stop
    assert check_report(plain_report(FACTS), FACTS) == []


@pytest.mark.parametrize("sentence, problem", [
    ("Account 1_AA paid account 3_CC.", "no fact cited"),
    (f"Account 1_AA paid account 3_CC 2,600 USD [{PAY['12']}].", "number 2,600"),
    (f"Account 1_AA paid account 4_DD [{PAY['12']}].", "account 4_DD"),
    (f"Account 3_CC paid account 1_AA 2,500.50 USD [{PAY['12']}].", "no payment from 3_CC to 1_AA"),
    (f"Account 1_AA received 2,500.50 USD from account 3_CC [{PAY['12']}].", "no payment from 3_CC to 1_AA"),
    (f"Account 1_AA made five payments [{ID['overview']}].", "number 5"),
    (f"On 06 Oct 2022 account 1_AA paid 3_CC [{PAY['12']}].", "month Oct"),
    (f"This is money laundering by 1_AA [{PAY['12']}].", "states a conclusion"),
    ("Account 1_AA paid 3_CC [F99].", "F99"),
])
def test_unsupported_sentences_are_caught(sentence, problem):
    assert any(problem in p["problem"] for p in check_report(report(f"{GOOD} {sentence}"), FACTS))


def test_missing_parts_are_caught():
    problems = [p["problem"] for p in check_report(f"Summary\nThe case has 3 payments [{ID['overview']}].", FACTS)]
    assert 'section "Why it was escalated" is missing or empty' in problems
    assert "the escalation fact is never used" in problems


def test_failed_draft_is_sent_back_and_then_replaced():
    bad, seen = report("Account 1_AA paid 9_ZZ."), []
    answers = iter([bad, report(GOOD)])

    def ask(messages):
        seen.append(len(messages))
        return next(answers)
    fixed = draft_report(FACTS, ask)
    assert (fixed["written_by"], fixed["attempts"], seen) == ("AI model", 2, [2, 4]) and fixed["first_problems"]

    replaced = draft_report(FACTS, lambda messages: bad)
    assert replaced["written_by"] == "code" and replaced["attempts"] == 3 and "9_ZZ" not in replaced["report"]
    assert draft_report(FACTS, lambda messages: None)["written_by"] == "code"
