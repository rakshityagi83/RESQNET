# RESQNET — Neon Staging Database (Migration Record)

## Purpose

This document records the guarded initialization and current state of the
RESQNET staging PostgreSQL database. It is not a setup guide for a new
database.

## Staging database

- Provider: Neon
- Project: `resqnet-staging`
- Database: `neondb`
- Connection: direct Neon PostgreSQL endpoint with TLS verification.
- Environment: staging only.

No local development database was copied into this staging database.

## Migration state

The staging schema has been initialized using the guarded migration
procedure in `backend/migrate_neon_staging.py`.

The expected current Alembic revision is:

`c21f07e9a4bd`

The migration history includes the AI quota migration
`b7a1c9e2064d` and the later GDACS verified-snapshot migration
`c21f07e9a4bd`.

The migration script validates the intended database identity and
preconditions before allowing schema initialization. Its expected target
is deliberately restricted to the staging database.

## Account verification

The guarded staging account checks have been run in check-only mode.

- The expected staging admin account was found.
- The expected staging operator account was found.
- The database, migration revision, required tables and account roster
  passed the checks.
- Check-only mode made no database changes.

These checks do not disclose or document account passwords or secrets.

## Important: do not rerun initialization

The staging database is already initialized.

Do not run `backend/migrate_neon_staging.py` in migration mode or execute
`alembic upgrade head` against this existing staging database as part of
routine verification.

Do not run account creation commands merely to repeat the checks.
Use the provisioning scripts' check-only mode for read-only verification.

A future database or migration operation requires a separately reviewed
plan, an explicit target confirmation and an appropriate backup or
recovery strategy.

## Safety boundaries

- Keep staging credentials and connection strings out of Git.
- Do not copy production data into staging.
- Do not point staging scripts at the production database.
- Do not modify production Vercel or Render configuration as part of
  staging maintenance.
- Do not weaken the migration script's database identity checks.
- Treat schema changes as controlled operations, not routine cleanup.

## Scope and limitations

This record describes the verified staging setup. It does not claim that
the application is deployed for production disaster response, nor does it
replace backup, recovery, monitoring or operational procedures required
for a production service.
