# RESQNET — First Neon staging admin

This is a **staging-only** one-time account initialization. It is not a general production account manager. The operation refuses to create any account unless `public.users` is empty and the target is exactly the previously verified Neon staging endpoint.

The script performs a non-writing preflight, verifies the actual database name, schema, Alembic revision, and seven expected tables; uses a direct Neon connection with hostname-verified TLS; prompts privately for the connection URL and password; and requires explicit confirmation. Passwords are hashed using the application's Argon2id implementation. Nothing is copied from local PostgreSQL. There is no migration or schema change.

## Preflight (read-only)

From a **fresh PowerShell terminal** in `backend`, run:

```powershell
.\venv\Scripts\python.exe -m pytest -q tests\test_provision_neon_staging_admin.py
if ($LASTEXITCODE -ne 0) { throw 'Offline staging provisioning tests failed.' }
.\venv\Scripts\python.exe provision_neon_staging_admin.py --check
```

At the **hidden prompt**, paste the *direct* Neon `resqnet-staging` connection string from the Neon dashboard. It should point to the known endpoint (`ep-misty-pine-bivf7arm.c-5.ap-southeast-1.aws.neon.tech`) and database `neondb`. It must not contain `-pooler`. A successful check reports `Current staging account count: 0` and `CHECK COMPLETE: No data modified`. Stop if any other count or error appears. Do not paste secrets into chat or screenshots.

## Initialize the admin (writes one row only after explicit confirmation)

Once the read-only preflight succeeds and you've reviewed the target:

```powershell
.\venv\Scripts\python.exe provision_neon_staging_admin.py --create-admin
```

Paste the direct Neon staging URL privately, choose a **new unique password** of 16–128 characters (not your development admin password), confirm it, then type `CREATE RESQNET STAGING ADMIN` as requested. The username is `resqnet_staging_admin`. The script does not accept password values in command-line arguments and will refuse to run if any users already exist. Save the new password in your password manager; it cannot be recovered from the database.

## After creation

Open the protected Vercel Preview URL already bound to Render's `FRONTEND_URL` and test login, session recovery, logout, and blocked unauthenticated operations. Keep deployment protection enabled and **do not invite real users** before verifying rate-limit identity behavior behind Vercel/Render and reviewing cookie/CSRF handling. If login fails, do not retry repeatedly (rate limits apply). Don't run this script against the local database or against the existing production service.
