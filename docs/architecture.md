# Architecture

## Components

| Component | Location | Responsibility |
| --- | --- | --- |
| Frontend | `frontend/` | Web interface, rendered with Next.js |
| Backend | `backend/` | HTTP API, configuration and service checks |
| Data pipeline | `data_pipeline/` | Import and analysis of historical traffic data |
| Forecasting | `forecasting/` | Training and evaluation of speed forecasts on historical data |
| PostgreSQL with PostGIS | `docker-compose.yml` | Relational and geospatial storage |
| Redis | `docker-compose.yml` | Cache for weather, air quality and traffic analytics |
| Open-Meteo | External service | Weather and air quality data |
| OpenFreeMap | External service | Map style and tiles |

PostgreSQL stores the historical traffic data in the `traffic` schema. The backend only reads it, for the Traffic Analytics page.

## How the components connect

1. The browser loads the web application from the frontend on port 3000.
2. The Overview page calls the backend from the browser at `NEXT_PUBLIC_API_BASE_URL`. The backend accepts browser requests from the origins in `CORS_ORIGINS`.
3. The browser loads the map style and tiles directly from OpenFreeMap.
4. The backend requests weather and air quality from Open-Meteo and caches them in Redis on port 6379.
5. The backend reads traffic aggregates from PostgreSQL on port 5433 and caches the responses in Redis. It also checks both services when readiness is requested.
6. The data pipeline runs on demand from the command line, independently of the backend. It writes Parquet files below `data/` and loads PostgreSQL. See [data-pipeline.md](data-pipeline.md).
7. The forecasting package runs on demand from the command line. It reads the Parquet files and writes models and reports below `data/forecasting/`. The backend and frontend do not use it. See [forecasting.md](forecasting.md).

Both data services listen on `127.0.0.1` only, so other machines on the network cannot reach them. Host port 5433 avoids a clash with a local PostgreSQL installation.

## Backend

| Path | Content |
| --- | --- |
| `app/main.py` | Application factory |
| `app/api/` | Root endpoint and shared dependencies |
| `app/api/v1/` | Version 1 endpoints |
| `app/core/` | Settings, logging and error handling |
| `app/schemas/` | Response models |
| `app/services/` | Open-Meteo client, traffic analytics and response cache |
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

Both maps share `base-map.tsx`, which loads the map, its controls and its error state.

The map also reports when its style or tiles cannot be loaded.

Temperature and rainfall are drawn as two plots over one time axis, because their units differ. Each forecast panel includes a table of its hourly values.

Colours are defined once as tokens in `globals.css`, and the default Tailwind palette is removed. The favicon `src/app/icon.svg` is a standalone file, so it repeats the logo colours. Green, amber and red are reserved for status and always appear with a text label. White text on the brand orange does not meet WCAG AA, so orange is used for shapes and icons only.

The interface always uses the light theme, whatever the system setting. Unknown addresses show `not-found.tsx` inside the normal layout, and `global-error.tsx` replaces the page if it cannot be rendered. Both exist because the built-in screens of Next.js follow the dark mode of the system.

To add a page, create its route in `src/app/` and add an entry to `src/config/navigation.ts`.

## Configuration

The root `.env` file is shared by Docker Compose, the backend, the frontend and the data pipeline. Real environment variables take precedence over the file. Only `NEXT_PUBLIC_API_BASE_URL` and `LIVE_DATA_CACHE_SECONDS` are included in the browser bundle, and their values are fixed when the frontend is built.
