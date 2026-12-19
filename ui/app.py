"""Customer-facing connected vehicle trip dashboard."""

from __future__ import annotations

import logging
import json
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
import yaml

from src.producer import DRIVING_PROFILES, generate_event, publish_events, write_local_events
from src.security import require_demo_login

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


LOGGER = logging.getLogger(__name__)
CONFIG_PATH = PROJECT_ROOT / "config" / "app.yaml"
CUSTOMER_VEHICLES = ["VEH-101", "VEH-102"]

st.set_page_config(
    page_title="My Vehicle · Live Trip",
    page_icon="🚘",
    layout="wide",
    initial_sidebar_state="collapsed",
)

require_demo_login()


@st.cache_data
def load_config() -> dict[str, Any]:
    """Load app configuration; the customer UI remains available if absent."""
    if not CONFIG_PATH.is_file():
        return {}
    with CONFIG_PATH.open(encoding="utf-8") as config_file:
        data = yaml.safe_load(config_file) or {}
    return data if isinstance(data, dict) else {}


config = load_config()
gcp_config = config.get("gcp", {})
pubsub_config = config.get("pubsub", {})
bq_config = config.get("bq", {})
stream_config = config.get("streaming", {})
PROJECT_ID = str(gcp_config.get("project_id", ""))
TOPIC_NAME = str(pubsub_config.get("topic", "veh-telemetry"))
PUBLISH_MODE = str(pubsub_config.get("mode", "live")).lower()
PUBLISH_INTERVAL_SECONDS = max(1, int(stream_config.get("interval_seconds", 3)))


def init_state() -> None:
    defaults: dict[str, Any] = {
        "trip_running": False,
        "trip_id": None,
        "trip_started_at": None,
        "trip_distance_km": 0.0,
        "odometer_start_km": 24000.0,
        "events": [],
        "messages_emitted": 0,
        "last_event": None,
        "last_error": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def start_trip() -> None:
    """Begin a fresh trip; the live fragment records readings automatically."""
    st.session_state.trip_id = uuid.uuid4().hex
    st.session_state.trip_started_at = datetime.now(timezone.utc).isoformat()
    st.session_state.trip_distance_km = 0.0
    st.session_state.odometer_start_km = 24000.0
    st.session_state.events = []
    st.session_state.messages_emitted = 0
    st.session_state.last_event = None
    st.session_state.last_error = None
    st.session_state.trip_running = True


def stop_trip() -> None:
    """Stop generating new vehicle readings for the active trip."""
    st.session_state.trip_running = False


def publish_reading(event: dict[str, Any]) -> None:
    """Use the deployment's configured sink without exposing it in the portal."""
    if PUBLISH_MODE == "live":
        if not PROJECT_ID:
            raise ValueError("Project is not configured")
        publish_events([event], PROJECT_ID, TOPIC_NAME)
    elif PUBLISH_MODE == "local":
        write_local_events([event])
    else:
        raise ValueError("Unsupported publisher mode")


def make_table_id(project_id: str, dataset: str, table: str) -> str:
    parts = (project_id, dataset, table)
    if not all(re.fullmatch(r"[A-Za-z0-9_-]+", item or "") for item in parts):
        raise ValueError("Invalid BigQuery table configuration")
    return f"{project_id}.{dataset}.{table}"


@st.cache_data(ttl=30, show_spinner=False)
def latest_trust_score(table_id: str, vehicle_id: str) -> pd.DataFrame:
    """Fetch the latest processed trust score, if BigQuery is available."""
    from google.cloud import bigquery

    client = bigquery.Client()
    query = (
        f"SELECT timestamp, trust_score FROM `{table_id}` "
        "WHERE vehicle_id = @vehicle_id ORDER BY timestamp DESC LIMIT 1"
    )
    job = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter("vehicle_id", "STRING", vehicle_id)]
    )
    return client.query(query, job_config=job).to_dataframe(timeout=10)


