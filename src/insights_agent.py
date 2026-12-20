"""Bounded AI insights agent: read pipeline metrics, recommend, never execute actions."""

from __future__ import annotations

import argparse
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import urllib.request

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _score(metrics: dict[str, Any], key: str, default: float) -> float:
    value = metrics.get(key)
    return default if value is None else float(value)


def build_rules_insight(metrics: dict[str, Any]) -> dict[str, Any]:
    """Produce transparent, deterministic recommendations from measured metrics."""
    quality = _score(metrics, "data_quality_score", 100.0)
    drift = _score(metrics, "drift_score", 100.0)
    anomaly = _score(metrics, "anomaly_score", 0.0)
    trust = _score(metrics, "trust_score", 100.0)

    recommendations: list[str] = []
    if quality < 80:
        recommendations.append("Inspect null, duplicate, and range-failure counts before using this batch downstream.")
    if drift < 75:
        recommendations.append("Review shifted fields and confirm the reference baseline represents the intended operating period.")
    if anomaly >= 50:
        recommendations.append("Review high-scoring telemetry with a domain expert; do not treat anomaly scores as a diagnosis.")
    if trust < 60:
        recommendations.append("Hold automated downstream decisions and investigate the quality, drift, and anomaly contributors.")
    if not recommendations:
        recommendations.append("Continue monitoring the next batch; no configured review threshold was crossed.")

    risk = "high" if trust < 60 or quality < 60 else "medium" if quality < 80 or drift < 75 or anomaly >= 50 else "low"
    summary = (
        f"Run {metrics.get('run_id', 'unknown')} scored quality {quality:.1f}, "
        f"drift health {drift:.1f}, anomaly index {anomaly:.1f}, and trust {trust:.1f} (0–100 scales)."
    )
    return {"summary": summary, "recommendations": recommendations, "risk_level": risk}


def _ollama_insight(metrics: dict[str, Any], base_url: str, model: str) -> dict[str, Any]:
    """Call a local Ollama model in read-only advisory mode."""
    prompt = (
        "You are a read-only vehicle telemetry data-quality review agent. Analyze only this JSON. "
        "Return only valid JSON with keys summary (string), recommendations (array of strings), "
        "and risk_level (low, medium, or high). Do not diagnose vehicles, invent values, run tools, "
        "or claim any action was performed. Metrics: "
        + json.dumps(metrics, sort_keys=True, default=str)
    )
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1},
    }).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            body = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise RuntimeError(
            f"Ollama is unavailable at {base_url}. Start it locally and confirm model {model!r}."
        ) from exc

    content = str(body.get("message", {}).get("content", ""))
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Ollama returned content that was not valid JSON") from exc
    if not isinstance(parsed.get("summary"), str) or not isinstance(parsed.get("recommendations"), list):
        raise RuntimeError("Ollama response did not match the insight contract")
    if parsed.get("risk_level") not in {"low", "medium", "high"}:
        raise RuntimeError("Ollama returned an invalid risk level")
    return {
        "summary": parsed["summary"][:1000],
        "recommendations": [str(item)[:500] for item in parsed["recommendations"][:8]],
        "risk_level": parsed["risk_level"],
    }


def _vertex_insight(metrics: dict[str, Any], project_id: str, region: str) -> dict[str, Any]:
    """Ask Vertex AI for a concise optional review; the model has no tools or write access."""
    from google import genai

    prompt = (
        "You are a read-only data-quality review agent. Analyze only this JSON of measured pipeline metrics. "
        "Return valid JSON with keys summary (string), recommendations (array of strings), risk_level "
        "(low|medium|high). Do not invent causes or claim actions were taken. Metrics: "
        + json.dumps(metrics, sort_keys=True, default=str)
    )
    client = genai.Client(vertexai=True, project=project_id, location=region)
    response = client.models.generate_content(
        model=os.getenv("VERTEX_AI_MODEL", "gemini-2.5-flash"),
        contents=prompt,
        config={"response_mime_type": "application/json"},
    )
    parsed = json.loads(response.text or "{}")
    if not isinstance(parsed.get("summary"), str) or not isinstance(parsed.get("recommendations"), list):
        raise RuntimeError("Vertex AI response did not match the insight contract")
    if parsed.get("risk_level") not in {"low", "medium", "high"}:
        raise RuntimeError("Vertex AI returned an invalid risk level")
    return {
        "summary": parsed["summary"][:1000],
        "recommendations": [str(item)[:500] for item in parsed["recommendations"][:8]],
        "risk_level": parsed["risk_level"],
    }


