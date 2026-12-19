"""Vehicle trip telemetry generation and Pub/Sub/local publishing helpers."""

from __future__ import annotations

import json
import random
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"

DRIVING_PROFILES = ("City Commute", "Highway Cruise", "Cold Start / Idle")

# This order is shared with the BigQuery DDL in scripts/create_bigquery_schema.sql.
TELEMETRY_FIELDS = (
    "event_id",
    "trip_id",
    "vehicle_id",
    "timestamp",
    "latitude",
    "longitude",
    "speed_kmh",
    "acceleration_mps2",
    "odometer_km",
    "trip_distance_km",
    "engine_rpm",
    "engine_load_pct",
    "engine_temperature_c",
    "coolant_temperature_c",
    "coolant_level_pct",
    "oil_pressure_kpa",
    "oil_temperature_c",
    "oil_life_pct",
    "fuel_level_pct",
    "battery_voltage_v",
    "gear_position",
    "throttle_position_pct",
    "brake_pressure_bar",
    "brake_fluid_level_pct",
    "brake_pad_front_mm",
    "brake_pad_rear_mm",
    "tire_pressure_front_left_psi",
    "tire_pressure_front_right_psi",
    "tire_pressure_rear_left_psi",
    "tire_pressure_rear_right_psi",
    "tire_tread_front_left_mm",
    "tire_tread_front_right_mm",
    "tire_tread_rear_left_mm",
    "tire_tread_rear_right_mm",
    "tire_temperature_avg_c",
    "engine_health_score",
    "oil_health_score",
    "brake_health_score",
    "tire_health_score",
    "battery_health_score",
    "vehicle_health_score",
    "predicted_component",
    "maintenance_prediction",
    "maintenance_recommendations",
    "maintenance_priority",
    "estimated_km_to_service",
    "oil_service_due",
    "brake_service_due",
    "tire_service_due",
    "battery_inspection_due",
)


def _clip_score(value: float) -> float:
    return round(max(0.0, min(100.0, value)), 1)