@st.cache_data(ttl=15, show_spinner=False)
def latest_model_prediction(table_id: str, vehicle_id: str) -> pd.DataFrame:
    """Fetch model output separately from the immutable raw event table."""
    from google.cloud import bigquery

    client = bigquery.Client()
    query = (
        f"SELECT timestamp, model_version, training_source, training_rows, "
        f"validation_macro_f1, predicted_action, predicted_component, model_score, "
        f"class_scores_json FROM `{table_id}` WHERE vehicle_id = @vehicle_id "
        "ORDER BY timestamp DESC LIMIT 1"
    )
    job = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter("vehicle_id", "STRING", vehicle_id)]
    )
    return client.query(query, job_config=job).to_dataframe(timeout=10)


init_state()

st.markdown(
    """
    <style>
      .stApp { background: #f3f6fa; }
      .block-container { max-width: 1440px; padding-top: 1.5rem; }
      .hero { padding: 1.65rem 2rem; border-radius: 22px; color: white;
        background: linear-gradient(115deg, #10243a, #176b87 65%, #20a486);
        margin-bottom: 1.25rem; }
      .hero h1 { margin: 0 0 .35rem; font-size: 2rem; }
      .hero p { margin: 0; color: #dff3f5; }
      div[data-testid="stMetric"] { background: white; padding: 1rem;
        border: 1px solid #e6eaf0; border-radius: 14px; }
      .section-note { color: #667085; font-size: .9rem; }
      .status-live { color: #067647; font-weight: 700; }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <div class="hero">
      <h1>🚘 My Vehicle · Live Trip</h1>
      <p>Your trip details, vehicle condition and helpful maintenance reminders in one place.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

control, _ = st.columns([0.85, 1.6], gap="large")
with control:
    with st.container(border=True):
        st.subheader("Trip")
        selected_vehicle = st.selectbox(
            "My vehicle",
            CUSTOMER_VEHICLES,
            disabled=st.session_state.trip_running,
            key="customer_vehicle",
        )
        selected_profile = st.selectbox(
            "Driving profile",
            list(DRIVING_PROFILES),
            disabled=st.session_state.trip_running,
            key="customer_profile",
        )
        start_col, stop_col = st.columns(2)
        start_col.button(
            "Start trip",
            type="primary",
            use_container_width=True,
            disabled=st.session_state.trip_running,
            on_click=start_trip,
        )
        stop_col.button(
            "End trip",
            use_container_width=True,
            disabled=not st.session_state.trip_running,
            on_click=stop_trip,
        )
        if st.session_state.trip_running:
            st.success("Trip in progress · vehicle updates are recording automatically.")
        else:
            st.caption("Start a trip to begin recording your vehicle updates.")
        st.caption("You can end the trip at any time.")

@st.fragment(run_every=f"{PUBLISH_INTERVAL_SECONDS}s")
def live_vehicle_panel() -> None:
    """Record one reading per interval while the customer's trip is active."""
    if st.session_state.trip_running:
        vehicle_id = st.session_state.get("customer_vehicle", CUSTOMER_VEHICLES[0])
        driving_mode = st.session_state.get("customer_profile", DRIVING_PROFILES[0])
        try:
            event = generate_event(
                vehicle_id,
                driving_mode,
                trip_id=str(st.session_state.trip_id),
                trip_distance_km=float(st.session_state.trip_distance_km),
                odometer_km=float(st.session_state.odometer_start_km),
            )
            publish_reading(event)
            st.session_state.last_event = event
            st.session_state.events = (st.session_state.events + [event])[-300:]
            st.session_state.messages_emitted += 1
            st.session_state.trip_distance_km += float(event["speed_kmh"]) * PUBLISH_INTERVAL_SECONDS / 3600
            st.session_state.last_error = None
        except Exception as exc:
            LOGGER.exception("Unable to record customer trip update")
            st.session_state.trip_running = False
            st.session_state.last_error = str(exc)

    if st.session_state.last_error:
        st.error("We couldn't record this trip right now. Please try again or contact support.")

    st.subheader("Trip overview")
    elapsed_minutes = 0.0
    if st.session_state.trip_started_at:
        try:
            started = datetime.fromisoformat(st.session_state.trip_started_at)
            elapsed_minutes = max(
                0.0, (datetime.now(timezone.utc) - started).total_seconds() / 60
            )
        except ValueError:
            pass
    overview_cols = st.columns(4)
    overview_cols[0].metric(
        "Trip status", "In progress" if st.session_state.trip_running else "Ended"
    )
    overview_cols[1].metric("Trip distance", f"{st.session_state.trip_distance_km:.2f} km")
    overview_cols[2].metric("Duration", f"{elapsed_minutes:.1f} min")
    overview_cols[3].metric("Vehicle updates", st.session_state.messages_emitted)

    event = st.session_state.last_event
    if not event:
        st.info("Your live vehicle details will appear here after the first trip update.")
        return

    st.subheader("Live vehicle details")
    primary_cols = st.columns(5)
    primary_cols[0].metric("Speed", f"{event['speed_kmh']:.1f} km/h")
    primary_cols[1].metric("Engine", f"{event['engine_rpm']:.0f} rpm")
    primary_cols[2].metric("Engine temperature", f"{event['engine_temperature_c']:.1f} °C")
    primary_cols[3].metric("Fuel", f"{event['fuel_level_pct']:.0f}%")
    primary_cols[4].metric("Vehicle health", f"{event['vehicle_health_score']:.0f}%")

    component_cols = st.columns(5)
    component_cols[0].metric("Engine health", f"{event['engine_health_score']:.0f}%")
    component_cols[1].metric("Oil life", f"{event['oil_life_pct']:.0f}%")
    component_cols[2].metric("Brake health", f"{event['brake_health_score']:.0f}%")
    component_cols[3].metric("Tyre health", f"{event['tire_health_score']:.0f}%")
    component_cols[4].metric("Battery health", f"{event['battery_health_score']:.0f}%")

    st.caption(
        "The reading also carries a rule-based source estimate; the trained classifier output below "
        "is written to a separate table."
    )

    st.subheader("Trained maintenance model · separate prediction record")
    prediction_table = bq_config.get("tables", {}).get("predictions", "maintenance_predictions")
    try:
        prediction_table_id = make_table_id(
            PROJECT_ID, str(bq_config.get("dataset", "")), str(prediction_table)
        )
        prediction_frame = latest_model_prediction(prediction_table_id, vehicle_id)
        if prediction_frame.empty:
            st.info("No model result yet. It appears after the Pub/Sub subscriber processes a reading.")
        else:
            prediction = prediction_frame.iloc[0]
            prediction_cols = st.columns(3)
            prediction_cols[0].metric("Model suggestion", str(prediction["predicted_action"]))
            prediction_cols[1].metric("Component", str(prediction["predicted_component"]))
            prediction_cols[2].metric(
                "Classifier score · uncalibrated",
                f"{float(prediction['model_score']) * 100:.1f}%",
            )
            source = str(prediction["training_source"])
            if source.startswith("synthetic_demo"):
                st.warning(
                    "This model was trained on synthetic demonstration labels. It is not validated "
                    "for real vehicle maintenance decisions."
                )
            st.caption(
                f"Model {prediction['model_version']} · training source {source} · "
                f"training rows {int(prediction['training_rows'])} · "
                f"synthetic/holdout macro-F1 {float(prediction['validation_macro_f1']):.3f}"
            )
            with st.expander("Per-action model scores"):
                st.json(json.loads(str(prediction["class_scores_json"])))
    except Exception:
        LOGGER.info("Separate model prediction table is not available yet", exc_info=True)
        st.caption("Model predictions will appear when the subscriber and BigQuery table are ready.")

    st.subheader("Trip activity")
    trip_events = st.session_state.events
    if trip_events:
        chart = pd.DataFrame(trip_events).set_index("timestamp")
        chart.index = pd.to_datetime(chart.index, errors="coerce")
        chart = chart[["speed_kmh", "engine_rpm", "engine_temperature_c"]].rename(
            columns={
                "speed_kmh": "Speed (km/h)",
                "engine_rpm": "Engine RPM",
                "engine_temperature_c": "Engine temp (°C)",
            }
        )
        st.line_chart(chart, use_container_width=True)
        latest = trip_events[-1]
        st.map(pd.DataFrame([{"latitude": latest["latitude"], "longitude": latest["longitude"]}]))

    with st.expander("Engine, oil, brakes and tyre details", expanded=True):
        sensor_cols = st.columns(4)
        sensor_cols[0].markdown(
            "**Engine & cooling**\n\n"
            f"RPM: {event['engine_rpm']:.0f}\n\n"
            f"Load: {event['engine_load_pct']:.0f}%\n\n"
            f"Coolant: {event['coolant_temperature_c']:.1f} °C · {event['coolant_level_pct']:.0f}%"
        )
        sensor_cols[1].markdown(
            "**Oil & fuel**\n\n"
            f"Oil pressure: {event['oil_pressure_kpa']:.0f} kPa\n\n"
            f"Oil temperature: {event['oil_temperature_c']:.1f} °C\n\n"
            f"Oil life: {event['oil_life_pct']:.0f}% · Fuel: {event['fuel_level_pct']:.0f}%"
        )
        sensor_cols[2].markdown(
            "**Brakes**\n\n"
            f"Front pads: {event['brake_pad_front_mm']:.1f} mm\n\n"
            f"Rear pads: {event['brake_pad_rear_mm']:.1f} mm\n\n"
            f"Brake fluid: {event['brake_fluid_level_pct']:.0f}% · Pressure: {event['brake_pressure_bar']:.1f} bar"
        )
        sensor_cols[3].markdown(
            "**Tyres**\n\n"
            f"Pressure FL/FR: {event['tire_pressure_front_left_psi']:.1f} / {event['tire_pressure_front_right_psi']:.1f} psi\n\n"
            f"Pressure RL/RR: {event['tire_pressure_rear_left_psi']:.1f} / {event['tire_pressure_rear_right_psi']:.1f} psi\n\n"
            f"Tread FL/FR/RL/RR: {event['tire_tread_front_left_mm']:.1f} / {event['tire_tread_front_right_mm']:.1f} / {event['tire_tread_rear_left_mm']:.1f} / {event['tire_tread_rear_right_mm']:.1f} mm"
        )
        st.caption(f"Average tyre temperature: {event['tire_temperature_avg_c']:.1f} °C")

    st.caption(
        f"Last vehicle update: {event['timestamp']} · Odometer: {event['odometer_km']:.2f} km · "
        f"Battery: {event['battery_voltage_v']:.2f} V · Gear: {event['gear_position']}"
    )
    st.caption(
        "Maintenance reminders are estimates from simulated sensor readings, not a mechanical diagnosis."
    )


live_vehicle_panel()

st.subheader("Vehicle trust score")
trust_table = bq_config.get("tables", {}).get("trust", "trust_scores")
try:
    trust_table_id = make_table_id(
        PROJECT_ID, str(bq_config.get("dataset", "")), str(trust_table)
    )
    trust_frame = latest_trust_score(trust_table_id, selected_vehicle)
    if not trust_frame.empty:
        score = float(trust_frame.iloc[0]["trust_score"])
        if score <= 1:
            score *= 100
        tier = "High" if score >= 80 else "Medium" if score >= 60 else "Low"
        score_col, tier_col, note_col = st.columns([1, 1, 2])
        score_col.metric("Processed trust score", f"{score:.1f}%")
        tier_col.metric("Trust tier", tier)
        note_col.caption("Updated after the data-quality pipeline processes your trip readings.")
    else:
        st.caption("A processed trust score will appear here after your first trip readings are analyzed.")
except Exception:
    LOGGER.info("BigQuery trust score is not available yet", exc_info=True)
    st.caption("Processed trip insights are not available yet; live vehicle details remain visible.")
