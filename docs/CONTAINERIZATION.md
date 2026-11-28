# RESQNET backend containerization — build foundation

This checkpoint adds a **production-only backend Docker image**. It does not
create a publicly safe deployment by itself. The existing Windows/Cursor
`development_auth_app` workflow remains unchanged. The image runs
`production_auth_app:create_app`, which intentionally **fails to start** without
real validated production credentials, HTTPS frontend origin and a correctly
migrated hosted PostgreSQL database.

## Prerequisites

- Docker Engine / Docker Desktop installed and running; a network connection is
  required to obtain the base image and dependencies.
- Build on a trusted workstation and review the tracked source for hard-coded
  secrets. The `.dockerignore` uses a **deny-by-default allowlist** so local
  `.env` files, virtual environments, Git metadata, tests, archives and most
  personal files are excluded from the build context.
- Python 3.14 runtime (matches the project development major/minor version).
  Dependencies come from `backend/requirements.txt` and remain pinned.

## Build without loading production secrets

From the repository root in PowerShell:

```powershell
docker build -f backend/Dockerfile -t resqnet-backend:local backend
```

This builds an image; it does **not** start your application or connect to
PostgreSQL. No secret variables should be passed through Docker build arguments.

Verify the image's configured non-root user and entry point:

```powershell
docker image inspect resqnet-backend:local --format '{{.Config.User}}'
docker image inspect resqnet-backend:local --format '{{json .Config.Cmd}}'
docker run --rm --entrypoint python resqnet-backend:local -c "import production_auth_app; print('Production factory module present')"
```

The Dockerfile includes an in-container `/ready` probe. In a real deployment it
must report HTTP 200 after PostgreSQL becomes reachable. The app is expected to
**fail closed** without the full production environment; do not work around the
checks by relaxing them, pointing at local databases or using dummy credentials.

## Runtime restrictions (not yet deployed)

- Do not run the image with `--env-file backend/.env`, bake API keys into the
  image, or pass secrets via CLI history. Configure hosted secret injection.
- Application requires `RESQNET_ENV=production`,
  `RESQNET_ENABLE_PROD_AUTH=1`, `FRONTEND_URL` as an exact non-local HTTPS origin,
  PostgreSQL `DATABASE_URL` with `sslmode=verify-full`, and two independent stable
  HMAC secrets. See `docs/PRODUCTION_CONFIGURATION.md` for full details.
- Host the React build and FastAPI API behind **one trusted HTTPS reverse proxy**.
  Protect the container's direct HTTP port from the public internet.
- Do not enable Uvicorn's `--proxy-headers` for arbitrary clients. Before using
  a reverse proxy, explicitly set trusted proxy IPs and verify the login
  client-IP/rate-limiting behavior end to end. This still needs a separate
  deployment-security review.
- Alembic migrations must be run as a deliberate, authenticated **one-off job**
  against the correct database after a verified backup. They are **not** run
  automatically on app startup. Do not use the development database for this.
- PostgreSQL hosting, ingress/TLS/DNS, backup/restore testing, CI/CD,
  production alerting, staging login/logout/CSRF and deployment rollback have
  **not yet been implemented**.

## Local tests (Docker not required)

```powershell
cd backend
.\venv\Scripts\python.exe -m pytest -q tests/test_backend_container_config.py
.\venv\Scripts\python.exe -m pytest -q tests
```

This test module checks the Dockerfile and build-context policies **statically**.
A successful static test is not a substitute for an actual Docker image build,
security scan or deployed smoke test.
