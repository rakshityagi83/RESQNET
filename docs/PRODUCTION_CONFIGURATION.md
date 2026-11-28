# RESQNET production backend configuration (foundation only)

The `production_auth_app:create_app` factory is a **fail-closed preparation step**, not a complete deployment. Do **not** expose the current localhost development server publicly. The frontend still needs a production API/auth refactor, and HTTPS ingress, hosted PostgreSQL, migration automation, backups and staging validation are not configured yet.

## Required deployment environment variables

- `RESQNET_ENV=production`
- `RESQNET_ENABLE_PROD_AUTH=1`
- `FRONTEND_URL=https://your-actual-domain.example` (exact origin, no path)
- `DATABASE_URL=postgresql+psycopg://...@your-db-host:5432/your-db?sslmode=verify-full` (set securely in a secrets manager; use your provider's CA certificate when required, via `sslrootcert`)
- `RESQNET_CSRF_HMAC_KEY` — persistent random secret, at least 32 non-whitespace bytes
- `RESQNET_RATE_LIMIT_HMAC_KEY` — a **different** persistent random secret, at least 32 non-whitespace bytes
- `GEMINI_API_KEY` — configure only if enabling AI analysis; never commit it

The factory rejects plaintext PostgreSQL transport, loopback/local database hosts, the isolated test database, invalid HTTPS frontend origins, weak/reused secrets, and libpq host-address/service overrides. It verifies the expected Alembic revision, required tables, database identity, `public` search path, and `READ COMMITTED` isolation at startup. Database startup errors do not print the raw connection exception.

Both HMAC keys must be **stable across server restarts and workers**. Regenerating them on every restart disrupts active sessions, CSRF tokens and login-rate-limit fingerprints. Use a secret manager and plan key rotation deliberately.

## Important deployment restrictions

- Do not point this factory at `resqnet_db` on your laptop, or use the `.env` file from development as a production secret source.
- Do not start the factory with synthetic/example hostnames or passwords.
- Deploy frontend and API behind a single HTTPS site where possible. The current cookie uses `HttpOnly`, `Secure` in production, and `SameSite=Lax`; a cross-site deployment needs a separate threat-model review.
- HTTPS termination, reverse-proxy routing, proxy-header trust, production React API configuration, and staging tests must be completed **before public deployment**.
- Keep `development_auth_app.py` and `local_auth_app.py` unchanged and local-only.

## Local validation (no production credentials required)

From `backend`:

```powershell
.\venv\Scripts\python.exe -m pytest -q tests/test_production_auth_app.py
.\venv\Scripts\python.exe -m pytest -q tests
```

The tests deliberately do **not** contact any hosted database or service. A real production start is deferred until infrastructure and frontend integration are ready.
