from src.insights_agent import build_rules_insight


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
