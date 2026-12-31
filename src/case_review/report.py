"""Draft a report for an escalated case. Code collects the facts, an AI model words them, code checks every sentence.

1. case_facts: numbered facts computed from the case, each with the payments behind it.
2. draft_report: the model writes three sections from those facts only and cites a fact in every sentence.
3. check_report: each account, number and date in a sentence must be in the facts it cites. Failed sentences go back to the model.
4. If the draft still fails, plain_report is used instead: the same facts as sentences, written by code.

The check also catches payer and receiver swapped in the usual wordings. It cannot judge meaning in general, so an investigator must
sign off every report.
"""
import re
from collections import Counter

import pandas as pd

from case_review.patterns import NO_PATTERN

RULES_VERSION = 3       # raise when the prompt or the check changes; printed when a notebook connects to the model
MAX_PAYMENTS = 40       # payments given to the model one by one, largest first
MAX_ACCOUNTS = 4        # busiest accounts described
ATTEMPTS = 3

SECTIONS = ["Summary", "How the money moved", "Why it was escalated"]
NOT_KNOWN = """What is not known
- Who owns the accounts and what the payments were for. The data holds only account numbers.
- What happened after the review time.
- Whether the payments are laundering. That is for the investigator and any later inquiry to decide."""

PROMPT = """You write the draft of a suspicious activity report for a bank investigator, who will check and sign it.

You get numbered facts. Rules:
- Use only these facts. Do not add, guess or calculate anything.
- End every sentence with the facts it uses in square brackets, such as [F1] or [F2, F5].
- Cite every fact you take an account or a number from. If a sentence uses three facts, cite all three.
- Copy accounts, amounts, dates and counts exactly as written in the facts. Do not round.
- Keep who pays and who receives exactly as in the facts.
- When you mention a payment that was not flagged by the detector, say so in the same sentence.
- Say how many payments the detector did not flag and their total, if there are any.
- Signals are some of the detector's main reasons, not the only ones. Write "one of the main reasons", not "because".
- The escalation reason is the investigator's view. Name the investigator in the sentence that gives it.
- Never say or imply that anyone is guilty or that this is a crime. Say what was seen.
- Plain, short sentences. No bullet points. Do not list every payment: describe the flow and name the most important ones.

Write exactly these three sections, each heading on its own line, and nothing else:
Summary
(the size of the case, whether the money flow matches a pattern, how many payments were flagged and not flagged)
How the money moved
(the busiest accounts, then the most important payments)
Why it was escalated
(the investigator's reason, then the detector's main reasons)
Do not copy the notes in round brackets."""


def _when(t):
    return f"{pd.Timestamp(t):%d %b %Y at %H:%M}"


def _n(n, thing):
    return f"{n} {thing}{'' if n == 1 else 's'}"


def _usd(x):
    return f"{x:,.2f} USD"


