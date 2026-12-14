"""AML case review: investigator interface.

Two queues: scheme cases (linked account cases, ordered by model score, with time-sensitive context) and account
cases. Shows evidence, pre-generated copilot reports with flagged sentences highlighted, and records decisions.
Reads aml_ml and aml_gold through the SQL warehouse; never reads aml_eval.
"""
import html
import json
import os
import re

import pandas as pd
import streamlit as st
from databricks import sql
from databricks.sdk.core import Config

st.set_page_config(page_title="AML case review", layout="wide")
cfg = Config()
WAREHOUSE_ID = os.getenv("DATABRICKS_WAREHOUSE_ID")
ML, GOLD = "workspace.aml_ml", "workspace.aml_gold"
ID = re.compile(r"[0-9a-f]{16}")


def run(q, params=None):
    """Run a statement; return a DataFrame for queries, None for writes."""
    with sql.connect(server_hostname=cfg.host, http_path=f"/sql/1.0/warehouses/{WAREHOUSE_ID}",
                     credentials_provider=lambda: cfg.authenticate) as conn:
        with conn.cursor() as cur:
            cur.execute(q, params or {})
            return cur.fetchall_arrow().to_pandas() if cur.description else None


@st.cache_data(ttl=600)
def query(q):
    return run(q)


def highlight(report, flags):
    """Escape the report, mark flagged sentences (tooltip: why), and format headings."""
    out = html.escape(report)
    for f in flags:
        s = html.escape(f["sentence"])
        if s in out:
            tip = html.escape(f"{f['check']}: {f['detail']}".strip(": "))
            out = out.replace(s, f"<mark title='{tip}' style='background:#ffe58a;padding:0 2px'>{s}</mark>", 1)
    out = re.sub(r"^#+\s*(.+)$", r"<strong>\1</strong>", out, flags=re.MULTILINE)
    return out.replace("\n", "<br>")


def evidence(table, key_col, key):
    return run(f"""
        SELECT CAST(e.transaction_id AS STRING) AS transaction_id, e.timestamp,
               e.src_account_id AS sender, e.dst_account_id AS receiver,
               round(e.amount_usd, 2) AS amount_usd, e.payment_format
        FROM {GOLD}.edges e
        JOIN (SELECT DISTINCT CAST(tid AS BIGINT) AS tid
              FROM {ML}.{table} LATERAL VIEW explode(evidence_txn_ids) t AS tid
              WHERE {key_col} = :key) c
          ON e.transaction_id = c.tid
        ORDER BY e.timestamp""", {"key": key})


def show_report(case_id):
    """Render the latest copilot report of an account case; return its generation time (or None)."""
    reports = run(f"SELECT * FROM {ML}.copilot_reports WHERE case_id = :cid ORDER BY generated_at DESC LIMIT 1",
                  {"cid": case_id})
    if reports is None or reports.empty:
        st.info("No copilot report for this case yet. Reports are generated in batch for the review queue.")
        return None
    r = reports.iloc[0]
    flags = json.loads(r["flags_json"])
    status = "Passed the evidence check" if r["passed"] else f"{int(r['n_flags'])} flagged sentence(s), highlighted"
    st.caption(f"{status} | {int(r['factual_sentences'])} factual sentences | model {r['model']} | "
               f"investigated {int(r['delay_days'])} day after the alert | generated {r['generated_at']}")
    st.markdown(f"<div style='line-height:1.6'>{highlight(r['report'], flags)}</div>", unsafe_allow_html=True)
    similar = json.loads(r["similar_json"])
    if similar:
        st.markdown("**Similar past cases (candidates to check, not conclusions)**")
        st.dataframe(pd.DataFrame(similar)[["archive_case_id", "pattern_type", "matched_snapshot", "distance"]],
                     use_container_width=True, hide_index=True)
    if flags:
        with st.expander("Validator flags"):
            st.dataframe(pd.DataFrame(flags), use_container_width=True, hide_index=True)
    return str(r["generated_at"])


def investigator():
    return st.context.headers.get("X-Forwarded-Email", "unknown")


st.title("AML case review")
st.caption("Cases built from detector alerts on the validation period. Copilot reports are drafts; the investigator "
           "decides. Labels are never shown.")
view = st.radio("Queue", ["Scheme cases", "Account cases"], horizontal=True)

