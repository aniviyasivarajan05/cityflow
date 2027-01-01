# Architecture

## Components

| Component | Location | Responsibility |
| --- | --- | --- |
| Frontend | `frontend/` | Web interface, rendered with Next.js |
| Backend | `backend/` | HTTP API, configuration and service checks |
| Data pipeline | `data_pipeline/` | Import and analysis of historical traffic data and of the road network |
| Forecasting | `forecasting/` | Training, evaluation and replay of speed forecasts on historical data |
| Neural networks | `deep_learning/` | Training of neural networks for speed forecasts and their comparison with the other models |
| Alerts | `alerts/` | Detection and evaluation of unusual traffic in historical readings and on simulated days |
| Shared definitions | `shared/` | Congestion levels, read by all other parts |
| Simulation | `simulation/` | Simulated weekday traffic in the city centre with Eclipse SUMO, the worker of the Digital Twin, and the comparison of signal plans |
| PostgreSQL with PostGIS | `docker-compose.yml` | Relational and geospatial storage |
| Redis | `docker-compose.yml` | Cache for weather, air quality, traffic analytics, forecasts, road network figures and simulated traffic, and queue of the Digital Twin |
| Open-Meteo | External service | Weather and air quality data |
| OpenFreeMap | External service | Map style and tiles |
| Overpass API | External service | OpenStreetMap roads, requested once by the data pipeline |

PostgreSQL stores the historical traffic data and the replayed forecasts in the `traffic` schema. The backend only reads these, for the Traffic Analytics and Forecast Center pages. The road network of the city is in the `network` schema. Simulated traffic is kept apart from measured data in the `simulation` schema. Alerts from both sources are in the `alerts` schema, each with its source. The backend writes only two things: the scenarios of the Digital Twin, and the status of alerts with its history.

## How the components connect

1. The browser loads the web application from the frontend on port 3000.
2. The Overview page calls the backend from the browser at `NEXT_PUBLIC_API_BASE_URL`. The backend accepts browser requests from the origins in `CORS_ORIGINS`.
3. The browser loads the map style and tiles directly from OpenFreeMap.
4. The backend requests weather and air quality from Open-Meteo and caches them in Redis on port 6379.
5. The backend reads traffic aggregates, stored forecasts and the road network from PostgreSQL on port 5433 and caches the responses in Redis. It also checks both services when readiness is requested.
6. The data pipeline runs on demand from the command line, independently of the backend. It writes Parquet files below `data/` and loads PostgreSQL. See [data-pipeline.md](data-pipeline.md). Its `network` command imports the roads of the city from OpenStreetMap. See [road-network.md](road-network.md).
7. The forecasting package runs on demand from the command line. It reads the Parquet files and writes models and reports below `data/forecasting/`. Its `replay` command loads forecasts for past times into PostgreSQL. The backend reads these and never loads a model. See [forecasting.md](forecasting.md).
8. The simulation package runs on demand from the command line. It builds a SUMO network from the saved OpenStreetMap extract and the stored road segments, adds bus stops and crossings, runs SUMO as a separate process for each repetition, writes its files below `data/simulation/` and loads summaries into PostgreSQL. The backend reads these and never starts a simulation. See [simulation.md](simulation.md).
9. For the Digital Twin, the backend checks a scenario, stores it in PostgreSQL and adds its id to a list in Redis. The worker, `simulation worker`, is a separate process on the host. It takes one scenario at a time, runs SUMO with and without the closure and stores progress and results in PostgreSQL. See [digital-twin.md](digital-twin.md).
10. The signal comparison runs on demand with the `signals-` commands of the simulation package. Each run is a process of its own that contains SUMO and controls the signals second by second. `signals-load` stores plans and results in PostgreSQL. The backend only reads them. See [signals.md](signals.md).
11. The alerts package runs on demand from the command line in the environment of the forecasting package. It reads the Parquet files of the data pipeline and of `simulation days`, writes its results below `data/alerts/` and loads alerts into PostgreSQL. The backend reads these and never runs a detection. See [alerts.md](alerts.md).
12. The deep learning package runs on demand from the command line in an environment of its own, so that only it needs PyTorch. It imports the windows, statistics, metrics and stored forecasts of the forecasting package, writes below `data/forecasting/deep-learning/`, and its `replay` command stores the forecasts of the chosen network as a further run, with the comparison of all models, in PostgreSQL. `load` stores the comparison only. The backend only reads these and uses the run that was loaded last. See [deep-learning.md](deep-learning.md).

