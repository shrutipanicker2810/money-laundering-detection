"""Case review: the ranked queue of scheme cases, one page per case, and close or escalate with a recorded reason.

Every fact shown comes from the transactions and detector v1. Only the report of an escalated case is worded by an AI model
(notebook 04_draft_reports), and an investigator signs it off here. Reads aml_case_review through the SQL warehouse and writes only
to its decisions and report_signoffs tables; never reads labels.
"""
import json
import os
import re

import altair as alt
import pandas as pd
import streamlit as st

SCHEMA = "workspace.aml_case_review_medium"
CASE_ID = re.compile(r"[0-9a-f]{16}")
DECISIONS = ["Escalate", "Close"]
MIN_REASON = 10

st.set_page_config(page_title="Case review", layout="wide")


def run(q, params=None):
    """Run a statement; return a DataFrame for queries, None for writes."""
    from databricks import sql
    from databricks.sdk.core import Config
    cfg = Config()
    with sql.connect(server_hostname=cfg.host, http_path=f"/sql/1.0/warehouses/{os.getenv('DATABRICKS_WAREHOUSE_ID')}",
                     credentials_provider=lambda: cfg.authenticate) as conn:
        with conn.cursor() as cur:
            cur.execute(q, params or {})
            if not cur.description:
                return None
            df = cur.fetchall_arrow().to_pandas()
    # Show the times as recorded. With a time zone attached, the browser would shift them to its own.
    for c in df.select_dtypes("datetimetz").columns:
        df[c] = df[c].dt.tz_convert("UTC").dt.tz_localize(None)
    return df


def investigator():
    return st.context.headers.get("X-Forwarded-Email", "unknown")


def status(case, decisions):
    """The case's latest decision, or that it has grown since then."""
    d = decisions[decisions["case_id"] == case["case_id"]]
    if d.empty:
        return "Open"
    last = d.iloc[0]
    done = "Escalated" if last["decision"] == "Escalate" else "Closed"
    return f"{done}, new activity since" if case["n_transactions"] > last["n_transactions"] else done


def short_usd(x):
    """An amount that fits its box: 703.0M USD, 17.9K USD."""
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if x >= size:
            return f"{x / size:,.1f}{unit} USD"
    return f"{x:,.0f} USD"


def show_report(case_id, at):
    """The drafted report of an escalated case: the facts behind it, editing, and sign-off."""
    st.subheader("Report")
    existing = run(f"SHOW TABLES IN {SCHEMA}")["tableName"].tolist()
    if not {"reports", "report_signoffs"} <= set(existing):
        st.info("Reports are not set up yet. Run 04_draft_reports once.")
        return
    found = run(f"""SELECT * FROM {SCHEMA}.reports WHERE case_id = :c AND review_time <= CAST(:t AS TIMESTAMP)
                    ORDER BY generated_at DESC LIMIT 1""", {**at, "c": case_id})
    if found.empty:
        st.info("No report yet. 04_draft_reports writes one for every escalated case the next time it runs.")
        return
    report = found.iloc[0]
    facts = json.loads(report["facts_json"])
    if report["written_by"] == "AI model":
        st.caption("Drafted by an AI model from the facts below. Every sentence passed the automatic check, which cannot judge meaning: "
                   "read it before you sign.")
    else:
        st.caption("Written by code from the facts below, because the AI draft did not pass the automatic check.")
    signed = run(f"""SELECT final_text, edited, investigator, signed_at FROM {SCHEMA}.report_signoffs
                     WHERE case_id = :c AND generated_at = CAST(:g AS TIMESTAMP) ORDER BY signed_at DESC LIMIT 1""",
                 {"c": case_id, "g": str(report["generated_at"])})
    if signed.empty:
        with st.form("signoff"):
            text = st.text_area("Draft (you can edit it; numbers in square brackets point to the facts below)", report["report"], height=420)
            checked = st.checkbox("I have read this report and checked it against the payments")
            if st.form_submit_button("Sign off report"):
                if not checked or not text.strip():
                    st.error("Read the report and tick the box before signing.")
                else:
                    run(f"""INSERT INTO {SCHEMA}.report_signoffs VALUES (:c, CAST(:r AS TIMESTAMP), CAST(:g AS TIMESTAMP), :text,
                            CAST(:edited AS BOOLEAN), :who, current_timestamp())""",
                        {"c": case_id, "r": str(report["review_time"]), "g": str(report["generated_at"]), "text": text.strip(),
                         "edited": str(text.strip() != report["report"].strip()).lower(), "who": investigator()})
                    st.rerun()
    else:
        s = signed.iloc[0]
        st.success(f"Signed off by {s['investigator']} on {pd.Timestamp(s['signed_at']):%d %b %Y, %H:%M}"
                   + (", edited by the investigator" if s["edited"] else ""))
        st.text(s["final_text"])
    with st.expander(f"Facts behind the report ({len(facts)})"):
        st.dataframe(pd.DataFrame([{"fact": f["id"], "text": f["text"], "payments": ", ".join(f["transaction_ids"])} for f in facts]),
                     width="stretch", hide_index=True)


