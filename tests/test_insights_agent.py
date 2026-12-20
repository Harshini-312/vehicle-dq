import io
import json

from src.insights_agent import _ollama_insight, build_rules_insight


def test_rules_agent_returns_advisory_for_low_trust():
    result = build_rules_insight({
        "run_id": "run-1",
        "data_quality_score": 55,
        "drift_score": 60,
        "anomaly_score": 70,
        "trust_score": 40,
    })

    assert result["risk_level"] == "high"
    assert result["recommendations"]
    assert "run-1" in result["summary"]


def test_rules_agent_is_non_actioning_for_healthy_metrics():
    result = build_rules_insight({
        "run_id": "run-2",
        "data_quality_score": 99,
        "drift_score": 96,
        "anomaly_score": 5,
        "trust_score": 95,
    })

    assert result["risk_level"] == "low"
    assert len(result["recommendations"]) == 1
    assert "Continue monitoring" in result["recommendations"][0]


def test_ollama_agent_parses_contract(monkeypatch):
    response = {
        "message": {
            "content": json.dumps({
                "summary": "The local run needs review.",
                "recommendations": ["Review quality and drift metrics."],
                "risk_level": "medium",
            })
        }
    }

    def fake_urlopen(request, timeout):
        return io.BytesIO(json.dumps(response).encode("utf-8"))

    monkeypatch.setattr("src.insights_agent.urllib.request.urlopen", fake_urlopen)

    result = _ollama_insight(
        {"run_id": "run-1", "data_quality_score": 70},
        "http://localhost:11434",
        "qwen2.5:3b",
    )

    assert result["risk_level"] == "medium"
    assert result["recommendations"] == ["Review quality and drift metrics."]
