# Architecture

## Components

| Component | Location | Responsibility |
| --- | --- | --- |
| Frontend | `frontend/` | Web interface, rendered with Next.js |
| Backend | `backend/` | HTTP API, configuration and service checks |
| PostgreSQL with PostGIS | `docker-compose.yml` | Relational and geospatial storage |
| Redis | `docker-compose.yml` | In-memory data store |

PostgreSQL and Redis are provisioned and monitored. No application data is stored in them yet.

## How the components connect

1. The browser loads the web application from the frontend on port 3000.
2. The Overview page calls the backend from the browser at `NEXT_PUBLIC_API_BASE_URL`. The backend accepts browser requests from the origins in `CORS_ORIGINS`.
3. The backend connects to PostgreSQL on port 5433 and Redis on port 6379 when readiness is requested.

Both data services listen on `127.0.0.1` only, so other machines on the network cannot reach them. Host port 5433 avoids a clash with a local PostgreSQL installation.

## Backend

| Path | Content |
| --- | --- |
| `app/main.py` | Application factory |
| `app/api/` | Root endpoint and shared dependencies |
| `app/api/v1/` | Version 1 endpoints |
| `app/core/` | Settings, logging and error handling |
| `app/schemas/` | Response models |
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
| `src/components/` | Interface components |
| `src/config/navigation.ts` | Sidebar entries |
| `src/lib/` | API client and request state |

The city and API status panels load independently. Each has loading, error and success states, and the error state offers a retry.

To add a page, create its route in `src/app/` and add an entry to `src/config/navigation.ts`.

## Configuration

The root `.env` file is shared by Docker Compose, the backend and the frontend. Real environment variables take precedence over the file. Only `NEXT_PUBLIC_API_BASE_URL` is included in the browser bundle, and its value is fixed when the frontend is built.
