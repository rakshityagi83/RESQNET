# RESQNET — guarded Neon staging schema initialization

One-time staging schema setup for the **new, empty** database `neondb` in the separate Neon project `resqnet-staging`. No local development data is copied.

## Safety model

- Run with the backend virtual environment in a **new process**; this tool does not edit `.env` files.
- Paste the secret **direct** Neon connection URL into a hidden `getpass` prompt, never into PowerShell command history or chat.
- Reject local hosts, pooled endpoints, wrong database name, nonstandard ports, unsupported URL options and plaintext TLS.
- Force verified TLS (`sslmode=verify-full`) and the installed `certifi` root certificate bundle. The script overrides the insecure `sslmode=require` default shown by some provider UI connection strings.
- Verify `neondb`, `public` schema, zero application tables and no `alembic_version` table before schema writes.
- Require Alembic's local migration head to match `b7a1c9e2064d`. The migration uses the **preflighted connection** via Alembic `Config.attributes["connection"]`.
- In `--migrate` mode, require explicit confirmation before applying migrations. Validate the resulting version and required tables afterward. PostgreSQL transactional DDL provides rollback if a migration fails.
- Never print the URL, password, database driver exception, or local `.env` secrets.

## Read-only preflight — do this first

1. In Neon console, open project **resqnet-staging**, branch **production**, and click **Connect**.
2. Choose the database **neondb**, switch **Connection pooling OFF** (direct connection), and copy the **connection string**. Do not use the "agent setup" prompt.
3. In Cursor's new PowerShell terminal:

```powershell
cd "C:\Users\rakshit\OneDrive\Desktop\RESQNET\backend"
.\venv\Scripts\python.exe migrate_neon_staging.py --check
```

Paste the Neon string at the hidden prompt; it won't be echoed. The script prints the target host and `neondb` identity, then verifies the fresh schema and prints `CHECK COMPLETE: No schema changes made`. If this check fails, stop and inspect the provider connection settings without sharing the URL.

## Initialize the schema — only after the read-only preflight passes

```powershell
cd "C:\Users\rakshit\OneDrive\Desktop\RESQNET\backend"
.\venv\Scripts\python.exe migrate_neon_staging.py --migrate
```

Paste the *same direct Neon string* at the hidden prompt. Verify the printed non-secret host and database match the earlier run, then type `MIGRATE resqnet-staging`. The script applies the existing RESQNET migrations, verifies the expected revision and tables, and exits.

**Do not run `alembic upgrade head` directly in the normal local backend terminal:** the existing Alembic environment imports the local database configuration. Do not overwrite `backend/.env` or copy a Neon secret into Git or chat.

## After migration

In Neon SQL Editor (project `resqnet-staging`, branch `production`), run:

```sql
SELECT version_num FROM public.alembic_version;
SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name;
```

Expected revision: `b7a1c9e2064d`. Next: configure the managed backend hosting environment and HTTPS frontend API proxy; this script does **not** deploy an app or create users.
