# RESQNET authenticated development mode (localhost only)

This is a deliberately restricted entry point for `resqnet_db` on PostgreSQL 18.
It does **not** deploy RESQNET or replace the existing isolated
`local_auth_app.py` / `resqnet_test_concurrency` testing setup.

## Guardrails

- Explicit opt-in: `RESQNET_ENABLE_DEV_AUTH=1` and `RESQNET_ENV=development`.
- The only accepted database destination is
  `postgresql+psycopg://...@127.0.0.1:5432/resqnet_db` without URL query overrides.
- The only accepted browser origins are `http://localhost:5173` and
  `http://localhost:5174`, configured via `FRONTEND_URL`.
- Independent, strong `RESQNET_CSRF_HMAC_KEY` and
  `RESQNET_RATE_LIMIT_HMAC_KEY` are required (>=32 nonwhitespace bytes).
- Startup checks PostgreSQL host, port, DB identity, migration revision,
  transaction isolation and all six required tables before loading the API.
- Existing auth cookies, CSRF, role authorization and login throttling remain
  intact. Nothing is modified in the existing test-only app.
- **Not** a production entry point. Do not expose this server to the internet.

## Test the code (does not touch PostgreSQL)

From `backend` in your existing virtual environment:

```powershell
.\venv\Scripts\python.exe -m pytest -q tests\test_development_auth_app.py
```

## Run the development app

From `backend` in a **new** PowerShell terminal, set the following process-local
values. Do not paste secrets into chat or check them into Git:

```powershell
$env:RESQNET_ENV = 'development'
$env:RESQNET_ENABLE_DEV_AUTH = '1'
$env:FRONTEND_URL = 'http://localhost:5173'
$env:RESQNET_CSRF_HMAC_KEY = (& .\venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))")
$env:RESQNET_RATE_LIMIT_HMAC_KEY = (& .\venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))")
```

The source uses `DATABASE_URL` from your existing `backend/.env` unless a
process-level variable overrides it. It must point to `resqnet_db` at
`127.0.0.1:5432`, with the latest Alembic migration applied. If your existing
URL uses `localhost` rather than `127.0.0.1`, adjust **only the host** in your
private configuration after confirming the destination is correct.

Without touching the existing server on port 8000, run:

```powershell
.\venv\Scripts\python.exe -m uvicorn development_auth_app:create_app --factory --host 127.0.0.1 --port 8001
```

Open a second terminal to verify the experimental process:

```powershell
Invoke-RestMethod http://127.0.0.1:8001/health
(Invoke-RestMethod http://127.0.0.1:8001/openapi.json).paths.PSObject.Properties.Name | Where-Object { $_ -like '/auth/*' }
```

If startup fails, stop and investigate; do not change security flags or database
names to get around the guards. The existing server on 8000 is unaffected.

## Create accounts after server verification

Use the **same** PowerShell terminal variables in the backend directory:

```powershell
.\venv\Scripts\python.exe provision_development_user.py --username resqnet_dev_admin --role admin
.\venv\Scripts\python.exe provision_development_user.py --username resqnet_dev_operator --role operator
```

This is the only expected database write in this setup, and it creates two
accounts you explicitly request. Passwords are entered privately through
`getpass` and are never printed. Each operation verifies the development DB
identity and schema before writing. An account cannot be provisioned in the
test database using this command.

## Browser integration

The frontend defaults to `http://localhost:8000` when `VITE_API_URL` is not
set. It also supports explicitly configured local backend URLs on ports 8000
and 8001.

For browser testing against a backend running on port 8001, set
`VITE_API_URL=http://localhost:8001` in the frontend's private
`.env.local` file, then restart the Vite development server so the setting
takes effect. For the normal local setup, use `http://localhost:8000`.

Keep local environment files private and do not commit them. Verify the
active API destination in the browser's Network panel before testing.
