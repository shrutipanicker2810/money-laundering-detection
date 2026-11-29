import os, sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from aml.patterns import PATTERN_COLUMNS, parse_patterns

ROW_A = "2022/09/01 00:06,021174,800737690,012,80011F990,2848.96,Euro,2848.96,Euro,ACH,1"
ROW_B = "2022/09/01 04:33,021174,800737690,020,80020C5B0,8630.40,Euro,8630.40,Euro,ACH,1"
ROW_C = "2022/09/01 00:04,0119,811C597B0,0048309,811C599A0,34254.65,Saudi Riyal,34254.65,Saudi Riyal,ACH,1"

# Raw file sits next to the repo and is not committed
PATTERNS_FILE = os.path.join(os.path.dirname(__file__), "..", "..", "HI-Small_Patterns.txt")


def test_parse_blocks():
    lines = [
        "BEGIN LAUNDERING ATTEMPT - FAN-OUT:  Max 16-degree Fan-Out",
        ROW_A,
        ROW_B,
        "END LAUNDERING ATTEMPT - FAN-OUT",
        "",
        "BEGIN LAUNDERING ATTEMPT - STACK",
        ROW_C,
        "END LAUNDERING ATTEMPT - STACK",
    ]
    records = [dict(zip(PATTERN_COLUMNS, r)) for r in parse_patterns(lines)]

    assert len(records) == 3
    assert records[0]["attempt_id"] == 0
    assert records[0]["pattern_type"] == "FAN-OUT"
    assert records[0]["pattern_detail"] == "Max 16-degree Fan-Out"
    assert records[0]["from_bank"] == "021174"
    assert records[1]["row_in_attempt"] == 1
    assert records[2]["attempt_id"] == 1
    assert records[2]["pattern_detail"] == ""


@pytest.mark.parametrize("lines", [
    [ROW_A],
    ["BEGIN LAUNDERING ATTEMPT - CYCLE:  Max 3 hops", ROW_A],
    ["BEGIN LAUNDERING ATTEMPT - CYCLE", "BEGIN LAUNDERING ATTEMPT - CYCLE"],
    ["BEGIN LAUNDERING ATTEMPT - CYCLE", ROW_A, "END LAUNDERING ATTEMPT - STACK"],
    ["BEGIN LAUNDERING ATTEMPT - CYCLE", "a,b,c", "END LAUNDERING ATTEMPT - CYCLE"],
])
def test_parse_bad_files(lines):
    with pytest.raises(ValueError):
        parse_patterns(lines)


@pytest.mark.skipif(not os.path.exists(PATTERNS_FILE), reason="patterns file not found")
def test_parse_hi_small_file():
    with open(PATTERNS_FILE) as f:
        records = parse_patterns(f)

    assert len(records) == 3209
    assert len({r[0] for r in records}) == 370
    assert all(r[-1] == "1" for r in records)
