# RESQNET — Persistent GDACS verified snapshots

**Scope:** Only `resqnet-v2-dev` and the existing Neon-backed Render staging
service. The live GDACS endpoint still requires a verified upstream response;
database snapshots **never** become active alerts or allocation targets.

## Deployment phases

1. The code supports old Alembic revision `b7a1c9e2064d` and new
   `c21f07e9a4bd` during the **temporary additive migration window**.
   Old schema continues to use the in-memory snapshot, without table access.
2. An operator runs the guarded migration against the **direct**, authenticated
   and hostname-verified TLS Neon staging `neondb` endpoint only.
3. After applying the new table, verified incident fetches upsert the most recent
   India snapshot in PostgreSQL. The endpoint can then read it after Render
   worker restarts. The snapshot remains reference-only, expires after 24h, and
   does not fabricate data when GDACS is unreachable.
4. After successful migration and smoke testing, remove transitional
   old-revision allowance in `production_auth_app.py` and
   `development_auth_app.py`. Do **not** enforce the new revision before
   upgrading the relevant database.

## Staging migration — explicit operator step

Do **not** run against production or the local test DB. In Cursor PowerShell,
from `backend`, with the Python venv available:

```powershell
.\venv\Scripts\python.exe upgrade_neon_staging_snapshot.py --check
```

The script prompts **privately** for the direct Neon staging URL; it requires the **pinned, exact staging Neon host**, database `neondb`,
and strict TLS hostname verification. PostgreSQL routing overrides are rejected.
Get the URL from the known, authorized Neon staging connection settings.
Never paste credentials into chat, version control, or shell command history.

The read-only check must report old revision `b7a1c9e2064d` (or already-upgraded
revision `c21f07e9a4bd`). Check that you're on the intended staging DB.

Then, **only when ready to upgrade staging**, run:

```powershell
.\venv\Scripts\python.exe upgrade_neon_staging_snapshot.py --migrate
```

Enter the requested exact confirmation in the terminal. The migration is
transactional, creates only `gdacs_verified_snapshots`, and verifies
the schema revision before committing. Existing warehouses, users, sessions,
allocations and quotas are untouched.

## Verification

- After any successful GET `/india-incidents`, GET
  `/india-incidents/snapshot` returns `mode: "last_known_good"`,
  `current:false`, `verified_at`, and `age_seconds`.
- After a backend restart, the snapshot should still appear if a successful
  fetch occurred within the last 24 hours.
- A snapshot older than 24 hours must be rejected (503 when none newer exists).
- No snapshots may be read as authoritative active incidents.

**Remaining limitation:** Upstream GDACS timeouts remain possible; persistence
preserves previously verified **reference** data, not live disaster availability.
