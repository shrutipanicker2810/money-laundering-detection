# Case review

A review system for investigators, built on detector v1. It is separate from the earlier cases, triage queue, copilot and app: it
reads existing tables, writes only to its own two schemas, and no existing code was changed. An AI model is used for one thing only: to
word the report of a case that an investigator has escalated.

For every case the investigator sees, in this order:
1. why it was flagged, as facts that can be checked against the payments,
2. the likely pattern, or "no clear pattern",
3. the money flow and a timeline of the whole group of connected payments,
4. a form to escalate or close the case, with a reason that is kept for audit,
5. for an escalated case, a drafted report to edit and sign off.

## What is where

| Part | Location |
| --- | --- |
| Code | `src/case_review/` |
| Notebooks | `notebooks/10_case_review/` |
| App | `apps/case_review/` |
| Tests | `tests/test_case_review.py`, `tests/test_case_review_report.py` |
| Queue, payments, reasons, decisions, reports, sign-offs | schema `aml_case_review` (never holds labels) |
| Results | schema `aml_case_review_eval` |

## Run order

| Notebook | What it does |
| --- | --- |
| `01_explain_alerts` | Rebuilds v1, checks it against the stored scores, writes the reasons |
| `02_build_queue` | Builds the queue and names the patterns |
| `03_evaluate_queue` | Compares the queue with the labels |
| `04_draft_reports` | Drafts a report for every escalated case that has none. Run it after decisions are made, or on a schedule |
| `05_evaluate_reports` | Measures how often the AI model's text passes the check, on 20 cases. Independent of the decisions |

`03_gold/05_transaction_habit_features` and `07_models/05_lgbm_v1` must have been run before.
`02_build_queue` can be run again at any time. It replaces the queue but never the recorded decisions.

The app needs a SQL warehouse as its `sql-warehouse` resource. Its service principal needs `USE CATALOG` on `workspace`, `USE SCHEMA`
and `SELECT` on `aml_case_review`, and `MODIFY` on `aml_case_review.decisions` and `aml_case_review.report_signoffs`.
Run `04_draft_reports` once before giving the last permission, because it creates that table.

## How it works

**Cases.** A payment that v1 scores at 0.3618 or more is an alert. Payments scored 0.2 or more that share an account, directly or
through other such payments, form one group. Every group with at least one alert is a case. The queue is built for three moments
(Sep 7 00:00, Sep 8 00:00 and Sep 8 16:12), each using only earlier payments. A case keeps its ID while it grows. If two cases turn
out to be connected, the merged case keeps the ID of the older one. A decided case comes back when it has new payments.

**Order.** Cases are ordered by the sum of their payments' scores, so a case with many strongly suspicious payments comes first.

**Reasons.** The model's score is split exactly into one contribution per feature. Features that describe the same fact are added
together, and the three facts that raised the score most are written out with the payment's own values.

**Patterns.** Fixed rules on the shape of the money flow. A name needs at least three linked pairs of accounts and must explain at
least 60% of them; a chain must explain all. Otherwise the case says "no clear pattern". A scheme is often still running when it is
reviewed, so the app also lists what the shape may turn into: a fan-out can be the first half of a scatter-gather.

**Reports.** Code first collects the case's facts, numbers them and links each to its payments. The AI model (`REPORT_MODEL` in
`settings.py`) gets only these facts, no tools and no other data, and must cite a fact in every sentence. Code then checks each sentence:
- every account, number and month must be in the facts it cites,
- who paid whom must match a payment, in the usual wordings,
- it must not state a conclusion, such as calling something laundering or a crime.

Failed sentences go back to the model, for at most three tries. If the draft still fails, a report written by code from the same facts is
used instead. The part "What is not known" is always written by code. An investigator can edit the report, and it counts only after
sign-off. The signed text, the name and the time are kept, and so is the original draft. Escalated cases are shown in the app when "Also
show closed and escalated cases" is ticked.

## Results on the validation period

Measured on Databricks with `03_evaluate_queue`. A local run on the same data gave nearly the same numbers.

| Queue as of | Sep 7 00:00 | Sep 8 00:00 | Sep 8 16:12 |
| --- | --- | --- | --- |
| Account-day alerts | 186 | 646 | 979 |
| Cases | 75 | 206 | 252 |
| Cases with laundering | 95% | 92% | 90% |
| Cases with 3+ payments that get a pattern name | 8 of 15 | 42 of 48 | 59 of 69 |
| True pattern is among the listed possibilities | 100% | 98% | 98% |

Order of the last queue, after the first 50 of 252 cases:

| Order | Laundering payments found | Schemes found |
| --- | --- | --- |
| Priority (used) | 58% | 83 |
| Amount | 54% | 77 |
| Highest score | 41% | 52 |
| Random | 20% | 43 |

"Laundering payments found" is a share of those in the queue, not of all laundering. Part of the gain comes from larger cases being
first, and those also take longer to read. All of the first 100 cases contain laundering in this order, against 90% at random.

## Limits

- 193 of the 252 cases get no pattern name, mostly because they have only one or two payments.
- Stack and bipartite schemes consist of separate pieces that share no account, so they appear as several small cases and cannot be
  named reliably. A chain is only listed as a possible stack.
- When a pattern is named, the name alone is the final pattern in about a third of cases. The list of possibilities is what holds.
- The reasons are true but often alike, because v1 relies on a few strong signals: first payment between two accounts, paid by ACH,
  and the currency. They say why the model reacted, not that the payment is laundering. The three shown stand for about 77% of
  what raised the score.
- Laundering outside the named patterns is still almost completely missed, because v1 misses it.
- v1 and the order were chosen on this same validation period, so expect slightly lower numbers on new data.
- The scores of two cases that merge are not shown separately, and a decision on the newer of the two stays only in `decisions`.
- The report check cannot judge meaning or emphasis. A sentence can pass and still mislead, so the sign-off matters.
- The report writer has been tried with a stand-in for the AI model only. `05_evaluate_reports` gives the first real numbers.
- The data is synthetic.
