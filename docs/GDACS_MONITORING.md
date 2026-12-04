# RESQNET: GDACS Operational Monitoring

This staging-only addition exposes `GET /ops/gdacs`, an **admin-only**,
read-only diagnostics endpoint. Authentication is the existing RESQNET session
cookie; unauthenticated requests receive 401, and operators receive 403.
Vercel rewrites the exact route to staging Render with
`Cache-Control: private, no-store, max-age=0`.

`feed` tracks observed fetch successes, failures, timeout category, attempted
retries, cache hits, last fetch duration, and snapshot read/write errors.
After 15 minutes without a new verified success, `feed_state` becomes
`unverified` (not an outage assertion); `last_success_age_seconds` reports
age. Values are **process-local**, reset on worker restart, and do not constitute
continuous upstream monitoring. `snapshot` shows only non-live availability,
UTC verified_at and age_seconds; it never publishes incident details.
The endpoint does **not** call GDACS or change data. `/ready` remains
database-only; an external provider failure must not take the API offline.

On three consecutive actual upstream fetch failures, one
`gdacs_repeated_failure_alert` ERROR log is emitted; a later success resets
the streak. Slow validated GDACS fetches (>=10s) log
`gdacs_slow_fetch` WARNING. Snapshot read/write failures log constant,
non-sensitive messages. HTTP request logs already emit request ID, route
template, status, duration; slow requests (>=3s) will be WARNING events.

**Important:** These are logs, not automated notifications. Future log-based
notification delivery requires explicit service/provider alert configuration.
No active polling occurs when the application is idle.

Browser verification, signed in as staging admin:
```js
const response = await fetch('/ops/gdacs', {
  credentials: 'same-origin', cache: 'no-store'
});
console.log(response.status, await response.json());
```
Do not copy cookies, URLs containing secrets, or credentials into support chat.