def case_facts(case, txns, escalation_reason):
    """Numbered facts of one case: a list of {id, topic, text, transaction_ids}.

    case: one row of the cases table (dict). txns: its rows of case_transactions.
    """
    txns = txns.sort_values(["timestamp", "transaction_id"])
    ids = [str(t) for t in txns["transaction_id"]]
    facts = []

    def add(topic, text, transaction_ids):
        facts.append({"id": f"F{len(facts) + 1}", "topic": topic, "text": text, "transaction_ids": list(transaction_ids)})

    add("overview", f"The case has {_n(len(txns), 'payment')} between {_n(int(case['n_accounts']), 'account')}, "
                    f"{_usd(txns['amount_usd'].sum())} in total, from {_when(txns['timestamp'].iloc[0])} "
                    f"to {_when(txns['timestamp'].iloc[-1])}.", ids)
    flagged = txns[txns["is_alert"]]
    add("detector", f"The detector flagged {len(flagged)} of the {_n(len(txns), 'payment')}.", flagged["transaction_id"].astype(str))
    other = txns[~txns["is_alert"].astype(bool)]
    if len(other):
        add("unflagged", f"The detector did not flag {_n(len(other), 'payment')} of the case, {_usd(other['amount_usd'].sum())} in total, "
                         "included because of the link to flagged payments.", other["transaction_id"].astype(str))
    if case["pattern"] == NO_PATTERN:
        add("pattern", "The money flow does not match a known pattern.", ids)
    else:
        others = [p.lower() for p in case["can_be"].split(", ") if p and p != case["pattern"]]
        add("pattern", f"The money flow looks like a {case['pattern'].lower()}: {case['pattern_reason']}.", ids)
        if others:
            add("pattern note", f"This shape can also be part of a larger {' or '.join(others)}.", ids)

    sent, received = txns.groupby("src_account_id"), txns.groupby("dst_account_id")
    activity = Counter(txns["src_account_id"]) + Counter(txns["dst_account_id"])
    for account, count in sorted(activity.items(), key=lambda a: (-a[1], a[0]))[:MAX_ACCOUNTS]:
        if count < 2:
            continue
        parts, used = [], []
        for groups, other, words in ((sent, "dst_account_id", ("made", "to")), (received, "src_account_id", ("received", "from"))):
            if account in groups.groups:
                g = groups.get_group(account)
                parts.append(f"{words[0]} {_n(len(g), 'payment')} {words[1]} {_n(g[other].nunique(), 'account')}, "
                             f"{_usd(g['amount_usd'].sum())} in total")
                used += [str(t) for t in g["transaction_id"]]
        add("account", f"Within this case, account {account} {' and '.join(parts)}.", sorted(set(used)))

    seen = {}
    for t, reasons in zip(flagged["transaction_id"], flagged["reasons"]):
        for r in reasons:
            key = {"First payment from this sender to this receiver": "the first payment between the two accounts"}.get(
                r, "paid by ACH" if r.startswith("Paid by ACH") else None)
            if key:
                seen.setdefault(key, []).append(str(t))
    for text, which in seen.items():
        add("signal", f"{len(which)} of the {_n(len(flagged), 'flagged payment')} {'was' if len(which) == 1 else 'were'} {text}, "
                      "which is one of the main reasons the detector flagged them.", which)
    # One sentence without brackets, so that it cannot be confused with the report's own sentences and citations
    reason = re.sub(r"[.!?]\s+", "; ", " ".join(re.sub(r"[\[\]]", "", escalation_reason).split())).rstrip(".!?; ")
    add("escalation", f"The investigator escalated the case and gave this reason: {reason}.", ids)

    biggest = set(txns.nlargest(MAX_PAYMENTS, "amount_usd")["transaction_id"])
    for p in txns[txns["transaction_id"].isin(biggest)].itertuples():
        add("payment", f"On {_when(p.timestamp)}, account {p.src_account_id} paid account {p.dst_account_id} {_usd(p.amount_usd)} "
                       f"by {p.payment_format} (payment {p.transaction_id}{'' if p.is_alert else ', not flagged by the detector'}).", [str(p.transaction_id)])
    return facts


REQUIRED = {"overview", "pattern", "escalation", "unflagged"}     # those the case has
NOT_FLAGGED = re.compile(r"not (?:been )?flag|unflagged|n't flag", re.IGNORECASE)
CITATION = re.compile(r"\[([^\]]*)\]")
ACCOUNT = re.compile(r"\b[0-9A-Za-z]+_[0-9A-Za-z]+\b")
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
WORDS = {w: i for i, w in enumerate("two three four five six seven eight nine ten eleven twelve".split(), start=2)}
MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
PAID = re.compile(rf"({ACCOUNT.pattern})\s+(?:paid|pays|sent|sends|transferred|transfers)\b.*?({ACCOUNT.pattern})")
RECEIVED = re.compile(rf"({ACCOUNT.pattern})\s+(?:received|receives|got)\b.*?\bfrom\b.*?({ACCOUNT.pattern})")
CONCLUSION = re.compile(r"launder|crim(?:e|inal)|guilt|illicit|illegal|unlawful|fraud|terror|proceeds of|scheme", re.IGNORECASE)


def _numbers(text):
    text = ACCOUNT.sub(" ", text)
    found = {float(n.replace(",", "")) for n in NUMBER.findall(text)}
    return found | {float(WORDS[w]) for w in re.findall(r"[a-z]+", text.lower()) if w in WORDS}


def _months(text):
    return {m[:3].title() for m in re.findall(rf"\b(?:{MONTHS})[a-z]*\b", text)}


def _payer_pairs(text):
    """(payer, receiver) pairs stated in a text, for the plain wordings "A paid B" and "B received ... from A"."""
    return set(PAID.findall(text)) | {(a, b) for b, a in RECEIVED.findall(text)}


def sentences(report):
    """(section, sentence) pairs. Citations written after the full stop belong to the sentence before it."""
    out, section = [], None
    for line in report.splitlines():
        line = line.strip()
        heading = re.sub(r"^[#*\d.\s]+|[*:\s]+$", "", line).lower()
        known = [s for s in SECTIONS if s.lower() == heading]
        if known:
            section = known[0]
            continue
        line = re.sub(r"([.!?])\s*((?:\[[^\]]*\]\s*)+)", lambda m: f" {m.group(2).strip()}{m.group(1)} ", line)
        out += [(section, s.strip()) for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9*-])", line) if s.strip()]
    return out