Both data services listen on `127.0.0.1` only, so other machines on the network cannot reach them. Host port 5433 avoids a clash with a local PostgreSQL installation.

## Backend

| Path | Content |
| --- | --- |
| `app/main.py` | Application factory |
| `app/api/` | Root endpoint and shared dependencies |
| `app/api/v1/` | Version 1 endpoints |
| `app/core/` | Settings, logging and error handling |
| `app/schemas/` | Response models |
| `app/services/` | Open-Meteo client, traffic analytics, forecasts, alerts, road network, route planner, simulated traffic, signal comparison and response cache |
| `app/routing/` | Road graph in memory, search, alternatives, estimates and directions |
| `app/database/` | PostgreSQL and Redis connections and readiness checks |

**Startup.** The application opens no connections at startup, so it runs when PostgreSQL or Redis is unavailable.

**Health.** `/api/v1/health` reports only that the API is responding. `/api/v1/health/ready` checks PostgreSQL and Redis concurrently, each limited by `READINESS_TIMEOUT_SECONDS`. It returns 200 when both are up and 503 otherwise. Both cases use the same response body:

```json
{
  "status": "not_ready",
  "services": {
    "postgres": { "status": "up", "detail": null },
    "redis": { "status": "down", "detail": "Connection timed out" }
  }
}
```

The underlying cause of a failure is written to the log and left out of the response.

**Live data.** The `current` and `hourly` endpoints under `/api/v1/weather` and `/api/v1/air-quality` follow the same steps:

1. Look up the configured coordinates in Redis and return the cached response if there is one.
2. Otherwise request the values from Open-Meteo, limited by `OPEN_METEO_TIMEOUT_SECONDS`, and validate them.
3. Cache the response for `LIVE_DATA_CACHE_SECONDS`, 15 minutes by default.

Each cache operation is limited to half a second. If Redis is unavailable, the response comes straight from Open-Meteo. If Open-Meteo fails or returns invalid data, the endpoint returns 503 and nothing is cached. A measurement the provider does not supply is returned as `null`.

For current values, `updated_at` is the time the values apply to, as given by the provider. For hourly forecasts it is the time the forecast was retrieved, because the provider does not state when the model ran. Hourly rain is the total for the hour ending at the given time.

**Local hours.** Hourly forecasts fall on whole hours of the city's clock, such as 12:00. Open-Meteo's hourly series follows whole UTC hours, and in zones such as India (UTC+5:30) it labels those values as local hours without adjusting them. The backend therefore builds local hours itself:

- Weather uses the 15-minute series, taking the temperature at each local hour and adding up the rain of the four quarters before it.
- Air quality has no 15-minute series. Where local hours fall between UTC hours, values are interpolated linearly between the two nearest hours, `interpolated` is set to `true`, and the panel says so.

All times are returned in UTC. `/api/v1/city` supplies the city's time zone for display.

**Traffic analytics.** The endpoints under `/api/v1/analytics` read the aggregates that the data pipeline stores in PostgreSQL. They never open the Parquet files.

- All of them accept `start_date`, `end_date` and `day_type` (`all`, `weekday` or `weekend`). Dates are local to the data and limited to its range. A range outside the data, a start after the end and unknown values return 422.
- Hours and weekdays without data are returned as `null`, so charts show gaps instead of zeros.
- `/sensors` lists the most congested sensors first and leaves out those below `min_coverage`, 0.8 by default. `limit` is 100 by default and at most 500.
- `full_period` in the summary describes the whole dataset. Filters do not change it.
- Responses are cached for `ANALYTICS_CACHE_SECONDS`, one hour by default. After new data is loaded, results can be out of date for that long. If Redis is unavailable, every request reads PostgreSQL.
- Database connections open on first use, with at most five at a time. If PostgreSQL does not answer within `ANALYTICS_TIMEOUT_SECONDS` or holds no traffic data, the endpoints return 503.

