# RESQNET
### Disaster Intelligence and Relief Coordination Network

RESQNET is an India-focused disaster intelligence and relief coordination platform. It combines disaster-feed monitoring, incident prioritisation, warehouse inventory management, resource allocation and route planning in a secure web application.

## Key capabilities

- Disaster monitoring through GDACS.
- Incident prioritisation and last-known-good snapshots.
- Warehouse and inventory management.
- Resource allocation and shortage detection.
- Road-route estimation using OSRM.
- Session authentication and role-based access control.
- CSRF protection and login rate limiting.
- AI analysis quotas.
- Health, readiness and structured request logging.

## Technology stack

| Layer | Technologies |
|---|---|
| Frontend | React, Vite, JavaScript, Tailwind CSS |
| Mapping | Leaflet, React Leaflet, OpenStreetMap |
| Backend | Python, FastAPI |
| Database | PostgreSQL, SQLAlchemy, Alembic |
| Authentication | Sessions, RBAC, CSRF |
| Disaster data | GDACS |
| AI | Google GenAI |
| Testing | pytest, Node.js test runner |
| Infrastructure | Vercel Preview, Render Staging, Neon |
| Containers | Docker |

## Architecture

Staging deployment:

```text
React + Vite
     |
Vercel Preview
     |
Render FastAPI
     |
     +---- GDACS monitoring
     +---- Relief workflows
     +---- Authentication and security
     |
PostgreSQL (Neon)
```


## Core algorithms and workflows

- **Incident monitoring:** Retrieves disaster information through GDACS and maintains snapshots for resilience when upstream data is unavailable.
- **Inventory-aware allocation:** Computes proposed food, water and medicine allocations against warehouse stock, and reports shortages separately.
- **Idempotent allocation requests:** Uses deterministic request identifiers to handle retries without creating duplicate allocation records.
- **Approval-gated allocation:** Stores proposals as pending human approval; previewing an allocation does not deduct inventory.
- **Road routing:** Uses the OSRM driving-route service to calculate estimated distance, duration and GeoJSON geometry between warehouses and incidents.
- **Input and response validation:** Validates geographic coordinates and routing-provider measurements before returning route results.

Routing results are estimates. Traffic, disaster-related road closures and route safety are not independently verified.
## Local development

Requirements:
- Python 3.14
- Node.js and npm
- PostgreSQL 18
- Git

Clone:

```bash
git clone https://github.com/rakshityagi83/RESQNET.git
cd RESQNET
```

Frontend:

```bash
cd frontend
npm install
npm run dev
```

Backend setup:

```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Follow [docs/DEVELOPMENT_AUTH.md](docs/DEVELOPMENT_AUTH.md) for guarded local backend startup.

## Testing and verification

Previously recorded verification results:

| Test | Result |
|---|---:|
| Backend pytest suite | 548 passed |
| Frontend tests | 117 passed |
| PostgreSQL integration tests in CI | 94 passed |
| Frontend production build | Successful |
| Backend Docker image verification | Successful |

These are recorded test results, not a claim of exhaustive production certification.

## Staging

- Frontend: Vercel preview deployment.
- Backend: Render staging service.
- Database: Neon staging PostgreSQL.

Production services are separate and are not modified by local development.

## Documentation

- [Development Authentication](docs/DEVELOPMENT_AUTH.md)
- [Signed Login Proxy](docs/SIGNED_LOGIN_PROXY.md)
- [Neon Staging Migration](docs/NEON_STAGING_MIGRATION.md)
- [Vercel Staging Proxy](docs/VERCEL_STAGING_PROXY.md)
- [GDACS Monitoring](docs/GDACS_MONITORING.md)
- [GDACS Snapshot Persistence](docs/GDACS_SNAPSHOT_PERSISTENCE.md)
- [Observability](docs/OBSERVABILITY.md)
- [AI Analysis Quota](docs/AI_ANALYSIS_QUOTA.md)
- [Containerization](docs/CONTAINERIZATION.md)
- [Container CI](docs/CONTAINER_CI.md)

## Limitations

RESQNET is a software project and demonstration platform, not an operational emergency-response service.

- External disaster feeds may be delayed or unavailable.
- Historical and cached incidents are not live alerts.
- Allocation and route outputs require independent validation.
- The application does not dispatch emergency personnel or supplies.
- Staging verification is not production certification.

RESQNET must not be used as the sole source of information for real emergency decisions.

## Project

**RESQNET — Disaster Intelligence and Relief Coordination Network**

Repository: https://github.com/rakshityagi83/RESQNET
