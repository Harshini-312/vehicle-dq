"""Operations dashboard for GitHub Actions pipeline outputs in BigQuery."""

from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
import yaml

from src.insights_agent import ollama_chat

ROOT = Path(__file__).resolve().parents[1]
CONFIG = yaml.safe_load((ROOT / "config" / "app.yaml").read_text(encoding="utf-8")) or {}
PROJECT = str(CONFIG.get("gcp", {}).get("project_id", ""))
DATASET = str(CONFIG.get("bq", {}).get("dataset", "veh_dq"))
TABLES = CONFIG.get("bq", {}).get("tables", {})

st.set_page_config(page_title="Vehicle DQ · Pipeline Operations", page_icon="🧭", layout="wide")
st.title("Vehicle DQ · Pipeline Operations")
st.caption("GitHub Actions provides stage-by-stage execution history; BigQuery stores metrics and Ollama/rules AI insights; Streamlit provides the local dashboard.")
st.markdown(f"[Open GitHub Actions](https://github.com/Harshini-312/vehicle-dq/actions)")


def _table(name: str, default: str) -> str:
    table = str(TABLES.get(name, default))
    if not re.fullmatch(r"[A-Za-z0-9_-]+", PROJECT) or not re.fullmatch(r"[A-Za-z0-9_-]+", DATASET) or not re.fullmatch(r"[A-Za-z0-9_-]+", table):
        raise ValueError("Invalid BigQuery project, dataset, or table configuration")
    return f"`{PROJECT}.{DATASET}.{table}`"


@st.cache_data(ttl=30, show_spinner="Loading BigQuery pipeline outputs…")
def load_outputs(project: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    from google.cloud import bigquery

    client = bigquery.Client(project=project)
    dq = _table("dq", "dq_metrics")
    drift = _table("drift", "drift_metrics")
    anomalies = _table("anom", "anom_metrics")
    trust = _table("trust", "trust_scores")
    insights = _table("agent_insights", "ai_agent_insights")
    runs = client.query(f"""
        WITH drift_by_run AS (
          SELECT run_id, ANY_VALUE(drift_score) AS drift_score
          FROM {drift} GROUP BY run_id
        ), anomaly_by_run AS (
          SELECT run_id, AVG(anomaly_score) AS anomaly_score,
                 COUNTIF(is_anomaly) AS anomaly_count
          FROM {anomalies} GROUP BY run_id
        ), trust_by_run AS (
          SELECT run_id, AVG(trust_score) AS trust_score
          FROM {trust} GROUP BY run_id
        )
        SELECT dq.run_id, dq.timestamp, dq.total_rows, dq.data_quality_score,
               dr.drift_score, an.anomaly_score, an.anomaly_count, tr.trust_score
        FROM {dq} AS dq
        LEFT JOIN drift_by_run AS dr USING (run_id)
        LEFT JOIN anomaly_by_run AS an USING (run_id)
        LEFT JOIN trust_by_run AS tr USING (run_id)
        ORDER BY dq.timestamp DESC LIMIT 50
    """).to_dataframe()
    agent = client.query(f"""
        SELECT run_id, generated_at, agent_name, agent_mode, summary,
               recommendations_json, risk_level, human_review_required
        FROM {insights} ORDER BY generated_at DESC LIMIT 50
    """).to_dataframe()
    return runs, agent


def check_ollama(base_url: str, model: str) -> tuple[bool, str]:
    """Return whether Ollama is reachable and the requested model is installed."""
    try:
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/api/tags", timeout=5) as response:
            body = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        return False, f"Ollama unavailable at {base_url}: {exc}"

    available = {str(item.get("name", "")) for item in body.get("models", [])}
    if model not in available:
        return False, f"Model {model!r} is not installed; run `docker compose exec ollama ollama pull {model}`"
    return True, f"Ollama is ready with model {model}"


run_frame = pd.DataFrame()
agent_frame = pd.DataFrame()
latest_context: dict[str, Any] = {}


if not PROJECT:
    st.error("Set gcp.project_id in config/app.yaml before opening the operations dashboard.")
else:
    try:
        run_frame, agent_frame = load_outputs(PROJECT)
        if not run_frame.empty:
            latest_context["latest_pipeline_run"] = run_frame.iloc[0].to_dict()
        if not agent_frame.empty:
            latest_context["latest_ai_insights"] = agent_frame.iloc[0].to_dict()

        if run_frame.empty:
            st.info("No BigQuery pipeline metrics yet. Run the GitHub Actions PR preview or production workflow to create the first run.")
        else:
            latest = run_frame.iloc[0]
            cards = st.columns(4)
            cards[0].metric("Latest run", str(latest["run_id"])[:12])
            cards[1].metric("Quality", f"{float(latest['data_quality_score'] or 0):.1f}/100")
            cards[2].metric("Drift health", f"{float(latest['drift_score'] or 0):.1f}/100")
            cards[3].metric("Trust", f"{float(latest['trust_score'] or 0):.1f}/100")
            st.subheader("Recent pipeline runs")
            st.dataframe(run_frame, use_container_width=True, hide_index=True)
            chart = run_frame.set_index(pd.to_datetime(run_frame["timestamp"], utc=True))[[
                "data_quality_score", "drift_score", "trust_score"
            ]].sort_index()
            st.line_chart(chart, y=["data_quality_score", "drift_score", "trust_score"])

        st.subheader("AI insights agent · human review required")
        if agent_frame.empty:
            st.info("No agent summary yet. The insight appears after the evaluation stage completes.")
        else:
            for _, row in agent_frame.iterrows():
                with st.expander(f"{row['risk_level'].upper()} · run {str(row['run_id'])[:12]} · {row['agent_mode']} mode"):
                    st.write(row["summary"])
                    try:
                        recommendations: Any = json.loads(str(row["recommendations_json"]))
                    except json.JSONDecodeError:
                        recommendations = [str(row["recommendations_json"])]
                    for item in recommendations:
                        st.markdown(f"- {item}")
                    st.warning("Advisory only. A human must review; the agent cannot change GCP resources or vehicle state.")

    except Exception as exc:
        st.error(f"Could not read the configured BigQuery outputs: {exc}")
        st.caption("Authenticate with Google Application Default Credentials and grant this identity BigQuery read access.")


st.subheader("Chat with the Vehicle DQ assistant")
st.caption("Powered locally by Ollama. Answers are grounded in the latest available pipeline context.")

base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
model = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
ollama_ready, ollama_status = check_ollama(base_url, model)

with st.sidebar:
    st.header("Ollama Chat")
    if ollama_ready:
        st.success(ollama_status)
    else:
        st.warning(ollama_status)

    if st.button("Clear chat"):
        st.session_state.chat_history = []

if "chat_history" not in st.session_state:
    st.session_state.chat_history = []

for chat in st.session_state.chat_history:
    with st.chat_message(chat["role"]):
        st.markdown(chat["content"])

if prompt := st.chat_input("Ask about the latest quality, drift, anomaly, trust, or insight"):
    st.session_state.chat_history.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        if not ollama_ready:
            st.error(ollama_status)
            st.caption("Start Ollama and install the configured model, then resend your question.")
        else:
            with st.spinner("Ollama is reviewing the pipeline context…"):
                try:
                    answer = ollama_chat(
                        question=prompt,
                        context=latest_context,
                        history=st.session_state.chat_history[:-1],
                        base_url=base_url,
                        model=model,
                    )
                    st.markdown(answer)
                    st.session_state.chat_history.append({"role": "assistant", "content": answer})
                except Exception as exc:
                    st.error(str(exc))