def quote(text):
    return '"' + str(text).replace("\\", "").replace('"', "") + '"'


def money_flow(txns):
    """Graphviz picture: one arrow per sender and receiver, red when at least one payment was flagged."""
    pairs = txns[txns["sender"] != txns["receiver"]].groupby(["sender", "receiver"], as_index=False).agg(
        payments=("amount_usd", "size"), usd=("amount_usd", "sum"), flagged=("is_alert", "max"))
    lines = ["digraph {", "rankdir=LR", 'node [shape=box, style="rounded,filled", fillcolor="#eef2f7", color="#8a97a8", fontsize=10]',
             "edge [fontsize=9]"]
    for p in pairs.itertuples():
        label = f"{p.usd:,.0f} USD" + (f" ({p.payments} payments)" if p.payments > 1 else "")
        colour = "#c0392b" if p.flagged else "#8a97a8"
        lines.append(f"{quote(p.sender)} -> {quote(p.receiver)} [label={quote(label)}, color={quote(colour)}]")
    return "\n".join(lines + ["}"])


st.title("Case review")
st.caption("One case is a group of connected suspicious payments. Facts come from the payments and the detector. AI is used "
           "only to word the report of a case you escalate. The investigator decides.")

times = run(f"SELECT DISTINCT review_time FROM {SCHEMA}.cases ORDER BY review_time DESC")["review_time"].tolist()
if not times:
    st.info("The queue is empty. Run 02_build_queue first.")
    st.stop()
review_time = st.selectbox("Queue as of", times, format_func=lambda t: pd.Timestamp(t).strftime("%d %b %Y, %H:%M"))
at = {"t": str(pd.Timestamp(review_time))}

cases = run(f"SELECT * FROM {SCHEMA}.cases WHERE review_time = CAST(:t AS TIMESTAMP) ORDER BY queue_position", at)
decisions = run(f"SELECT * FROM {SCHEMA}.decisions WHERE review_time <= CAST(:t AS TIMESTAMP) ORDER BY decided_at DESC", at)
cases["amount_usd"] = cases["amount_usd"].round()
cases["status"] = [status(c, decisions) for c in cases.to_dict("records")]

waiting = cases["status"].isin(["Open"]) | cases["status"].str.contains("new activity")
show_all = st.checkbox("Also show closed and escalated cases")
queue = cases if show_all else cases[waiting]
st.write(f"{int(waiting.sum())} of {len(cases)} cases are waiting for a decision. Highest priority first.")
st.dataframe(queue[["queue_position", "case_id", "status", "pattern", "n_transactions", "n_accounts", "amount_usd", "first_ts",
                    "last_ts"]].rename(columns={"queue_position": "position", "n_transactions": "payments", "n_accounts": "accounts",
                                                "first_ts": "first payment", "last_ts": "last payment"}),
             width="stretch", hide_index=True,
             column_config={"amount_usd": st.column_config.NumberColumn("amount (USD)", format="localized")})
if queue.empty:
    st.stop()

labels = {c.case_id: f"{c.queue_position}. {c.case_id} ({c.pattern.lower()}, {c.n_transactions} payments)" for c in queue.itertuples()}
case_id = st.selectbox("Open a case", list(labels), format_func=labels.get)
if not CASE_ID.fullmatch(case_id or ""):
    st.stop()
