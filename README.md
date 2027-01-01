# CityFlow

CityFlow is an intelligent urban mobility platform for traffic forecasting, congestion analysis, routing and simulation. The pilot city is Thrissur, Kerala, India, and the city is set through configuration.

The current release provides an Overview page with an interactive city map, current weather and air quality, 24-hour forecast charts and system status, a Traffic Analytics page with historical freeway speeds from the San Francisco Bay Area, a Forecast Center that replays speed forecasts for past times in the same region, an Incident Center with alerts of unusual traffic in historical and in simulated data, a Road Network page with the drivable roads of the pilot city, a Route Planner that compares routes by car on these roads, a City Traffic page with a simulated weekday in the city centre, a Digital Twin that closes roads in this simulation and compares the traffic, and a Signals page that compares traffic signal plans in the same simulation. It is backed by an API with PostGIS and Redis. The mobility modules are listed under [Roadmap](#roadmap).

## Architecture

```text
Browser ── Next.js frontend (port 3000)
   │
   ├────── OpenFreeMap (map style and tiles)
   │
   └────── FastAPI backend (port 8000)
              ├── PostgreSQL with PostGIS (host port 5433)
              ├── Redis (host port 6379)
              └── Open-Meteo (weather and air quality)

Simulation worker ── Redis (queue), PostgreSQL (results) and Eclipse SUMO
```

The frontend and backend run directly on the host. Docker Compose runs PostgreSQL and Redis. See [docs/architecture.md](docs/architecture.md) for details.

## Tech stack

| Area | Technology |
| --- | --- |
| Frontend | Next.js (App Router), React, TypeScript, Tailwind CSS, MapLibre GL JS, Recharts, Lucide icons |
| Backend | Python 3.12, FastAPI, Pydantic, HTTPX2, Shapely |
| Data pipeline | Python 3.12, pandas, PyArrow, Shapely, igraph, SQLAlchemy, Alembic |
| Forecasting | Python 3.12, scikit-learn, LightGBM, XGBoost, Optuna, MLflow |
| Neural networks | Python 3.12, PyTorch |
| Simulation | Python 3.12, Eclipse SUMO, NumPy, pandas, igraph |
| Data services | PostgreSQL 17 with PostGIS 3.5, Redis 8 |
| Testing | Pytest, Vitest, Testing Library |

## Setup

Requirements: Python 3.12, Node.js 22 or later, and Docker Desktop. Commands are for PowerShell and start from the project root.

1. Create the environment file, then set `POSTGRES_PASSWORD` in it.

   ```powershell
   Copy-Item .env.example .env
   ```

2. Install the backend.

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
   ```

   `backend\requirements.txt` holds the runtime packages alone.

3. Install the frontend.

   ```powershell
   npm.cmd --prefix frontend ci
   ```

   The IBM Plex Sans font is downloaded when the frontend is built and then served by the application, so a build needs an internet connection.

PostgreSQL applies `POSTGRES_PASSWORD` only when its volume is first created. Changing the variable later does not change the password of an existing database.

## Running

Start PostgreSQL and Redis:

```powershell
docker compose up -d --wait
```

Start the backend:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --reload-dir backend
```

Start the frontend in a second terminal:

```powershell
npm.cmd --prefix frontend run dev
```

| Address | Content |
| --- | --- |
| http://localhost:3000 | Web application |
| http://127.0.0.1:8000/docs | Interactive API reference |
| http://127.0.0.1:8000/api/v1/health/ready | PostgreSQL and Redis status |

Stop PostgreSQL and Redis with `docker compose down`. The database volume is kept.

## Configuration

All settings live in `.env` at the project root and are described in [.env.example](.env.example). To use another city, change the `CITY_*` variables, including `CITY_TIMEZONE`, and restart the backend.

The Open-Meteo addresses, request timeout and cache duration are set by the `OPEN_METEO_*` and `LIVE_DATA_CACHE_SECONDS` variables. The defaults need no API key. The web application refreshes its data at the same interval as the cache duration. `ANALYTICS_CACHE_SECONDS` and `ANALYTICS_TIMEOUT_SECONDS` apply to traffic analytics, forecasts and the road network. `NETWORK_RADIUS_KM` sets the size of the road network. `ROUTING_SNAP_LIMIT_M` and `ROUTING_TIMEOUT_SECONDS` limit route requests.

## Traffic data

`data_pipeline/` downloads, checks, cleans and stores PEMS-BAY, a historical dataset of freeway speeds from the San Francisco Bay Area. It does not describe Thrissur and contains no vehicle counts. The pipeline has its own virtual environment:

```powershell
py -3.12 -m venv .venv-pipeline
.\.venv-pipeline\Scripts\python.exe -m pip install -r data_pipeline\requirements-dev.txt
.\.venv-pipeline\Scripts\python.exe -m data_pipeline run
```

PostgreSQL must be running. The Traffic Analytics page at http://localhost:3000/analytics shows the results and needs this step first. See [docs/data-pipeline.md](docs/data-pipeline.md) for the separate stages, cleaning rules, definitions and limitations.

## Road network

The roads of the city come from OpenStreetMap. With the environment of the data pipeline installed and PostgreSQL running, this command downloads them once, builds a directed graph of junctions and segments, and loads it into PostGIS:

```powershell
.\.venv-pipeline\Scripts\python.exe -m data_pipeline network
```

The Road Network page at http://localhost:3000/network shows the result. Most speeds and lane counts are not mapped in OpenStreetMap. They are filled with assumptions and marked as such. See [docs/road-network.md](docs/road-network.md) for the method, assumptions, checks and limitations. Run the command again after changing the city or the radius.

## Route planning

The Route Planner at http://localhost:3000/routes needs the road network. It finds the fastest, the shortest or the route with the lowest estimated CO₂, offers up to two alternatives, and shows what closing a road changes. Times are estimates without live traffic. See [docs/routing.md](docs/routing.md) for the method, assumptions, checks and limitations.

After an update from a version without the Route Planner, install the backend packages and run `data_pipeline network` once more. It adds gates, signals and turn restrictions from the saved extract without a new download.

## Speed forecasting

`forecasting/` trains and evaluates models that forecast freeway speeds 15 to 120 minutes ahead from the PEMS-BAY data. They are trained on Bay Area freeways, and are not validated for Thrissur. The package has its own virtual environment and needs the output of the data pipeline:

```powershell
py -3.12 -m venv .venv-forecasting
.\.venv-forecasting\Scripts\python.exe -m pip install -r forecasting\requirements-dev.txt
.\.venv-forecasting\Scripts\python.exe -m forecasting run
```

A complete run takes several hours and can be interrupted and continued.

The Forecast Center at http://localhost:3000/forecasts shows what a trained model would have forecast at past times of the test period, next to the speeds observed afterwards. It is a historical replay, not a live service. Load the forecasts into PostgreSQL first, which takes about two minutes and 290 MB:

```powershell
.\.venv-forecasting\Scripts\python.exe -m forecasting replay
```

This loads the forecasts of XGBoost. The page shows the model that was loaded last. At present the Transformer described under [Neural networks](#neural-networks) is the preferred model.

See [docs/forecasting.md](docs/forecasting.md) for the method and results and [docs/model-card.md](docs/model-card.md) for the intended use and limitations.

`forecasting levels` scores the same forecasts by congestion level and takes about 15 seconds.

### Neural networks

`deep_learning/` trains a GRU, a temporal convolutional network and a small Transformer on the same windows and compares them with the models above. It has its own virtual environment and needs a finished run of `forecasting`:

```powershell
py -3.12 -m venv .venv-deeplearning
.\.venv-deeplearning\Scripts\python.exe -m pip install -r deep_learning\requirements-dev.txt
.\.venv-deeplearning\Scripts\python.exe -m deep_learning run
.\.venv-deeplearning\Scripts\python.exe -m deep_learning replay
```

`run` takes several hours on a laptop processor. It saves a checkpoint after every epoch and continues from there when it is repeated. `replay` stores the forecasts of the chosen network and the comparison of all models for the Forecast Center, and needs about 285 MB. The Transformer had a clearly lower average error than XGBoost on the validation period, by 1.8%, so its forecasts are shown. See [docs/deep-learning.md](docs/deep-learning.md) for the method, the results and the choice of the model.

## Traffic simulation

`simulation/` simulates a weekday from 06:00 to 22:00 around Swaraj Round with [Eclipse SUMO](https://eclipse.dev/sumo/). There are no traffic counts for the city, so the traffic follows documented assumptions, some of them adjusted to a speed survey from 2004. **The results are not measurements.** The package has its own virtual environment, which includes SUMO, and needs the road network in PostgreSQL:

```powershell
py -3.12 -m venv .venv-simulation
.\.venv-simulation\Scripts\python.exe -m pip install -r simulation\requirements-dev.txt
.\.venv-simulation\Scripts\python.exe -m simulation run
```

A complete run takes about 25 minutes on a laptop with eight cores and starts with a short test that estimates the time. The City Traffic page at http://localhost:3000/city-traffic shows the results. All assumptions are in [simulation/assumptions.toml](simulation/assumptions.toml). See [docs/simulation.md](docs/simulation.md) for the method, results, problems and limitations.

## Digital Twin

The Digital Twin at http://localhost:3000/digital-twin closes roads in the simulation and compares the traffic with and without the closure. It needs the simulation above, PostgreSQL and Redis. The simulations run in a separate worker, not in the API. Start it from the project root and leave its window open:

```powershell
.\.venv-simulation\Scripts\python.exe -m simulation worker
```

If the virtual environment is older than this page, install `simulation\requirements-dev.txt` again first. `simulation examples` adds two example scenarios at both demand levels to the queue.

The results show what happens in the simulation and must not be used to plan a closure. Emergency vehicle access is not modelled. See [docs/digital-twin.md](docs/digital-twin.md) for the demand levels, the method, the results of the examples and the limitations.

## Signals

The Signals page at http://localhost:3000/signals compares four signal plans at four junctions of the simulation: the default plan of the network tool, a fixed plan calculated with Webster's method, a vehicle-actuated plan and a max-pressure plan. Two junctions have signals that are mapped in OpenStreetMap. The signals at the other two are hypothetical and do not exist. Real signal timings are unknown.

The page shows stored results and never starts a simulation. Calculate and load them once, after `simulation run`:

```powershell
.\.venv-simulation\Scripts\python.exe -m simulation signals-test
.\.venv-simulation\Scripts\python.exe -m simulation signals-tune
.\.venv-simulation\Scripts\python.exe -m simulation signals-compare
.\.venv-simulation\Scripts\python.exe -m simulation signals-load
```

`signals-test` measures the speed of one run. All simulations together stop after 90 minutes at the latest. If the virtual environment is older than this page, install `simulation\requirements-dev.txt` again first.

**The results must not be used to set real signals.** Emergency vehicles and coordinated signals are not modelled. See [docs/signals.md](docs/signals.md) for the choice of junctions, the safety rules, the method, the results and the limitations.

## Incident Center

The Incident Center at http://localhost:3000/incidents lists unusual traffic from two separate sources: a replay of PEMS-BAY readings from May and June 2017, and simulated days in central Thrissur. An alert shows that traffic was unusual or that a sensor failed. **The cause is unknown**, and an alert is not an accident report. The page is not connected to any present traffic.

`alerts/` finds the alerts. It uses the environment of the forecasting package and needs the output of the data pipeline, the traffic simulation and PostgreSQL:

```powershell
.\.venv-simulation\Scripts\python.exe -m simulation days
.\.venv-forecasting\Scripts\python.exe -m alerts run
```

`simulation days` simulates ten more days in about 40 minutes. `alerts run` compares three methods, evaluates them, and loads the alerts in about 3 minutes. The test period is meant to be used once, so a second `alerts run` needs `--allow-retest`. The single commands `replay`, `simulated` and `load` can be repeated freely. A second load adds no duplicates and keeps the status of every alert. The status can be changed on the page. There are no user accounts, so the history does not say who made a change.

The congestion levels free, slow, congested and severe are defined once, in [shared/congestion-levels.json](shared/congestion-levels.json), for all pages. See [docs/alerts.md](docs/alerts.md) for the levels, the method, the results and the limitations.

## API

| Endpoint | Response |
| --- | --- |
| `GET /` | Application name, version and environment |
| `GET /api/v1/health` | API status, without contacting other services |
| `GET /api/v1/health/ready` | PostgreSQL and Redis status; 503 if either is down |
| `GET /api/v1/city` | Configured city, its coordinates and time zone |
| `GET /api/v1/weather/current` | Temperature, rain, wind and visibility; 503 if the provider fails |
| `GET /api/v1/weather/hourly` | Temperature and rain for the next 24 hours; 503 if the provider fails |
| `GET /api/v1/air-quality/current` | PM2.5, PM10 and US AQI; 503 if the provider fails |
| `GET /api/v1/air-quality/hourly` | PM2.5 and PM10 for the next 24 hours; 503 if the provider fails |
| `GET /api/v1/analytics/summary` | Historical traffic: key figures, speed distribution and patterns of the whole period |
| `GET /api/v1/analytics/hourly-profile` | Speed and congestion by hour, for weekdays and weekends |
| `GET /api/v1/analytics/heatmap` | Speed and congestion by weekday and hour |
| `GET /api/v1/analytics/sensors` | Sensors, most congested first; `min_coverage` and `limit` |
| `GET /api/v1/analytics/sensors/{sensor_id}` | One sensor with its hourly profile; 404 if unknown |
| `GET /api/v1/forecasts/model` | Version, scope, periods and main factors of the forecasting model |
| `GET /api/v1/forecasts/times` | Past times with stored forecasts |
| `GET /api/v1/forecasts/network` | Forecasts of all sensors at `issued_at` for one `horizon`, largest slowdown first |
| `GET /api/v1/forecasts/sensors/{sensor_id}` | Speeds before `issued_at`, forecasts with 80% intervals and speeds afterwards |
| `GET /api/v1/forecasts/accuracy` | Test errors by model and horizon, overall and in congestion |
| `GET /api/v1/forecasts/levels` | Observed against forecast congestion levels by horizon, with a simple baseline |
| `GET /api/v1/forecasts/comparison` | All models including neural networks on the same targets, with the spread between training runs and the model in use |
| `GET /api/v1/alerts/info` | Both sources of alerts with their method, evaluation and numbers |
| `GET /api/v1/alerts` | Alerts of one `source`; `kind`, `severity`, `status`, `start_date`, `end_date`, `simulated_day`, `sort`, `limit` and `offset` |
| `GET /api/v1/alerts/points` | Places of all alerts that match the same filters, for a map |
| `GET /api/v1/alerts/{id}` | Reason, places, actual and normal speeds and the history of the status; 404 if unknown |
| `POST /api/v1/alerts/{id}/status` | Changes the status, with an optional `note`; 409 if the alert has another status than `expected_status` |
| `GET /api/v1/network/summary` | Road network: size, length by class, mapped shares, excluded parts, source and data date |
| `GET /api/v1/network/roads` | Named roads that match `query`; `limit` |
| `GET /api/v1/network/segments/{segment_id}` | One road segment, with each value marked as mapped or assumed; 404 if unknown |
| `GET /api/v1/network/junctions` | Junctions on the largest share of fastest routes; `limit` |
| `GET /api/v1/network/tiles/{z}/{x}/{y}.mvt` | Roads as vector tiles for the map |
| `GET /api/v1/routes` | Up to three routes between two places with time, distance, CO₂ and directions; `objective`, `alternatives`, `closed`, `algorithm` |
| `GET /api/v1/routes/info` | Size of the road graph, gates, vehicle and allowances behind the estimates |
| `GET /api/v1/simulation/info` | Simulated weekday: study area, assumptions, repetitions, problems and values of the whole area by time |
| `GET /api/v1/simulation/roads` | Shapes and free-flow speeds of the simulated roads |
| `GET /api/v1/simulation/network` | Simulated traffic on all roads at `time` (`HH:MM`, every 15 minutes) and the slowest roads |
| `GET /api/v1/simulation/segments/{segment_id}` | Simulated day of one road segment with the spread between repetitions; 404 outside the study area |
| `GET /api/v1/digital-twin/info` | Demand levels, limits and expected computing times of scenarios |
| `GET /api/v1/digital-twin/roads` | Roads that can be closed in the simulation, with their directions |
| `GET /api/v1/digital-twin/scenarios` | Latest scenarios and whether the worker is running |
| `POST /api/v1/digital-twin/scenarios` | Checks a scenario and adds it to the queue; 200 if an identical one exists, 422 with an explanation |
| `GET /api/v1/digital-twin/scenarios/{id}` | State, progress and the comparison with the same traffic without the closure |
| `POST /api/v1/digital-twin/scenarios/{id}/cancel` | Cancels a waiting or running scenario |
| `GET /api/v1/signals/overview` | Signals of the study area by kind, compared junctions, safety rules with their sources, cases and seeds |
| `GET /api/v1/signals/comparison` | Plans, green times and results of one `case` for one `scope`, `mapped` or `hypothetical` |

The analytics endpoints accept `start_date`, `end_date` and `day_type` (`all`, `weekday` or `weekend`), and return 503 if the database is unavailable.

The forecast endpoints return 404 for an unknown time or sensor and 503 with the message "Forecasts have not been loaded" until `forecasting replay` has run. `/forecasts/comparison` also needs `deep_learning load` or `deep_learning replay`. `issued_at` needs a time zone, `horizon` is 15, 30, 60 or 120 minutes, and `limit` is at most 500.

The alert endpoints return 503 with the message "Alerts have not been loaded" until `alerts load` has run. `source` is `historical_replay` or `simulated`, and `limit` is at most 100.

The road network endpoints return 503 with the message "The road network has not been loaded" until `data_pipeline network` has run for the configured city. The same applies to the route endpoints, which return 404 if there is no legal route and 422 if a place is too far from a road or outside the area.

The simulation endpoints return 503 with the message "Simulated traffic has not been loaded" until `simulation run` or `simulation load` has run for the stored road network.

The Digital Twin endpoints return 503 with the message "The Digital Twin has not been set up" until the worker or `simulation setup` has run once.

The signal endpoints return 503 with the message "The comparison of signals has not been loaded" until `simulation signals-load` has run, and 422 for an unknown case.

## Testing

```powershell
.\.venv\Scripts\python.exe -m pytest backend
.\.venv-pipeline\Scripts\python.exe -m pytest data_pipeline
.\.venv-forecasting\Scripts\python.exe -m pytest forecasting
.\.venv-forecasting\Scripts\python.exe -m pytest alerts
.\.venv-deeplearning\Scripts\python.exe -m pytest deep_learning
.\.venv-simulation\Scripts\python.exe -m pytest simulation
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
docker compose config --quiet
```

The tests do not need a running backend or an internet connection. The database tests of the pipeline, the forecasts, the neural networks, the alerts, the simulation and the traffic, alert, road network, route, simulation, Digital Twin and signal endpoints create temporary databases and are skipped when PostgreSQL is not running. All other tests run without Docker. The tests of the alerts use small invented readings and need neither the dataset nor a simulation. The tests of the neural networks train tiny networks on artificial data. The simulation tests run SUMO on a small invented town for a few seconds.

## Data and map attribution

| Source | Used for | Terms |
| --- | --- | --- |
| [Open-Meteo](https://open-meteo.com/) | Weather and air quality | Data under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); the free API is for [non-commercial use](https://open-meteo.com/en/terms) |
| [Copernicus Atmosphere Monitoring Service](https://atmosphere.copernicus.eu/) | Air quality model data supplied through Open-Meteo | Attribution required |
| [OpenFreeMap](https://openfreemap.org) | Map style and tile hosting | Attribution required |
| [OpenMapTiles](https://www.openmaptiles.org/) | Map schema and style | Attribution required |
| [OpenStreetMap](https://www.openstreetmap.org/copyright) | Map data and road network | [ODbL](https://opendatacommons.org/licenses/odbl/) |
| [Eclipse SUMO](https://eclipse.dev/sumo/) | Traffic simulation, installed as a Python package | [EPL-2.0](https://www.eclipse.org/legal/epl-2.0/) or GPL-2.0-or-later |
| [TAG Data Book](https://www.gov.uk/government/publications/tag-data-book) | Fuel and CO₂ of a petrol car, UK Department for Transport | [OGL v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/) |
| [PEMS-BAY](https://doi.org/10.5281/zenodo.5146275) | Historical freeway speeds, San Francisco Bay Area | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |

Map, weather and air quality attribution appears on the map and at the foot of each page, and must stay visible. OpenStreetMap is also credited at the foot of the Road Network, Route Planner, City Traffic, Digital Twin, Signals and Incident Center pages, and the source of the CO₂ estimate at the foot of the Route Planner. Traffic data is credited at the foot of the Traffic Analytics, Forecast Center and Incident Center pages. Weather and air quality values are model estimates for the city coordinates, not readings from local sensors.

## Roadmap

- Live traffic data for the pilot city
- Traffic forecasts for the pilot city
- Congestion analysis for the pilot city
- Routing with live traffic
- Calibration of the simulation with traffic counts
