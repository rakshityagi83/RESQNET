# RESQNET — Staging operator and RBAC verification

This script creates **one** operator in the already-initialized `resqnet-staging` Neon PostgreSQL database. It requires the exact known direct Neon host, hostname-verified TLS, correct migration and tables, and an existing active admin account `resqnet_staging_admin`. It will refuse unexpected users or an existing operator. It does not change the admin, local PostgreSQL, or preexisting production service.

## 1. Offline safety tests

From `backend` in a fresh PowerShell terminal:

```powershell
.\venv\Scripts\python.exe -m pytest -q tests\test_provision_neon_staging_operator.py
```

## 2. Read-only preflight

```powershell
.\venv\Scripts\python.exe provision_neon_staging_operator.py --check
```

Paste the **direct** connection string for the `resqnet-staging` Neon project into the hidden prompt. The script prints only the approved host, database, and whether the operator already exists. The expected status before first creation is `Operator account status: absent` and `CHECK COMPLETE: No data modified`. Do not share the connection string.

## 3. Create staging operator (one intentional database write)

Only after reviewing a successful preflight:

```powershell
.\venv\Scripts\python.exe provision_neon_staging_operator.py --create-operator
```

Choose a new unique 16–128-character operator password (not the admin or local password). Type exactly `CREATE RESQNET STAGING OPERATOR` at the final confirmation prompt. Save the password securely. Username: `resqnet_staging_operator`. No CLI flag accepts passwords or connection strings; input is hidden and not saved to files or environment variables.

## 4. Browser RBAC test (read-only)

Sign out of the staging admin account, then sign in to the **Vercel Preview** dashboard as the staging operator. Check operator role in the UI. In the browser developer console, run:

```javascript
fetch('/allocations/pending?limit=1', {
  method: 'GET', credentials: 'include', cache: 'no-store'
}).then(response => console.log('Operator admin-queue status:', response.status))
```

Expected `403` (operator denied access to administrator queue). The route is GET-only and does not create allocations. Sign out, sign in as admin, repeat the same GET test and expect `200` for the empty or available admin queue. Never paste cookies or credentials into shared logs. Stay on Preview; do not change Vercel Production or Render production.

The operator role is not proof of full production security. Before external users, review proxy-aware login rate limiting, protected writes/CSRF and backend cookie handling, and test rate limits safely without intentionally triggering a lockout.
