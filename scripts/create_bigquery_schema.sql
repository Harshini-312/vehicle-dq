-- Expanded, event-time-partitioned vehicle telemetry schema.
-- This creates v2 tables so the original 12-column tables remain untouched.
-- Dataset location must match config/app.yaml (asia-south1 by default).

CREATE SCHEMA IF NOT EXISTS `h20011994.veh_dq`
OPTIONS(location = "asia-south1");

CREATE TABLE IF NOT EXISTS `h20011994.veh_dq.raw_data_v2` (
  event_id STRING NOT NULL,
  trip_id STRING NOT NULL,
  vehicle_id STRING NOT NULL,
  timestamp TIMESTAMP NOT NULL,
  latitude FLOAT64,
  longitude FLOAT64,
  speed_kmh FLOAT64,
  acceleration_mps2 FLOAT64,
  odometer_km FLOAT64,
  trip_distance_km FLOAT64,
  engine_rpm FLOAT64,
  engine_load_pct FLOAT64,
  engine_temperature_c FLOAT64,
  coolant_temperature_c FLOAT64,
  coolant_level_pct FLOAT64,
  oil_pressure_kpa FLOAT64,
  oil_temperature_c FLOAT64,
  oil_life_pct FLOAT64,
  fuel_level_pct FLOAT64,
  battery_voltage_v FLOAT64,
  gear_position INT64,
  throttle_position_pct FLOAT64,
  brake_pressure_bar FLOAT64,
  brake_fluid_level_pct FLOAT64,
  brake_pad_front_mm FLOAT64,
  brake_pad_rear_mm FLOAT64,
  tire_pressure_front_left_psi FLOAT64,
  tire_pressure_front_right_psi FLOAT64,
  tire_pressure_rear_left_psi FLOAT64,
  tire_pressure_rear_right_psi FLOAT64,
  tire_tread_front_left_mm FLOAT64,
  tire_tread_front_right_mm FLOAT64,
  tire_tread_rear_left_mm FLOAT64,
  tire_tread_rear_right_mm FLOAT64,
  tire_temperature_avg_c FLOAT64,
  engine_health_score FLOAT64,
  oil_health_score FLOAT64,
  brake_health_score FLOAT64,
  tire_health_score FLOAT64,
  battery_health_score FLOAT64,
  vehicle_health_score FLOAT64,
  predicted_component STRING,
  maintenance_prediction STRING,
  maintenance_recommendations ARRAY<STRING>,
  maintenance_priority STRING,
  estimated_km_to_service FLOAT64,
  oil_service_due BOOL,
  brake_service_due BOOL,
  tire_service_due BOOL,
  battery_inspection_due BOOL
)
PARTITION BY DATE(timestamp)
CLUSTER BY vehicle_id, trip_id
OPTIONS(description = "Raw vehicle trip readings partitioned by event timestamp.");

CREATE TABLE IF NOT EXISTS `h20011994.veh_dq.clean_data_v2` (
  event_id STRING NOT NULL,
  trip_id STRING NOT NULL,
  vehicle_id STRING NOT NULL,
  timestamp TIMESTAMP NOT NULL,
  latitude FLOAT64,
  longitude FLOAT64,
  speed_kmh FLOAT64,
  acceleration_mps2 FLOAT64,
  odometer_km FLOAT64,
  trip_distance_km FLOAT64,
  engine_rpm FLOAT64,
  engine_load_pct FLOAT64,
  engine_temperature_c FLOAT64,
  coolant_temperature_c FLOAT64,
  coolant_level_pct FLOAT64,
  oil_pressure_kpa FLOAT64,
  oil_temperature_c FLOAT64,
  oil_life_pct FLOAT64,
  fuel_level_pct FLOAT64,
  battery_voltage_v FLOAT64,
  gear_position INT64,
  throttle_position_pct FLOAT64,
  brake_pressure_bar FLOAT64,
  brake_fluid_level_pct FLOAT64,
  brake_pad_front_mm FLOAT64,
  brake_pad_rear_mm FLOAT64,
  tire_pressure_front_left_psi FLOAT64,
  tire_pressure_front_right_psi FLOAT64,
  tire_pressure_rear_left_psi FLOAT64,
  tire_pressure_rear_right_psi FLOAT64,
  tire_tread_front_left_mm FLOAT64,
  tire_tread_front_right_mm FLOAT64,
  tire_tread_rear_left_mm FLOAT64,
  tire_tread_rear_right_mm FLOAT64,
  tire_temperature_avg_c FLOAT64,
  engine_health_score FLOAT64,
  oil_health_score FLOAT64,
  brake_health_score FLOAT64,
  tire_health_score FLOAT64,
  battery_health_score FLOAT64,
  vehicle_health_score FLOAT64,
  predicted_component STRING,
  maintenance_prediction STRING,
  maintenance_recommendations ARRAY<STRING>,
  maintenance_priority STRING,
  estimated_km_to_service FLOAT64,
  oil_service_due BOOL,
  brake_service_due BOOL,
  tire_service_due BOOL,
  battery_inspection_due BOOL
)
PARTITION BY DATE(timestamp)
CLUSTER BY vehicle_id, trip_id
OPTIONS(description = "Validated vehicle trip readings partitioned by event timestamp.");

