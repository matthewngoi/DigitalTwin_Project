-- Schema of the digital twin database (exported 2026-11-26 03:01:07Z)

CREATE TABLE ai_outputs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id TEXT, timestamp TEXT,
        predicted_level_pct REAL, horizon_s INTEGER, warning TEXT, source TEXT);

CREATE TABLE readings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id TEXT, timestamp TEXT,
        level_pct REAL, inflow_lpm REAL, outflow_lpm REAL, pump_on INTEGER,
        aquarium_level_pct REAL, turbidity_pct REAL);

CREATE INDEX idx_ai_outputs_timestamp ON ai_outputs(timestamp);

CREATE INDEX idx_readings_timestamp ON readings(timestamp);