See [data-pipeline.md](data-pipeline.md#traffic-analysis) for definitions and formulas.

**Speed forecasts.** The endpoints under `/api/v1/forecasts` read the forecasts stored by [`forecasting replay`](forecasting.md#replay). They need neither the model nor its packages.

- `issued_at` is the time of a forecast and must include a time zone. The same time written in another zone gives the same result and the same cache entry. A time without stored forecasts returns 404.
- `/network` returns the sensors ordered by forecast speed as a share of free flow, slowest first. The summary covers all sensors, also when `limit` shortens the list.
- `/sensors/{sensor_id}` keeps the speeds up to `issued_at` (three hours) apart from those afterwards (two hours). A sensor that had no usable reading in the hour before has no forecasts.
- `observed_kmh`, `latest_kmh` and `speed_kmh` of a reading are `null` where no usable reading exists.
- `/accuracy` returns the results of the evaluation report on the whole test period.
- `/comparison` returns all models, including the neural networks of [deep learning package](deep-learning.md), on the same targets. `in_use` names the model that made the stored forecasts. If the comparison is missing, only this endpoint returns 503.
- Caching, the time limit and the behaviour without Redis are the same as for traffic analytics.
- If the tables or the forecasts are missing, the endpoints return 503 with the message "Forecasts have not been loaded". This response is not cached.

**Road network.** The endpoints under `/api/v1/network` read the roads stored by [`data_pipeline network`](road-network.md). They never contact OpenStreetMap.

- The network belongs to `CITY_NAME`. If none is stored for this city, the endpoints return 503 with the message "The road network has not been loaded". This response is not cached.
- `/segments/{segment_id}` returns direction, lanes, speed and bridge each with `source`, which is `mapped` or `assumed`. An assumed speed is not a legal limit. For lanes, `source` can also be `corrected` if the simulation uses another number than OpenStreetMap, and `mapped_lanes` then holds the number of the source.
- `/roads` compares names and numbers without case, spaces and punctuation, so "mg road" finds "M.G. Road". Longer roads and names that start with the text come first.
- `/tiles` returns Mapbox vector tiles made by PostGIS, with one layer named `roads`. Tiles outside the network are empty. Zoom levels go up to 16, and local and service roads are included from 12.
- Summary and junctions are cached in Redis for `ANALYTICS_CACHE_SECONDS`. Tiles are kept by the browser for the same time. The map adds the `version` of the summary to their address, so a new network is not mixed with old tiles.

**Routes.** The endpoints under `/api/v1/routes` plan routes on the same network, which the API keeps in memory after the first request. See [routing.md](routing.md) for the method and the limits.

- The search runs in a separate thread, at most two at a time, and stops after `ROUTING_TIMEOUT_SECONDS`.
- Closed roads belong to one request. Nothing is written to the database, and responses are not cached.
- Times are estimates without live traffic, and the response says so in `note`.
- Messages of failed requests name the reason, such as a place too far from a road, and the page shows them as they are.

**Simulated traffic.** The endpoints under `/api/v1/simulation` read the results stored by [`simulation load`](simulation.md). Nothing they return is a measurement, and `kind` says `simulated`.

- `/network` needs `time` as `HH:MM`, the start of a 15-minute interval in local time. Other times return 422, and the message names the valid ones.
- `status` is `few_vehicles` where the average number of vehicles is below `few_vehicles` in `/info`. Speed and speed ratio are then `null`, so a road without traffic is never shown as free-flowing.
- The list of slowest roads leaves out segments shorter than 30 m, on which single vehicles at a junction decide the speed.
- `/segments/{segment_id}` returns mean and standard deviation between the repetitions. A segment in the study area without results has an empty list and a reason in `problem`. Other segments return 404.
- Results belong to one version of the road network. After another network is loaded, the endpoints return 503 until the simulation has been repeated.
- `/info`, `/roads` and `/network` are cached for `ANALYTICS_CACHE_SECONDS`. The key contains the identifier and the loading time of the results, so replaced results are never served from the cache. Every response names its `version`, and the page asks to load again if two versions meet. The behaviour without Redis is the same as for traffic analytics.

**Digital Twin.** The endpoints under `/api/v1/digital-twin` manage scenarios with closed roads. See [digital-twin.md](digital-twin.md) for the rules, the states and the method.

- `POST /scenarios` checks times, roads and isolated areas in the API, without SUMO, on a graph that the worker stores. Messages explain the rule that was broken, and the page shows them as they are.
- PostgreSQL holds the state of every scenario. Redis only passes ids to the worker, so its loss does not lose a scenario. If Redis cannot be reached, nothing is added and the response is 503.
- `worker.state` is `running`, `stopped` or, without Redis, `unknown`. It comes from a key in Redis that the worker renews and that expires after 20 seconds.
- Responses are not cached, because states change within seconds.

**Signals.** The endpoints under `/api/v1/signals` read the comparison of signal plans. See [signals.md](signals.md).

- `/comparison` needs `case` and `scope`. `scope` is `mapped` or `hypothetical`, so results of signals that do not exist never mix with those of mapped signals. An unknown case returns 422, and the message names the valid ones.
- `kind` is `mapped`, `guessed` or `hypothetical` for every signal.
- `outdated` is `true` if the road network or the simulated weekday has changed since the comparison. The results stay available with this mark.
- Both responses name their `version`, and the page asks to load again if two versions meet.

**Unusual traffic.** The endpoints under `/api/v1/alerts` read the alerts stored by [`alerts load`](alerts.md) and change their status.

- `source` is required and is `historical_replay` or `simulated`, so the two are never mixed. Alerts of the replay have times with a zone, and `start_date` and `end_date` are local to the data. Simulated alerts have the number of a day and local times, because simulated days have no date. A filter of the other source returns 422.
- `/points` accepts the same filters as the list and has no pages, so the map shows every alert that the list contains.
- `POST /{id}/status` locks the alert, compares `expected_status` with the stored status, and writes the new status and its history in one transaction. If another change came first, it returns 409 and changes nothing. A note is optional and has at most 500 characters.
- There are no user accounts. The history has times and notes but no names, and the endpoint accepts changes from everyone who can reach the API.
- Responses are not cached, because a status can change at any time.
- If the tables or the alerts are missing, the endpoints return 503 with the message "Alerts have not been loaded".

**Congestion levels.** `app/core/levels.py` reads `shared/congestion-levels.json`. The frontend includes the same file when it is built (`NEXT_PUBLIC_CONGESTION_LEVELS` in `next.config.ts`), and the Python packages read it through `data_pipeline/levels.py`. After a change of the file, restart the backend and build the frontend again. The stored congestion rates, forecasts and simulation results must then be calculated again as well.

**Errors.** Failed requests share one format:

```json
{
  "error": { "code": "not_found", "message": "Not Found", "details": null }
}
```

**Logging.** Application and server logs are written to standard error as one JSON object per line.

## Frontend

| Path | Content |
| --- | --- |
| `src/app/` | Layout and pages |
| `src/app/globals.css` | Colour tokens and focus styles |
| `src/components/` | Interface components |
| `src/config/navigation.ts` | Sidebar entries |
| `src/lib/` | API client, request state and formatting |
| `src/test/` | Shared test data |

The city is loaded once by `CityProvider`, which supplies the top bar, the map and the time zone for every displayed time. The system status, weather, air quality and forecast panels load independently. Each has loading, unavailable and success states, and the unavailable state offers a retry. While the page is visible, weather, air quality and forecasts refresh at the interval set by `LIVE_DATA_CACHE_SECONDS`, and system status refreshes every 60 seconds. Refreshing pauses while the tab is hidden and resumes with an immediate refresh. The last values stay on screen during a refresh and are marked as out of date if it fails. System status is the exception: if the API does not answer, it changes to unavailable.

The Traffic Analytics page shows historical data from the San Francisco Bay Area. On this page the top bar names that region instead of the city and has no clock, and the period beside the title comes from the data. The filters apply to every figure, chart and table. The remark on weekdays and weekends covers the whole period and says so. While a filter loads, the previous content stays visible but faded. The sensor map and the heatmap use one blue scale from light to dark, so they can be read without telling red from green. Weekend lines are also dashed. Sensors can be selected on the map, in the table or from a list.

The Forecast Center replays past forecasts for the same region and marks this beside its title. It opens on the time suggested by `/forecasts/times`. Date, time and horizon apply to the summary, the map, the sensor and the list of slowdowns, and the page names both the time of the forecast and the time it is for. The accuracy tables, the comparison of all models and the main factors always cover the whole test period. The comparison states which model makes the forecasts shown on the page, and describes each difference in words as well as by an icon. Speeds observed before the forecast are drawn as a solid line, forecasts as points with interval bars, and speeds observed afterwards as a dotted line on a grey background. A table repeats the forecasts and says when a speed fell outside its interval. If the forecasts are not loaded, the page says so and offers a retry.

The Incident Center switches between two sources that cover different areas, so the top bar names both areas and has no clock. The label of the source stands beside the title and in every panel with alerts. Filters, pages and the selection belong to one source. Marks on the map grow with the severity, and sensors with faults only are hollow. Severity, kind and status always appear in words. A click on a place with several alerts goes on to the next one. The map needs a pointer, whereas the list selects every alert with the keyboard. The chart shows the actual speed as a solid line and the normal speed as dashed lines, with the alert on a grey background. After a refused change of the status, the page shows the reason and loads the alert again.

The maps of Traffic Analytics, the Forecast Center and City Traffic use the same steps, which name the congestion level. The level free has two shades, divided at 95%, because most traffic is free.

The Road Network page shows the city, so the top bar keeps its name and clock. The map draws the vector tiles of the API and can colour roads by class, by the source of the speed or by their part in the routing network. The last two views use a dashed line for assumed speeds and excluded roads, so they do not depend on colour. Details mark each value as mapped or assumed. The map itself needs a pointer, whereas the search and the list of junctions give access to roads and junctions with the keyboard. If tiles fail, the map says so and requests them again on demand.

The Route Planner sets start and destination by road name or by a click on the map. Routes differ by colour, line pattern and number. After a closure, the original route stays on the map as a dotted line, and the comparison shows the difference. Everything also works with the keyboard: places come from the search or the centre of the map, which the arrow keys move, and roads can be closed from the list of directions.

The City Traffic page shows the simulated weekday and says so beside its title and in every panel with results. It opens at the slowest time of the day. The time slider works with the arrow keys, and the playback waits until each step has loaded. Slower roads are darker and wider. Roads with too few vehicles are dashed and roads without a result dotted, so neither looks like a free-flowing road. The map needs a pointer, whereas the list of road names and the list of slowest roads select a road with the keyboard. Every value comes with its standard deviation between the repetitions, and problems and assumptions are part of the page.

The Digital Twin page closes roads by a click on the map or, with the keyboard, by name. The map switches between choosing roads, the traffic before and after, and the difference. Roads with more traffic are solid, those with less dashed, and closed roads have white bars, so colour is not the only sign. Trips that were not completed are the first key figure, and every difference says whether it is clear or not clear with the number of repetitions. Queues at junctions are listed in these two groups, clear increases first. While a scenario waits or runs, the page asks for its state every 3 seconds, otherwise every 15 seconds. A notice with the start command appears if the worker is not running.

The Signals page shows which signals are mapped, guessed or hypothetical by a filled, a white and a dashed mark, and always in words. The marks of the compared junctions are buttons, so they work with the keyboard. The choice of a junction also selects the group, mapped or hypothetical, because each group has its own reference. The phase diagram draws one cycle of every plan on a common scale and repeats all times as text. The notice that the results must not be used for real signals also stays visible while the page loads and after an error.

All maps share `base-map.tsx`, which loads the map, its controls and its error state.

The map also reports when its style or tiles cannot be loaded.

Temperature and rainfall are drawn as two plots over one time axis, because their units differ. Each forecast panel includes a table of its hourly values.

Colours are defined once as tokens in `globals.css`, and the default Tailwind palette is removed. The favicon `src/app/icon.svg` is a standalone file, so it repeats the logo colours. Green, amber and red are reserved for status and always appear with a text label. White text on the brand orange does not meet WCAG AA, so orange is used for shapes and icons only.

The interface always uses the light theme, whatever the system setting. Unknown addresses show `not-found.tsx` inside the normal layout, and `global-error.tsx` replaces the page if it cannot be rendered. Both exist because the built-in screens of Next.js follow the dark mode of the system.

To add a page, create its route in `src/app/` and add an entry to `src/config/navigation.ts`.

## Configuration

The root `.env` file is shared by Docker Compose, the backend, the frontend and the data pipeline. Real environment variables take precedence over the file. Only `NEXT_PUBLIC_API_BASE_URL`, `LIVE_DATA_CACHE_SECONDS` and the congestion levels are included in the browser bundle, and their values are fixed when the frontend is built.
