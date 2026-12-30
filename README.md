# CityFlow

CityFlow is an intelligent urban mobility platform for traffic forecasting, congestion analysis, routing and simulation. The pilot city is Thrissur, Kerala, India, and the city is set through configuration.

The current release is the platform foundation: a web application, an API that serves the city configuration and service health, and the PostGIS and Redis services. The mobility modules are listed under [Roadmap](#roadmap).

## Architecture

```text
Browser ── Next.js frontend (port 3000)
   │
   └────── FastAPI backend (port 8000)
              ├── PostgreSQL with PostGIS (host port 5433)
              └── Redis (host port 6379)
```

The frontend and backend run directly on the host. Docker Compose runs PostgreSQL and Redis. See [docs/architecture.md](docs/architecture.md) for details.

## Tech stack

| Area | Technology |
| --- | --- |
| Frontend | Next.js (App Router), React, TypeScript, Tailwind CSS |
| Backend | Python 3.12, FastAPI, Pydantic |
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

All settings live in `.env` at the project root and are described in [.env.example](.env.example). To use another city, change the `CITY_*` variables and restart the backend.

## API

| Endpoint | Response |
| --- | --- |
| `GET /` | Application name, version and environment |
| `GET /api/v1/health` | API status, without contacting other services |
| `GET /api/v1/health/ready` | PostgreSQL and Redis status; 503 if either is down |
| `GET /api/v1/city` | Configured city and its coordinates |

## Testing

```powershell
.\.venv\Scripts\python.exe -m pytest backend
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
docker compose config --quiet
```

The tests do not need Docker or a running backend.

## Roadmap

- Traffic data ingestion
- Traffic forecasting
- Congestion analysis
- Routing
- Simulation