if view == "Scheme cases":
    schemes = query(f"""
        SELECT s.scheme_case_id, s.n_cases AS account_cases, size(s.accounts) AS accounts, s.first_day, s.last_day,
               array_join(s.detectors, ', ') AS detectors, round(u.max_model_score, 4) AS model_score,
               round(u.out_usd, 2) AS money_out_24h, round(u.hours_since_activity, 1) AS hours_since_activity
        FROM {ML}.scheme_cases s JOIN {ML}.scheme_urgency u ON s.scheme_case_id = u.scheme_case_id
        ORDER BY u.max_model_score DESC NULLS LAST, s.n_cases DESC""")
    st.write(f"{len(schemes):,} scheme cases, highest model score first")
    st.dataframe(schemes, use_container_width=True, hide_index=True)

    sid = st.selectbox("Open a scheme case", schemes["scheme_case_id"].tolist())
    if not (sid and ID.fullmatch(sid)):
        st.stop()
    s = schemes[schemes["scheme_case_id"] == sid].iloc[0]
    st.subheader(f"Scheme case {sid}")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Account cases", int(s["account_cases"]))
    c2.metric("Accounts", int(s["accounts"]))
    c3.metric("Model score", f"{s['model_score']:.4f}" if pd.notna(s["model_score"]) else "n/a")
    c4.metric("Hours since last activity", s["hours_since_activity"])
    st.write(f"Days: {s['first_day']} to {s['last_day']} | Detectors: {s['detectors']} | "
             f"Money sent out in the last 24 hours: {s['money_out_24h']:,.2f} USD")

    members = run(f"""
        SELECT c.case_id, c.account_id, c.n_alerts, round(c.model_max_score, 4) AS model_score,
               r.case_id IS NOT NULL AS has_report
        FROM {ML}.cases c
        JOIN (SELECT explode(case_ids) AS case_id FROM {ML}.scheme_cases WHERE scheme_case_id = :sid) m
          ON c.case_id = m.case_id
        LEFT JOIN (SELECT DISTINCT case_id FROM {ML}.copilot_reports) r ON c.case_id = r.case_id
        ORDER BY c.model_max_score DESC NULLS LAST""", {"sid": sid})
    st.markdown("**Linked account cases**")
    st.dataframe(members, use_container_width=True, hide_index=True)
    ev = evidence("scheme_cases", "scheme_case_id", sid)
    with st.expander(f"All evidence transactions ({len(ev)})"):
        st.dataframe(ev, use_container_width=True, hide_index=True)

    st.markdown("### Copilot report")
    reported = members.loc[members["has_report"], "case_id"].tolist()
    if reported:
        show_report(st.selectbox("Report for account case", reported))
    else:
        st.info("None of this scheme case's account cases has a copilot report yet.")

    st.markdown("### Decision for the whole scheme case")
    with st.form("scheme_decision"):
        decision = st.radio("Decision", ["escalate", "dismiss", "needs more info"], horizontal=True)
        note = st.text_area("Investigator note")
        if st.form_submit_button("Save decision"):
            run(f"INSERT INTO {ML}.scheme_decisions VALUES (:sid, :decision, :note, :who, current_timestamp())",
                {"sid": sid, "decision": decision, "note": note, "who": investigator()})
            st.success("Decision saved.")
    history = run(f"""SELECT decision, note, investigator, decided_at FROM {ML}.scheme_decisions
                      WHERE scheme_case_id = :sid ORDER BY decided_at DESC""", {"sid": sid})

else:
    cases = query(f"""
        SELECT c.case_id, c.account_id, c.first_day, c.last_day, c.n_alerts,
               array_join(c.detectors, ', ') AS detectors, array_join(c.rule_ids, ', ') AS rules,
               c.n_evidence, round(c.model_max_score, 4) AS model_score, r.case_id IS NOT NULL AS has_report
        FROM {ML}.cases c
        LEFT JOIN (SELECT DISTINCT case_id FROM {ML}.copilot_reports) r ON c.case_id = r.case_id
        WHERE c.split = 'val'
        ORDER BY c.model_max_score DESC NULLS LAST, c.n_alerts DESC""")
    col1, col2 = st.columns([3, 1])
    detector_filter = col1.multiselect("Detectors", ["gbt", "rules"], default=["gbt", "rules"])
    only_reported = col2.checkbox("Only cases with a report", value=True)
    shown = cases[cases["detectors"].apply(lambda d: any(x in d for x in detector_filter))]
    if only_reported:
        shown = shown[shown["has_report"]]
    st.write(f"{len(shown):,} cases")
    st.dataframe(shown, use_container_width=True, hide_index=True)
    if shown.empty:
        st.stop()

    cid = st.selectbox("Open a case", shown["case_id"].tolist())
    if not (cid and ID.fullmatch(cid)):
        st.stop()
    case = shown[shown["case_id"] == cid].iloc[0]
    st.subheader(f"Case {cid}")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Account", case["account_id"])
    c2.metric("Alerts", int(case["n_alerts"]))
    c3.metric("Evidence transactions", int(case["n_evidence"]))
    c4.metric("Model score", f"{case['model_score']:.4f}" if pd.notna(case["model_score"]) else "n/a")
    st.write(f"Days: {case['first_day']} to {case['last_day']} | Detectors: {case['detectors']} | "
             f"Rules: {case['rules']}")
    ev = evidence("cases", "case_id", cid)
    with st.expander(f"Evidence transactions ({len(ev)})"):
        st.dataframe(ev, use_container_width=True, hide_index=True)

    st.markdown("### Copilot report")
    report_ts = show_report(cid)

    st.markdown("### Decision")
    with st.form("decision"):
        decision = st.radio("Decision", ["escalate", "dismiss", "needs more info"], horizontal=True)
        note = st.text_area("Investigator note")
        if st.form_submit_button("Save decision"):
            run(f"""INSERT INTO {ML}.investigator_decisions
                    VALUES (:cid, :decision, :note, :who, current_timestamp(), CAST(:report_ts AS TIMESTAMP))""",
                {"cid": cid, "decision": decision, "note": note, "who": investigator(), "report_ts": report_ts})
            st.success("Decision saved.")
    history = run(f"""SELECT decision, note, investigator, decided_at FROM {ML}.investigator_decisions
                      WHERE case_id = :cid ORDER BY decided_at DESC""", {"cid": cid})

if history is not None and not history.empty:
    st.markdown("**Decision history**")
    st.dataframe(history, use_container_width=True, hide_index=True)