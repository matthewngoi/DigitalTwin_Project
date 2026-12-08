# Digital Twin of an Aquarium Filter and Pump

A **simulation-driven digital twin prototype** built for Digital Twin Project 2 (UTP). A Python simulator
streams the state of an aquarium, its filter chamber and a return pump over MQTT. A processing service
validates and stores every reading in SQLite, predicts the filter level 60 s ahead with a random forest
model, and raises overflow and low-level warnings. An NVIDIA Omniverse application (Kit App Template with a
custom extension) displays the live state, the prediction, a trend and the warnings.

> No physical tank is used. All data comes from the simulator in `backend/twin_model.py`.
> Results say nothing about the behaviour of a real aquarium.

## How it fits together

```
Simulator --> MQTT broker (Mosquitto) --> Processing service --> SQLite (+ backup service)
                    |                          |  (validate, store, predict, warn)
                    |  <-- AI result ----------+
                    v                          ^
          Omniverse extension --- history over HTTP (/history, /stats)
```

The architecture diagram is Figure 1 in the report.

## Requirements

- Windows with **Docker Desktop** (Compose v2) and **Git**.
- To train the model or run the tests outside Docker: **Python 3.12 or newer**, then
  `pip install -r backend/requirements.txt` (and `matplotlib` for the training plot).
- Omniverse application: see the section on `kit_app/` below.

Tested with: Windows 11 Version 26H2, Docker Desktop 29.10.1, Python 3.14.5 on the development
laptop and `python:3.12-slim` inside the containers.

## Quick start (backend)

```powershell
git clone <repository-url>
cd DigitalTwin_Project
docker compose up -d --build
docker compose ps
```

After about 30 seconds `docker compose ps` shows the broker and the processor as `healthy`.
Then open:

- http://localhost:8000/stats?minutes=5  (aggregates)
- http://localhost:8000/history?minutes=5  (stored readings and predictions)

Stop everything with `docker compose down` (the database is kept in the Docker volume `twin-data`).

### Launch order

`docker compose up -d` starts the services in this order, each waiting for the previous one to be healthy:

1. `mosquitto` (MQTT broker)
2. `processor` (processing service, loads the model, serves the HTTP endpoints)
3. `simulator` and `backup` (both wait for the processor)

Then start the Omniverse application (see below).

### Services, ports and topics

| Service | Container | Port | Purpose |
|---|---|---|---|
| MQTT broker | twin-mosquitto | 1883 | Message bus (no authentication, local use only) |
| Processing service | twin-processor | 8000 | Validation, SQLite storage, prediction, `/history` and `/stats` |
| Simulator | twin-simulator | none | Publishes one state message per second |
| Backup | twin-backup | none | Backs up the database every 10 minutes into `backups/` |

| Topic | Published by | Content |
|---|---|---|
| `twin/tank_01/state` | simulator | Sensor state, JSON, 1 Hz, QoS 0 |
| `twin/tank_01/ai` | processing service | Prediction and warning, JSON, QoS 0 |

### Choosing the scenario

```powershell
$env:SCENARIO="overflow_surge"; $env:SPEED="10"
docker compose up -d --force-recreate simulator
Remove-Item Env:SCENARIO, Env:SPEED     # back to normal speed and the normal scenario next time
```

| Scenario | What happens |
|---|---|
| `normal` | The filter cycles between about 30 and 70 percent as the pump switches |
| `overflow_surge` | The drain flow jumps up, the filter overflows and the aquarium loses water |
| `overflow_ramp` | The drain flow rises gradually (used as the held-out scenario for the model) |
| `underflow_clog` | The intake clogs and the pump keeps running, so the filter runs dry and the water gets dirtier |

`SPEED` is the number of simulated seconds per real second (1 is real time).

## Message formats

State message (`twin/tank_01/state`):

```json
{"asset_id":"tank_01","timestamp":"2026-11-24T10:00:00Z","level_pct":62.0,"inflow_lpm":4.2,
 "outflow_lpm":2.0,"pump_on":true,"aquarium_level_pct":78.5,"turbidity_pct":12.0}
```

| Field | Unit | Valid range | Meaning |
|---|---|---|---|
| asset_id | none | `tank_01` | The asset |
| timestamp | UTC, ISO 8601 | valid time ending in Z | Time of the reading |
| level_pct | % | 0 to 100 | Filter chamber water level |
| inflow_lpm | L/min | 0 to 20 | Flow from the aquarium into the filter (drain pipe) |
| outflow_lpm | L/min | 0 to 20 | Flow out of the filter through the pump and return pipe |
| pump_on | true or false | | Return pump state |
| aquarium_level_pct | % | 0 to 100 | Aquarium water level |
| turbidity_pct | % | 0 to 100 | Water dirtiness (modelled; rises on an accelerated timescale) |

