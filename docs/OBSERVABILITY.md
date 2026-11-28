# Request logging (development)

The HTTP middleware creates a random server-side `X-Request-ID` for every request.
The response header can be inspected in browser developer tools. The frontend
does not yet read the header from cross-origin JavaScript.
It emits a single JSON log line with `event`, `request_id`, `method`,
`route` (the parameterized route template), `status_code`, and `duration_ms`.
Unhandled exceptions add only `error_type` (not the exception message).

Logs deliberately omit original URLs, query strings, path parameter values,
client addresses, bodies, headers, cookies, session tokens, and credentials.
They are operational diagnostics, not an audit trail of user actions.

For local debugging, use `--no-access-log` with Uvicorn to avoid its separate
access log, which may otherwise include raw request targets. The structured
log output continues through the dedicated `resqnet.requests` logger.

Example:

```powershell
.\venv\Scripts\python.exe -m uvicorn development_auth_app:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

`/health` is liveness and `/ready` is PostgreSQL readiness. Neither is a
monitoring dashboard. This change does not add metrics storage, alerting,
log retention, distributed tracing, or production deployment configuration.
