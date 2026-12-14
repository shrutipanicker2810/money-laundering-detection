"""AML case review: investigator interface.

Shows validation cases, their evidence, the pre-generated copilot report with flagged sentences highlighted, and
records the investigator's decision. Reads aml_ml and aml_gold through the SQL warehouse; never reads aml_eval.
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


st.title("AML case review")
st.caption("Validation cases built from detector alerts. Copilot reports are drafts; the investigator decides. "
           "Labels are never shown.")

cases = query(f"""
    SELECT c.case_id, c.account_id, c.first_day, c.last_day, c.n_alerts,
           array_join(c.detectors, ', ') AS detectors, array_join(c.rule_ids, ', ') AS rules,
           c.n_evidence, round(c.model_max_score, 4) AS model_score,
           r.case_id IS NOT NULL AS has_report
    FROM {ML}.cases c
    LEFT JOIN (SELECT DISTINCT case_id FROM {ML}.copilot_reports) r ON c.case_id = r.case_id
    WHERE c.split = 'val'
    ORDER BY c.model_max_score DESC NULLS LAST, c.n_alerts DESC
""")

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
case_id = st.selectbox("Open a case", shown["case_id"].tolist())
if not (case_id and re.fullmatch(r"[0-9a-f]{16}", case_id)):
    st.stop()

case = shown[shown["case_id"] == case_id].iloc[0]
st.subheader(f"Case {case_id}")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Account", case["account_id"])
c2.metric("Alerts", int(case["n_alerts"]))
c3.metric("Evidence transactions", int(case["n_evidence"]))
c4.metric("Model score", f"{case['model_score']:.4f}" if pd.notna(case["model_score"]) else "n/a")
st.write(f"Days: {case['first_day']} to {case['last_day']} | Detectors: {case['detectors']} | Rules: {case['rules']}")

evidence = query(f"""
    SELECT CAST(e.transaction_id AS STRING) AS transaction_id, e.timestamp,
           e.src_account_id AS sender, e.dst_account_id AS receiver,
           round(e.amount_usd, 2) AS amount_usd, e.payment_format
    FROM {GOLD}.edges e
    JOIN (SELECT CAST(tid AS BIGINT) AS tid
          FROM {ML}.cases LATERAL VIEW explode(evidence_txn_ids) t AS tid
          WHERE case_id = '{case_id}') c
      ON e.transaction_id = c.tid
    ORDER BY e.timestamp
""")
with st.expander(f"Evidence transactions ({len(evidence)})", expanded=False):
    st.dataframe(evidence, use_container_width=True, hide_index=True)

st.markdown("### Copilot report")
reports = run(f"SELECT * FROM {ML}.copilot_reports WHERE case_id = :cid ORDER BY generated_at DESC LIMIT 1",
              {"cid": case_id})
report_ts = None
if reports is None or reports.empty:
    st.info("No copilot report for this case yet. Reports are generated in batch for the review queue.")
else:
    r = reports.iloc[0]
    report_ts = str(r["generated_at"])
    flags = json.loads(r["flags_json"])
    status = "Passed the evidence check" if r["passed"] else f"{int(r['n_flags'])} flagged sentence(s), highlighted"
    st.caption(f"{status} | {int(r['factual_sentences'])} factual sentences | model {r['model']} | "
               f"investigated {int(r['delay_days'])} day after the alert | generated {report_ts}")
    st.markdown(f"<div style='line-height:1.6'>{highlight(r['report'], flags)}</div>", unsafe_allow_html=True)
    similar = json.loads(r["similar_json"])
    if similar:
        st.markdown("**Similar past cases (candidates to check, not conclusions)**")
        st.dataframe(pd.DataFrame(similar)[["archive_case_id", "pattern_type", "matched_snapshot", "distance"]],
                     use_container_width=True, hide_index=True)
    if flags:
        with st.expander("Validator flags"):
            st.dataframe(pd.DataFrame(flags), use_container_width=True, hide_index=True)

st.markdown("### Decision")
with st.form("decision"):
    decision = st.radio("Decision", ["escalate", "dismiss", "needs more info"], horizontal=True)
    note = st.text_area("Investigator note")
    if st.form_submit_button("Save decision"):
        investigator = st.context.headers.get("X-Forwarded-Email", "unknown")
        run(f"""INSERT INTO {ML}.investigator_decisions
                VALUES (:cid, :decision, :note, :investigator, current_timestamp(), CAST(:report_ts AS TIMESTAMP))""",
            {"cid": case_id, "decision": decision, "note": note, "investigator": investigator,
             "report_ts": report_ts})
        st.success("Decision saved.")

history = run(f"""SELECT decision, note, investigator, decided_at FROM {ML}.investigator_decisions
                  WHERE case_id = :cid ORDER BY decided_at DESC""", {"cid": case_id})
if history is not None and not history.empty:
    st.markdown("**Decision history**")
    st.dataframe(history, use_container_width=True, hide_index=True)