case = queue[queue["case_id"] == case_id].iloc[0]
txns = run(f"""SELECT CAST(transaction_id AS STRING) AS transaction_id, timestamp, src_account_id AS sender,
                      dst_account_id AS receiver, amount_usd, payment_format, score, is_alert,
                      array_join(reasons, ' | ') AS reasons
               FROM {SCHEMA}.case_transactions
               WHERE case_id = :c AND review_time = CAST(:t AS TIMESTAMP) ORDER BY timestamp, transaction_id""", {**at, "c": case_id})

st.header(f"Case {case_id}")
st.write(f"Status: **{case['status']}**")
columns = st.columns(5)
for column, (name, value) in zip(columns, {
        "Payments": int(case["n_transactions"]), "Flagged": int(case["n_alerts"]),
        "Accounts": int(case["n_accounts"]), "Amount": short_usd(case["amount_usd"]),
        "Duration": f"{(case['last_ts'] - case['first_ts']).total_seconds() / 3600:.1f} hours"}.items()):
    column.metric(name, value)

st.subheader("Why it was flagged")
for t in txns.sort_values("score", ascending=False).head(3).itertuples():
    st.markdown(f"**Payment {t.transaction_id}**, {t.timestamp:%d %b %H:%M}, `{t.sender}` to `{t.receiver}`")
    st.markdown("\n".join(f"- {r}" for r in t.reasons.split(" | ")))
if len(txns) > 3:
    st.caption("The three highest-scored payments are shown. Reasons for the others are in the payments table.")

st.subheader("Likely pattern")
st.markdown(f"**{case['pattern'].capitalize()}**: {case['pattern_reason']}.")
others = [p.lower() for p in case["can_be"].split(", ") if p and p != case["pattern"]]
if others:
    st.caption(f"The scheme may still be running. This shape can also be part of: {', '.join(others)}.")

st.subheader("Money flow")
st.graphviz_chart(money_flow(txns), width="content")
st.caption("Red: flagged by the detector. Grey: not flagged, but linked to flagged payments and scored below the alert level.")

st.subheader("Timeline")
st.altair_chart(
    alt.Chart(txns.assign(payment=txns["is_alert"].map({True: "flagged", False: "not flagged"}),
                          height=txns["amount_usd"].clip(lower=1))).mark_circle(size=90).encode(
        x=alt.X("timestamp:T", title="time", axis=alt.Axis(format="%d %b %H:%M", tickCount=8)),
        y=alt.Y("height:Q", title="amount (USD, log scale)", scale=alt.Scale(type="log"),
                axis=alt.Axis(values=[10.0 ** i for i in range(13)], format=",.0f")),
        color=alt.Color("payment:N", scale=alt.Scale(domain=["flagged", "not flagged"], range=["#c0392b", "#8a97a8"])),
        tooltip=["transaction_id", alt.Tooltip("timestamp:T", format="%d %b %Y %H:%M"), "sender", "receiver", alt.Tooltip("amount_usd:Q", format=",.0f"), "payment_format"]),
    width="stretch")
with st.expander(f"All payments ({len(txns)})"):
    st.dataframe(txns, width="stretch", hide_index=True)

st.subheader("Decision")
with st.form("decision", clear_on_submit=True):
    decision = st.radio("Decision", DECISIONS, index=None, horizontal=True)
    reason = st.text_area("Reason (kept for audit)")
    if st.form_submit_button("Save decision"):
        if decision is None:
            st.error("Choose Escalate or Close.")
        elif len(reason.strip()) < MIN_REASON:
            st.error(f"Give a reason of at least {MIN_REASON} characters.")
        else:
            run(f"""INSERT INTO {SCHEMA}.decisions
                    VALUES (:c, CAST(:t AS TIMESTAMP), CAST(:n AS INT), :decision, :reason, :who, current_timestamp())""",
                {**at, "c": case_id, "n": int(case["n_transactions"]), "decision": decision, "reason": reason.strip(),
                 "who": investigator()})
            st.rerun()
history = decisions[decisions["case_id"] == case_id]
if not history.empty:
    st.markdown("**Decision history**")
    st.dataframe(history[["decided_at", "decision", "reason", "investigator", "n_transactions"]], width="stretch",
                 hide_index=True)

if case["status"].startswith("Escalated"):
    show_report(case_id, at)
