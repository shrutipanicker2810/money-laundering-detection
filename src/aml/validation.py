"""Evidence validation for copilot reports (deterministic, rule-based).

Checks each sentence against the source it cites: [txn:ID] (the cited transactions), [case]
(get_case), [shape] (reconstruct_case) or hist_N (similar_cases). Cited IDs and accounts must
appear in tool results, numbers must appear in the cited source, and every sentence in the
factual sections (1-3) must cite a source. It cannot judge meaning; it flags what to check.
"""
import json
import re

CITE_GROUP = re.compile(r"\[([^\]]+)\]")
TXN_ID = re.compile(r"txn:\s*(-?\d+)")
SOURCE_TAG = re.compile(r"\[(case|shape)\]")
ACCOUNT = re.compile(r"\b[0-9A-Fa-f]{2,}_[0-9A-Fa-f]{6,}\b")
PAST_CASE = re.compile(r"\bhist_\d+\b")
NUMBER = re.compile(r"(?<![\w.\-])-?\d[\d,]*(?:\.\d+)?(?![\w.])")


def _numbers(text):
    vals = set()
    for tok in NUMBER.findall(text):
        try:
            vals.add(float(tok.replace(",", "")))
        except ValueError:
            pass
    return vals


def _nums(obj):
    return _numbers(json.dumps(obj, default=str)) if obj is not None else set()


def _supported(x, known):
    return any(abs(x - k) <= max(0.01, 0.005 * abs(k)) for k in known)


def _cited_ids(sentence):
    ids = []
    for group in CITE_GROUP.findall(sentence):
        ids += TXN_ID.findall(group)
    return ids


def _tool_results(messages):
    """Tool name -> list of parsed results (None when a result was truncated and is not valid JSON)."""
    names = {c["id"]: c["function"]["name"] for m in messages for c in (m.get("tool_calls") or [])}
    out = {}
    for m in messages:
        if m.get("role") == "tool":
            try:
                payload = json.loads(m["content"])
            except (TypeError, ValueError):
                payload = None
            out.setdefault(names.get(m.get("tool_call_id"), "unknown"), []).append(payload)
    return out


HEADING = re.compile(
    r"^\s*(?:#+\s*)?(?:\d\.\s*)?\**\s*(summary|money flow|candidate typolog(?:y|ies)|gaps(?: and next steps)?)\s*\**\s*:?\s*",
    re.IGNORECASE,
)


def _sentences(report):
    """(section number, sentence) pairs. Sections are recognized by name, whether written as
    '1. Summary:', '## Summary' or '**Summary**'."""
    out, section = [], 0
    for line in report.splitlines():
        m = HEADING.match(line)
        if m:
            name = m.group(1).lower()
            section = 1 if name.startswith("summary") else 2 if name.startswith("money") else \
                3 if name.startswith("candidate") else 4
            line = line[m.end():]
        for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line.strip()):
            if s:
                out.append((section, s))
    return out


def validate_report(report, calls, messages):
    shown_ids = {tid for c in calls for tid in c["transaction_ids"]}
    results = _tool_results(messages)
    tool_text = "\n".join(m["content"] for m in messages if m.get("role") == "tool" and m.get("content"))
    known_accounts = set(ACCOUNT.findall(tool_text))

    # Numbers available per source
    txn_numbers = {}
    for payloads in results.values():
        for p in payloads:
            if isinstance(p, dict):
                for key in ("evidence", "transactions"):
                    for t in p.get(key, []) or []:
                        txn_numbers[str(t.get("transaction_id"))] = _nums({"amount_usd": t.get("amount_usd")})
    case_numbers = set().union(*[_nums({k: v for k, v in p.items() if k != "evidence"})
                                 for p in results.get("get_case", []) if isinstance(p, dict)] or [set()])
    shape_numbers = set().union(*[_nums({k: v for k, v in p.items() if k != "transactions"})
                                  for p in results.get("reconstruct_case", []) if isinstance(p, dict)] or [set()])
    past_numbers = set().union(*[_nums(p) for p in results.get("similar_cases", []) if p is not None] or [set()])

    flags, factual = [], 0
    for section, s in _sentences(report):
        ids = _cited_ids(s)
        tags = set(SOURCE_TAG.findall(s))
        cites_past = bool(PAST_CASE.search(s))
        for tid in ids:
            if tid not in shown_ids:
                flags.append({"check": "cited ID not shown", "detail": tid, "sentence": s})
        for acc in ACCOUNT.findall(s):
            if acc not in known_accounts:
                flags.append({"check": "unknown account", "detail": acc, "sentence": s})
        if section not in (1, 2, 3):
            continue
        factual += 1
        if not (ids or tags or cites_past):
            flags.append({"check": "uncited sentence", "detail": "", "sentence": s})
            continue
        allowed = set()
        for tid in ids:
            allowed |= txn_numbers.get(tid, set())
        if "case" in tags:
            allowed |= case_numbers
        if "shape" in tags:
            allowed |= shape_numbers
        if cites_past:
            allowed |= past_numbers
        plain = PAST_CASE.sub("", ACCOUNT.sub("", CITE_GROUP.sub("", s)))
        for tok in NUMBER.findall(plain):
            x = float(tok.replace(",", ""))
            if x <= 10 and float(x).is_integer():
                continue  # small counts and list numbers: too ambiguous to check
            if not _supported(x, allowed):
                flags.append({"check": "number not in cited source", "detail": tok, "sentence": s})

    return {"flags": flags, "n_flags": len(flags), "factual_sentences": factual,
            "cited_ids": len({t for _, s in _sentences(report) for t in _cited_ids(s)}), "passed": not flags}