AI message (`twin/tank_01/ai`):

```json
{"asset_id":"tank_01","timestamp":"2026-11-24T10:00:00Z","predicted_level_pct":71.5,"horizon_s":60,"warning":"none"}
```

`predicted_level_pct` is the predicted filter level `horizon_s` seconds after `timestamp`. `warning` is
`none`, `overflow_risk` (prediction of 85 percent or more) or `low_level_risk` (prediction of 10 percent or less).
Messages that are malformed or out of range are rejected and logged, never stored.

## HTTP endpoints (processing service)

- `GET /history?minutes=10` returns the stored readings with their predictions, oldest first.
- `GET /stats?minutes=10` returns the aggregates: rolling 60 s mean of the filter level, mean and maximum
  filter level, maximum turbidity, minimum aquarium level and the number of warnings raised.

`minutes` must be a number above 0 and up to 1440, otherwise the service answers 400.

## Data, model and evaluation

```powershell
python backend\generate_dataset.py    # 60 simulated runs, 108,000 rows -> backend\dataset\training_data.csv
python backend\train_model.py         # trains and evaluates; writes backend\model\level_model.joblib and docs\ai_evaluation.json
```

- Task: predict the filter level 60 s ahead from the last 30 readings (7 features).
- Models: persistence baseline, linear regression and a random forest (60 trees).
- Split: by whole simulation run, about 20 percent of each scenario for testing; `overflow_ramp` is held out completely.
- Result (MAE in percentage points): test runs 1.36 for the random forest against 7.85 for persistence;
  held-out scenario 2.50 against 6.53. Details are in `docs/ai_evaluation.json` and the report.

## Database

SQLite file `/data/twin.db` inside the processor container (Docker volume `twin-data`). Tables:
`readings` (the 8 state values) and `ai_outputs` (prediction, horizon, warning and whether the model or the
warm-up fallback produced it), both indexed on `timestamp`.

Tools (run in the processor container, files appear in the `backups` folder of the project):

```powershell
docker compose exec processor python db_tools.py schema      # database_schema.sql
docker compose exec processor python db_tools.py sample 300  # sample_twin.db and sample_*.csv (newest 300 rows)
docker compose exec processor python db_tools.py backup      # one backup now
```

The `backup` service also makes a consistent backup every 10 minutes and keeps the newest 5
(`backups/twin_backup_*.db`).

Restore a backup:

```powershell
docker compose stop processor backup
docker compose cp backups/twin_backup_YYYYMMDD_HHMMSS.db processor:/data/twin.db
docker compose start processor backup
```

## Tests

```powershell
python backend\run_tests.py
```

38 tests: unit tests for message validation, the simulator physics, the prediction features and the
database tools; integration tests for the whole data path (storage, prediction, warnings, invalid input,
stream gaps, history, restart); and a regression check of the saved model. Results are saved to
`docs/test_log.txt`. Run it after every change to the simulator, features or model.

## Omniverse application (`kit_app/`)

TODO (Omniverse team member): Kit version, Kit App Template release or commit, operating system, GPU,
dependencies, how to launch the application, the name of the custom extension, and how it connects
(MQTT broker `localhost:1883`, history endpoint `http://localhost:8000`). Describe the USD scene
(prim hierarchy and the mapping of each state field to a prim attribute or UI field), the stale or
disconnected status and how the data-to-display delay was measured.

## Repository layout

```
docker-compose.yml        services, ports, health checks, volumes
backend/                  simulator, processing service, model training, database tools, tests
  twin_model.py           shared simulation physics
  simulator.py            publishes the state over MQTT
  processor.py            validation, SQLite, prediction, HTTP endpoints
  generate_dataset.py     multi-run training data
  train_model.py          training and evaluation
  db_tools.py             schema export, backup, sample
  model/                  trained model
  dataset/                training data
  tests/, run_tests.py    unit, integration and regression tests
  mosquitto/              broker configuration
kit_app/                  Omniverse application and extension
docs/                     report figures, screenshots, evaluation results, test log
backups/                  schema, sample database and backups
```

## Limitations

- The data is synthetic; the model has not been validated on a physical aquarium.
- Turbidity rises on a deliberately accelerated timescale (minutes instead of hours or days) so the effect is
  visible in a short demonstration.
- The aquarium is never topped up, so spilled water is lost permanently.
- The MQTT broker has no authentication and the deployment is local only.
- The random forest output is piecewise constant, which gives plateaus in the forecast.

## Authors and contributions

Matthew Ngoi En You(24000067):
Backend Simulator, MQTT/HTTP Processing, SQLite Storage & AI Model

Putera Alif Idris bin Fadzillah Suhaimi(24000762):
OpenUSD 3D Scene, Omniverse Kit Extension, UI Visualization & Parser Tests
