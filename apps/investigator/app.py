"""AML case review: investigator interface (first version: case list and case details).

Reads aml_ml (cases) and aml_gold (transactions) through the SQL warehouse. Never reads aml_eval (labels).
"""
import os
import re

import pandas as pd
import streamlit as st
from databricks import sql
from databricks.sdk.core import Config

st.set_page_config(page_title="AML case review", layout="wide")
cfg = Config()
WAREHOUSE_ID = os.getenv("DATABRICKS_WAREHOUSE_ID")


@st.cache_data(ttl=600)
def query(q: str) -> pd.DataFrame:
    with sql.connect(server_hostname=cfg.host, http_path=f"/sql/1.0/warehouses/{WAREHOUSE_ID}",
                     credentials_provider=lambda: cfg.authenticate) as conn:
        with conn.cursor() as cur:
            cur.execute(q)
            return cur.fetchall_arrow().to_pandas()


st.title("AML case review")
st.caption("Validation cases built from detector alerts. Labels are never shown.")

cases = query("""
    SELECT case_id, account_id, first_day, last_day, n_alerts,
           array_join(detectors, ', ') AS detectors, array_join(rule_ids, ', ') AS rules,
           n_evidence, round(model_max_score, 3) AS model_score
    FROM workspace.aml_ml.cases
    WHERE split = 'val'
    ORDER BY model_max_score DESC NULLS LAST, n_alerts DESC
""")

detector_filter = st.multiselect("Detectors", ["gbt", "rules"], default=["gbt", "rules"])
shown = cases[cases["detectors"].apply(lambda d: any(x in d for x in detector_filter))]
st.write(f"{len(shown):,} cases")
st.dataframe(shown, use_container_width=True, hide_index=True)

case_id = st.selectbox("Open a case", shown["case_id"].tolist())
if case_id and re.fullmatch(r"[0-9a-f]{16}", case_id):
    case = shown[shown["case_id"] == case_id].iloc[0]
    st.subheader(f"Case {case_id}")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Account", case["account_id"])
    c2.metric("Days", f"{case['first_day']} to {case['last_day']}")
    c3.metric("Alerts", int(case["n_alerts"]))
    c4.metric("Model score", case["model_score"])
    st.write(f"Detectors: {case['detectors']} | Rules: {case['rules']}")

    evidence = query(f"""
        SELECT CAST(e.transaction_id AS STRING) AS transaction_id, e.timestamp,
               e.src_account_id AS sender, e.dst_account_id AS receiver,
               round(e.amount_usd, 2) AS amount_usd, e.payment_format
        FROM workspace.aml_gold.edges e
        JOIN (SELECT CAST(tid AS BIGINT) AS tid
              FROM workspace.aml_ml.cases LATERAL VIEW explode(evidence_txn_ids) t AS tid
              WHERE case_id = '{case_id}') c
          ON e.transaction_id = c.tid
        ORDER BY e.timestamp
    """)
    st.markdown(f"**Evidence transactions ({len(evidence)})**")
    st.dataframe(evidence, use_container_width=True, hide_index=True)