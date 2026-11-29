import re

RAW_COLUMNS = [
    "timestamp", "from_bank", "from_account", "to_bank", "to_account",
    "amount_received", "receiving_currency", "amount_paid",
    "payment_currency", "payment_format", "is_laundering",
]

PATTERN_COLUMNS = ["attempt_id", "pattern_type", "pattern_detail", "row_in_attempt"] + RAW_COLUMNS

BEGIN = re.compile(r"^BEGIN LAUNDERING ATTEMPT - ([A-Z\-]+)(?::\s*(.*))?$")
END = re.compile(r"^END LAUNDERING ATTEMPT - ([A-Z\-]+)$")


def parse_patterns(lines):
    # Each block starts with "BEGIN LAUNDERING ATTEMPT - <type>: <detail>", lists transactions
    # in the same column order as the transactions file, and ends with "END LAUNDERING ATTEMPT".
    # Returns one tuple per transaction in PATTERN_COLUMNS order; values stay strings.
    records = []
    attempt_id = -1
    current = None
    row_in_attempt = 0

    for line_no, line in enumerate(lines, start=1):
        line = line.strip()
        if not line:
            continue

        begin = BEGIN.match(line)
        if begin:
            if current is not None:
                raise ValueError(f"line {line_no}: BEGIN inside an open block")
            attempt_id += 1
            current = (begin.group(1), (begin.group(2) or "").strip())
            row_in_attempt = 0
            continue

        end = END.match(line)
        if end:
            if current is None or end.group(1) != current[0]:
                raise ValueError(f"line {line_no}: END does not match an open block")
            current = None
            continue

        if current is None:
            raise ValueError(f"line {line_no}: transaction outside a block")
        fields = line.split(",")
        if len(fields) != len(RAW_COLUMNS):
            raise ValueError(f"line {line_no}: expected {len(RAW_COLUMNS)} fields, got {len(fields)}")
        records.append((attempt_id, current[0], current[1], row_in_attempt, *fields))
        row_in_attempt += 1

    if current is not None:
        raise ValueError("file ends inside an open block")
    return records