def generate_event(
    vehicle_id: str,
    driving_mode: str,
    *,
    trip_id: str,
    trip_distance_km: float = 0.0,
    odometer_km: float = 0.0,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Create one customer-facing vehicle reading and rule-based service estimate."""
    if driving_mode not in DRIVING_PROFILES:
        raise ValueError(f"Unsupported driving profile: {driving_mode}")
    if not vehicle_id.strip() or not trip_id.strip():
        raise ValueError("vehicle_id and trip_id must not be empty")

    randomizer = rng or random.Random()
    profiles: dict[str, dict[str, tuple[float, float]]] = {
        "City Commute": {
            "speed": (20, 60), "rpm": (900, 2800), "temp": (86, 108),
            "brake": (0.5, 6.5), "throttle": (5, 75), "gear": (1, 4),
        },
        "Highway Cruise": {
            "speed": (80, 120), "rpm": (1500, 3200), "temp": (88, 112),
            "brake": (0, 2.0), "throttle": (15, 55), "gear": (5, 6),
        },
        "Cold Start / Idle": {
            "speed": (0, 0), "rpm": (650, 1100), "temp": (20, 65),
            "brake": (0, 1.5), "throttle": (0, 8), "gear": (0, 1),
        },
    }
    profile = profiles[driving_mode]

    def uniform(key: str) -> float:
        low, high = profile[key]
        return randomizer.uniform(low, high)

    speed = uniform("speed")
    engine_temp = uniform("temp")
    oil_life = randomizer.uniform(12, 100)
    oil_pressure = randomizer.uniform(175, 430)
    coolant_level = randomizer.uniform(18, 100)
    brake_fluid = randomizer.uniform(25, 100)
    brake_front = randomizer.uniform(2.2, 12.0)
    brake_rear = randomizer.uniform(2.5, 12.0)
    tire_pressures = [randomizer.uniform(27.5, 38.0) for _ in range(4)]
    tire_treads = [randomizer.uniform(2.0, 8.0) for _ in range(4)]
    battery_voltage = randomizer.uniform(11.9, 14.6)
    coolant_temp = engine_temp - randomizer.uniform(2, 12)
    oil_temp = engine_temp + randomizer.uniform(2, 16)

    engine_health = _clip_score(
        100
        - max(0.0, engine_temp - 105) * 2.0
        - max(0.0, 70 - coolant_level) * 0.18
        - max(0.0, 210 - oil_pressure) * 0.06
    )
    oil_health = _clip_score(oil_life)
    brake_health = _clip_score(
        min(100.0, min(brake_front, brake_rear) / 10 * 100, brake_fluid * 1.05)
    )
    tread_score = min(tire_treads) / 8 * 100
    pressure_penalty = sum(max(0.0, abs(pressure - 33.5) - 2) * 5 for pressure in tire_pressures) / 4
    tire_health = _clip_score(tread_score - pressure_penalty)
    battery_health = _clip_score(100 - abs(battery_voltage - 13.8) * 25)
    vehicle_health = _clip_score(
        engine_health * 0.30
        + oil_health * 0.15
        + brake_health * 0.20
        + tire_health * 0.20
        + battery_health * 0.15
    )

    recommendations: list[str] = []
    candidate_services: list[tuple[str, float, str]] = []
    if oil_life <= 25:
        recommendations.append("Schedule an oil and filter service")
        candidate_services.append(("Engine oil", oil_life * 80, "Medium" if oil_life > 12 else "High"))
    if min(brake_front, brake_rear) <= 4.0 or brake_fluid <= 35:
        recommendations.append("Arrange a brake system inspection")
        candidate_services.append(("Brakes", min(brake_front, brake_rear) * 500, "High" if min(brake_front, brake_rear) <= 3 else "Medium"))
    if min(tire_treads) <= 3.2 or any(p < 29 or p > 37 for p in tire_pressures):
        recommendations.append("Check tyre tread and pressure")
        candidate_services.append(("Tyres", min(tire_treads) * 450, "High" if min(tire_treads) <= 2.5 else "Medium"))
    if battery_voltage < 12.2:
        recommendations.append("Have the 12V battery and charging system tested")
        candidate_services.append(("Battery", 500.0, "Medium"))
    if engine_temp > 118 or coolant_level < 25:
        recommendations.append("Inspect engine cooling system")
        candidate_services.append(("Engine cooling", 250.0, "High"))
    if not recommendations:
        recommendations.append("No immediate service action indicated")
        candidate_services.append(("None", 5000.0, "Low"))

    predicted_component, estimated_km, priority = min(candidate_services, key=lambda row: row[1])
    event = {
        "event_id": uuid.uuid4().hex,
        "trip_id": trip_id,
        "vehicle_id": vehicle_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "latitude": round(12.9716 + randomizer.uniform(-0.08, 0.08), 6),
        "longitude": round(77.5946 + randomizer.uniform(-0.08, 0.08), 6),
        "speed_kmh": round(speed, 2),
        "acceleration_mps2": round(randomizer.uniform(-2.5, 2.2), 2),
        "odometer_km": round(odometer_km + trip_distance_km, 2),
        "trip_distance_km": round(trip_distance_km, 3),
        "engine_rpm": round(randomizer.uniform(*profile["rpm"])),
        "engine_load_pct": round(randomizer.uniform(10, 82), 2),
        "engine_temperature_c": round(engine_temp, 2),
        "coolant_temperature_c": round(coolant_temp, 2),
        "coolant_level_pct": round(coolant_level, 2),
        "oil_pressure_kpa": round(oil_pressure, 2),
        "oil_temperature_c": round(oil_temp, 2),
        "oil_life_pct": round(oil_life, 2),
        "fuel_level_pct": round(randomizer.uniform(8, 100), 2),
        "battery_voltage_v": round(battery_voltage, 2),
        "gear_position": randomizer.randint(int(profile["gear"][0]), int(profile["gear"][1])),
        "throttle_position_pct": round(uniform("throttle"), 2),
        "brake_pressure_bar": round(uniform("brake"), 2),
        "brake_fluid_level_pct": round(brake_fluid, 2),
        "brake_pad_front_mm": round(brake_front, 2),
        "brake_pad_rear_mm": round(brake_rear, 2),
        "tire_pressure_front_left_psi": round(tire_pressures[0], 2),
        "tire_pressure_front_right_psi": round(tire_pressures[1], 2),
        "tire_pressure_rear_left_psi": round(tire_pressures[2], 2),
        "tire_pressure_rear_right_psi": round(tire_pressures[3], 2),
        "tire_tread_front_left_mm": round(tire_treads[0], 2),
        "tire_tread_front_right_mm": round(tire_treads[1], 2),
        "tire_tread_rear_left_mm": round(tire_treads[2], 2),
        "tire_tread_rear_right_mm": round(tire_treads[3], 2),
        "tire_temperature_avg_c": round(randomizer.uniform(25, 65), 2),
        "engine_health_score": engine_health,
        "oil_health_score": oil_health,
        "brake_health_score": brake_health,
        "tire_health_score": tire_health,
        "battery_health_score": battery_health,
        "vehicle_health_score": vehicle_health,
        "predicted_component": predicted_component,
        "maintenance_prediction": recommendations[0],
        "maintenance_recommendations": recommendations,
        "maintenance_priority": priority,
        "estimated_km_to_service": round(max(0.0, estimated_km), 1),
        "oil_service_due": oil_life <= 20,
        "brake_service_due": min(brake_front, brake_rear) <= 3.5 or brake_fluid <= 30,
        "tire_service_due": min(tire_treads) <= 3.0,
        "battery_inspection_due": battery_voltage < 12.2,
    }
    if tuple(event) != TELEMETRY_FIELDS:
        raise RuntimeError("Generated telemetry no longer matches the BigQuery schema order")
    return event


def generate_batch(
    vehicle_ids: list[str], driving_mode: str, count: int, trip_id: str
) -> list[dict[str, Any]]:
    """Generate a bounded batch for a trip, cycling across the selected vehicles."""
    if not vehicle_ids:
        raise ValueError("Select at least one vehicle")
    if count < 1:
        raise ValueError("Event count must be at least one")
    randomizer = random.Random()
    distance = 0.0
    rows: list[dict[str, Any]] = []
    for index in range(count):
        event = generate_event(
            vehicle_ids[index % len(vehicle_ids)],
            driving_mode,
            trip_id=trip_id,
            trip_distance_km=distance,
            odometer_km=24000.0,
            rng=randomizer,
        )
        rows.append(event)
        distance += event["speed_kmh"] / 3600.0
    return rows


def write_local_events(
    events: list[dict[str, Any]], output_dir: Path | None = None
) -> Path:
    """Append events as JSON Lines to a UTC date-partitioned local raw-data file."""
    target_dir = output_dir or RAW_DATA_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    output_path = target_dir / f"vehicle-trips-{datetime.now(timezone.utc):%Y-%m-%d}.jsonl"
    with output_path.open("a", encoding="utf-8") as output_file:
        for event in events:
            output_file.write(json.dumps(event, separators=(",", ":")) + "\n")
    return output_path


@lru_cache(maxsize=1)
def _get_publisher() -> Any:
    from google.cloud import pubsub_v1

    return pubsub_v1.PublisherClient()


def publish_events(
    events: list[dict[str, Any]], project_id: str, topic_name: str
) -> list[str]:
    """Publish trip readings to Pub/Sub using Application Default Credentials."""
    if not project_id or not topic_name:
        raise ValueError("Both project_id and topic_name are required")
    publisher = _get_publisher()
    topic_path = publisher.topic_path(project_id, topic_name)
    futures = [
        publisher.publish(
            topic_path,
            json.dumps(event, separators=(",", ":")).encode("utf-8"),
            vehicle_id=str(event["vehicle_id"]),
            trip_id=str(event["trip_id"]),
            schema_version="vehicle-telemetry-v1",
        )
        for event in events
    ]
    return [future.result(timeout=30) for future in futures]