def check_report(report, facts):
    """Problems found, as a list of {problem, sentence}. An empty list means every sentence is backed by the facts it cites."""
    by_id = {f["id"]: f for f in facts}
    pairs = {p for f in facts if f["topic"] == "payment" for p in _payer_pairs(f["text"])}
    problems, cited_topics, filled = [], set(), set()

    def flag(problem, sentence=""):
        problems.append({"problem": problem, "sentence": sentence})

    for section, s in sentences(report):
        if section is None:
            flag("text outside the three sections", s)
            continue
        filled.add(section)
        ids = [i.strip() for group in CITATION.findall(s) for i in re.split(r"[,;]", group) if i.strip()]
        unknown = [i for i in ids if i not in by_id]
        if unknown:
            flag(f"cites {', '.join(unknown)}, which is not a fact", s)
        cited = [by_id[i] for i in ids if i in by_id]
        if not cited:
            flag("no fact cited", s)
            continue
        cited_topics |= {f["topic"] for f in cited}
        source, claim = " ".join(f["text"] for f in cited), CITATION.sub("", s)
        if any(f["topic"] == "payment" and NOT_FLAGGED.search(f["text"]) for f in cited) and not NOT_FLAGGED.search(claim):
            flag("describes a payment without saying that the detector did not flag it", s)
        if any(f["topic"] == "signal" for f in cited) and re.search(r"\b(?:because|due to)\b", claim, re.IGNORECASE) \
                and not re.search(r"main reason|partly|in part", claim, re.IGNORECASE):
            flag("gives a signal as the full cause, but it is only one of the main reasons", s)
        if any(f["topic"] == "escalation" for f in cited) and "investigator" not in claim.lower():
            flag("gives the escalation reason without naming the investigator", s)
        for a in sorted(set(ACCOUNT.findall(claim)) - set(ACCOUNT.findall(source))):
            flag(f"account {a} is not in the cited facts", s)
        for payer, receiver in sorted(_payer_pairs(claim) - pairs - _payer_pairs(source)):
            flag(f"no payment from {payer} to {receiver} in the facts", s)
        for n in sorted(_numbers(claim) - _numbers(source)):
            flag(f"number {n:,.10g} is not in the cited facts", s)
        for m in sorted(_months(claim) - _months(source)):
            flag(f"month {m} is not in the cited facts", s)
        for w in sorted({w.lower() for w in CONCLUSION.findall(claim)} - {w.lower() for w in CONCLUSION.findall(source)}):
            flag(f'states a conclusion ("{w}")', s)
    for s in SECTIONS:
        if s not in filled:
            flag(f'section "{s}" is missing or empty')
    for topic in sorted((REQUIRED & {f["topic"] for f in facts}) - cited_topics):
        flag(f"the {topic} fact is never used")
    return problems


def plain_report(facts):
    """The same facts as a report, written by code."""
    by_topic = lambda *topics: " ".join(f"{f['text'][:-1]} [{f['id']}]." for f in facts if f["topic"] in topics)
    payments = sorted((f for f in facts if f["topic"] == "payment"), key=lambda f: int(f["id"][1:]))
    first_last = payments if len(payments) <= 6 else payments[:3] + payments[-3:]
    moved = " ".join(f"{f['text'][:-1]} [{f['id']}]." for f in first_last)
    return "\n".join([SECTIONS[0], by_topic("overview", "pattern", "pattern note"), "", SECTIONS[1], f"{by_topic('account')} {moved}".strip(), "",
                      SECTIONS[2], by_topic("escalation", "detector", "unflagged", "signal")])


def databricks_model(model):
    """A function messages -> text, using a Databricks model endpoint."""
    import mlflow.deployments
    print(f"Report rules version {RULES_VERSION}")
    client = mlflow.deployments.get_deploy_client("databricks")
    return lambda messages: client.predict(endpoint=model, inputs={
        "messages": messages, "max_tokens": 1500, "temperature": 0})["choices"][0]["message"]["content"]


def draft_report(facts, ask, attempts=ATTEMPTS):
    """Ask the model for a report and send failed sentences back. The text returned always passes check_report.

    Returns {report, written_by, attempts, first_problems, last_problems, last_draft}.
    """
    messages = [{"role": "system", "content": PROMPT},
                {"role": "user", "content": "Facts:\n" + "\n".join(f"{f['id']}: {f['text']}" for f in facts)}]
    history = []
    for attempt in range(1, attempts + 1):
        draft = (ask(messages) or "").strip()
        problems = check_report(draft, facts)
        history.append(problems)
        if not problems:
            break
        listed = "\n".join(f"- {p['problem']}" + (f": {p['sentence']}" if p["sentence"] else "") for p in problems)
        messages += [{"role": "assistant", "content": draft or "(empty)"},
                     {"role": "user", "content": f"Some sentences failed the check:\n{listed}\n\nWrite the whole report again with these "
                                                 "fixed. Remove a claim if no fact supports it."}]
    ok = not history[-1]
    text = re.sub(r"(?m)^#+\s*", "", draft) if ok else plain_report(facts)
    return {"report": f"{text}\n\n{NOT_KNOWN}", "written_by": "AI model" if ok else "code", "attempts": attempt,
            "first_problems": history[0], "last_problems": history[-1], "last_draft": draft}
