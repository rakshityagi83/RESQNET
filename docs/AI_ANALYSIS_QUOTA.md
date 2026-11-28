# AI analysis quota (development)

`GET /analyze-incident/{incident_id}` requires a logged-in operator or admin.
It now also requires an available PostgreSQL quota slot. This protects the
paid Gemini integration against repeated requests from any one account.

- **Limit:** 5 attempts per authenticated user per rolling-from-first-request fixed 15-minute window.
- **Persistence:** `ai_analysis_quotas` PostgreSQL table, one row per user.
- **Atomicity:** PostgreSQL `INSERT ... ON CONFLICT DO UPDATE ... WHERE`
  prevents concurrent workers from exceeding the quota.
- **Exhaustion:** HTTP `429`, `Retry-After` seconds, `Cache-Control: no-store`.
- **DB unavailable:** Fail closed with HTTP `503`; never call Gemini.
- **Accounting:** Slots are consumed before incident lookup; failed provider
  requests and missing incident IDs still count.
- **Scope:** Per-user quota only. A deployment-wide quota/cost budget and
  upstream timeouts should be added before production release.

## Schema migration

Revision: `b7a1c9e2064d` (from `8f27c4b19d62`). The migration
adds `ai_analysis_quotas`. All guarded dev/test entry points now require
the new revision and must NOT be started until it is applied.

Use Alembic with the intended database explicitly selected, verify
the database identity and take a backup before migrating non-disposable
data. Do not copy secrets or database URLs into chat.

## Tests

- `tests/test_ai_analysis_access.py` mocks external AI calls and quota
  consumption, and asserts quota refusal happens before the GDACS fetch.
- `tests_postgres/test_ai_quota_postgres.py` uses only the dedicated isolated
  test database and tests exhaustion, window expiry and concurrency.
- Existing PostgreSQL tests have their expected migration revision updated.

**Note:** This is a development-stage protection, not a complete
production billing, observability, or tenant-wide cost control system.
