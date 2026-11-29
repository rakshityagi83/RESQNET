# RESQNET — Continuous integration for backend container images

This checkpoint adds a **build-only** GitHub Actions workflow at
`.github/workflows/backend-image.yml`. It catches Linux container build problems
before deployment. It deliberately **does not** log into a container registry,
publish an image, migrate a database, start the application against a real
PostgreSQL server, or deploy to the internet.

## When it runs

The image job triggers on pushes to `resqnet-v2-dev` and pull requests targeting
`main` or `resqnet-v2-dev` **when backend files or the image workflow change**.
It is also available via **Actions → RESQNET Backend Image Verification → Run workflow**.

GitHub Actions must be enabled on the repository; local commits alone do not
start the workflow. GitHub receives these changes only after an intentional
push. Pull requests from forks receive no secrets from this job.

## What the job verifies

1. Builds the production Docker image using `backend/Dockerfile` and the
   `backend/` context on a Linux GitHub-hosted runner.
2. Confirms the configured user is `10001:10001` and the startup command uses
   the guarded `production_auth_app:create_app` factory.
3. Imports the production entry point with **network access disabled**. It does
   not call `create_app` or connect to PostgreSQL.
4. Checks that `.env`, virtual environments, `.git`, test directories and local
   database files do not appear under `/app` in the image.

These checks complement existing backend unit/PostgreSQL integration workflows;
they do not replace them. They also do not provide vulnerability scanning,
image signing, a registry, staging secrets, HTTPS, hosted PostgreSQL, verified
proxy settings, backup/restore procedures or release/rollback automation.

## How to run the static guard tests locally

From the repository root in PowerShell:

```powershell
cd backend
.\venv\Scripts\python.exe -m pytest -q tests/test_backend_image_ci_config.py
.\venv\Scripts\python.exe -m pytest -q tests
```

To run the image checks locally, see `docs/CONTAINERIZATION.md`. Docker Desktop
must be running. No production credentials are required for either check.

## Safe release workflow (future milestone)

Before any actual deployment, choose a hosting environment, managed PostgreSQL
and domain/TLS arrangement. Provision secrets through the hosting provider's
secret manager. Design a dedicated staging environment, explicit backup and
migration job, least-privilege database role, trusted proxy configuration,
rate-limit/IP behavior, smoke tests and rollback strategy. Do not copy your
Windows development `.env` to a hosted container or loosen the production
startup guard merely to get the container running.