def fetch_latest_metrics(project_id: str, dataset: str) -> dict[str, Any]:
    from google.cloud import bigquery

    client = bigquery.Client(project=project_id)
    table_id = lambda name: f"`{project_id}.{dataset}.{name}`"
    query = f"""
        WITH latest AS (
          SELECT run_id, timestamp, total_rows, data_quality_score
          FROM {table_id('dq_metrics')}
          ORDER BY timestamp DESC LIMIT 1
        )
        SELECT latest.run_id, latest.timestamp, latest.total_rows,
               latest.data_quality_score, drift.drift_score,
               anomaly.anomaly_score, trust.trust_score
        FROM latest
        LEFT JOIN (
          SELECT run_id, ANY_VALUE(drift_score) AS drift_score
          FROM {table_id('drift_metrics')} GROUP BY run_id
        ) AS drift USING (run_id)
        LEFT JOIN (
          SELECT run_id, AVG(anomaly_score) AS anomaly_score
          FROM {table_id('anom_metrics')} GROUP BY run_id
        ) AS anomaly USING (run_id)
        LEFT JOIN (
          SELECT run_id, AVG(trust_score) AS trust_score
          FROM {table_id('trust_scores')} GROUP BY run_id
        ) AS trust USING (run_id)
    """
    rows = list(client.query(query).result())
    if not rows:
        raise RuntimeError("No quality metrics are available for the AI insights stage")
    return dict(rows[0].items())


def run_agent(*, project_id: str, dataset: str, mode: str = "rules") -> dict[str, Any]:
    from google.cloud import bigquery

    config_path = PROJECT_ROOT / "config" / "app.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    region = str(config.get("gcp", {}).get("region", "asia-south1"))
    metrics = fetch_latest_metrics(project_id, dataset)
    if mode == "ollama":
        base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
        model = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
        insight = _ollama_insight(metrics, base_url, model)
    elif mode == "vertex":
        insight = _vertex_insight(metrics, project_id, region)
    else:
        insight = build_rules_insight(metrics)
    result = {
        "insight_id": uuid.uuid4().hex,
        "run_id": str(metrics["run_id"]),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "agent_name": "vehicle-dq-insights-agent",
        "agent_mode": mode,
        "summary": insight["summary"],
        "recommendations_json": json.dumps(insight["recommendations"]),
        "risk_level": insight["risk_level"],
        "human_review_required": True,
    }
    table = str(config.get("bq", {}).get("tables", {}).get("agent_insights", "ai_agent_insights"))
    errors = bigquery.Client(project=project_id).insert_rows_json(
        f"{project_id}.{dataset}.{table}", [result], row_ids=[result["insight_id"]]
    )
    if errors:
        raise RuntimeError(f"Could not persist AI-agent output: {errors}")
    print(json.dumps(result, indent=2))
    return result


def ollama_chat(
    question: str,
    context: dict[str, Any],
    history: list[dict[str, str]],
    base_url: str,
    model: str,
) -> str:
    """Conversational Ollama interface restricted to supplied read-only pipeline context."""
    clean_question = question.strip()
    if not clean_question:
        raise ValueError("A chat question is required")

    system_prompt = (
        "You are the read-only Vehicle DQ operations assistant. Answer only from the "
        "provided pipeline context and conversation. Explain metrics, risks, and suggested "
        "human investigations. Never claim that you ran a tool, changed infrastructure, "
        "issued a vehicle command, or made an operational decision. If information is not "
        "present, say that it is not available. Keep answers concise. Context JSON: "
        + json.dumps(context, sort_keys=True, default=str)
    )
    messages = [{"role": "system", "content": system_prompt}]
    for turn in history[-10:]:
        role = turn.get("role")
        content = str(turn.get("content", "")).strip()
        if role in {"user", "assistant"} and content:
            messages.append({"role": role, "content": content[:4000]})
    messages.append({"role": "user", "content": clean_question[:4000]})

    payload = json.dumps({
        "model": model,
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0.2},
    }).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            body = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise RuntimeError(
            f"Ollama is unavailable at {base_url}. Start it locally and confirm model {model!r}."
        ) from exc

    answer = str(body.get("message", {}).get("content", "")).strip()
    if not answer:
        raise RuntimeError("Ollama returned an empty chat response")
    return answer[:8000]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("bigquery",), default="bigquery")
    parser.add_argument("--project", default=None)
    parser.add_argument("--dataset", default=None)
    parser.add_argument("--mode", choices=("rules", "ollama", "vertex"), default="rules")
    args = parser.parse_args()
    config = yaml.safe_load((PROJECT_ROOT / "config" / "app.yaml").read_text(encoding="utf-8")) or {}
    project = args.project or str(config.get("gcp", {}).get("project_id", ""))
    dataset = args.dataset or str(config.get("bq", {}).get("dataset", "veh_dq"))
    if not project or not dataset:
        raise ValueError("A GCP project and BigQuery dataset are required")
    run_agent(project_id=project, dataset=dataset, mode=args.mode)


if __name__ == "__main__":
    main()