-- Model outputs are stored separately. Do not add these columns to either raw table.
CREATE TABLE IF NOT EXISTS `h20011994.veh_dq.maintenance_predictions` (
  prediction_id STRING NOT NULL,
  event_id STRING NOT NULL,
  trip_id STRING NOT NULL,
  vehicle_id STRING NOT NULL,
  timestamp TIMESTAMP NOT NULL,
  model_version STRING NOT NULL,
  training_source STRING NOT NULL,
  training_rows INT64 NOT NULL,
  validation_macro_f1 FLOAT64,
  predicted_action STRING NOT NULL,
  predicted_component STRING NOT NULL,
  model_score FLOAT64,
  class_scores_json STRING,
  feature_importances_json STRING
)
PARTITION BY DATE(timestamp)
CLUSTER BY vehicle_id, trip_id
OPTIONS(description = "Maintenance model inference outputs separate from source telemetry.");

-- Daily pipeline metric tables.
CREATE TABLE IF NOT EXISTS `h20011994.veh_dq.dq_metrics` (
  run_id STRING NOT NULL,
  timestamp TIMESTAMP NOT NULL,
  total_rows INT64,
  null_percentage FLOAT64,
  duplicate_percentage FLOAT64,
  range_failure_percentage FLOAT64,
  data_quality_score FLOAT64
)
PARTITION BY DATE(timestamp)
CLUSTER BY run_id
OPTIONS(description = "Daily raw-to-clean data quality validation metrics.");

CREATE TABLE IF NOT EXISTS `h20011994.veh_dq.drift_metrics` (
  run_id STRING NOT NULL,
  timestamp TIMESTAMP NOT NULL,
  drifted_columns STRING,
  drift_share FLOAT64,
  schema_drift BOOL,
  drift_score FLOAT64
)
PARTITION BY DATE(timestamp)
CLUSTER BY run_id
OPTIONS(description = "Baseline drift report metrics generated by the batch pipeline.");

CREATE TABLE IF NOT EXISTS `h20011994.veh_dq.anom_metrics` (
  run_id STRING NOT NULL,
  timestamp TIMESTAMP NOT NULL,
  vehicle_id STRING,
  anomaly_score FLOAT64,
  is_anomaly BOOL
)
PARTITION BY DATE(timestamp)
CLUSTER BY vehicle_id, run_id
OPTIONS(description = "Telemetry anomaly scores for batch evaluation.");

CREATE TABLE IF NOT EXISTS `h20011994.veh_dq.trust_scores` (
  run_id STRING NOT NULL,
  timestamp TIMESTAMP NOT NULL,
  vehicle_id STRING NOT NULL,
  data_quality_score FLOAT64,
  drift_score FLOAT64,
  anomaly_score FLOAT64,
  trust_score FLOAT64
)
PARTITION BY DATE(timestamp)
CLUSTER BY vehicle_id, run_id
OPTIONS(description = "Composite 0-100 vehicle telemetry reliability score.");

CREATE TABLE IF NOT EXISTS `h20011994.veh_dq.model_registry` (
  model_version STRING NOT NULL,
  model_name STRING NOT NULL,
  training_source STRING NOT NULL,
  training_rows INT64,
  validation_macro_f1 FLOAT64,
  trained_at TIMESTAMP,
  artifact_hash STRING,
  status STRING,
  registered_at TIMESTAMP
)
PARTITION BY DATE(registered_at)
CLUSTER BY model_name, status
OPTIONS(description = "AI model versions, provenance and deployment status.");

-- Human-reviewed AI-agent summaries. The agent is read-only and cannot execute
-- infrastructure or vehicle actions; every recommendation is explicitly flagged.
CREATE TABLE IF NOT EXISTS `h20011994.veh_dq.ai_agent_insights` (
  insight_id STRING NOT NULL,
  run_id STRING NOT NULL,
  generated_at TIMESTAMP NOT NULL,
  agent_name STRING NOT NULL,
  agent_mode STRING NOT NULL,
  summary STRING NOT NULL,
  recommendations_json STRING NOT NULL,
  risk_level STRING NOT NULL,
  human_review_required BOOL NOT NULL
)
PARTITION BY DATE(generated_at)
CLUSTER BY run_id, risk_level
OPTIONS(description = "Advisory AI insights linked to a pipeline run; human review required.");
