# RESQNET frontend API configuration

This change enables session authentication in a production React build **only**
when the site is served over HTTPS from a non-local origin. It does not deploy
or expose the backend.

## Deployment topology

Serve the React static build and the FastAPI application under **one HTTPS
origin** (for example, `https://resqnet.example`). A trusted reverse proxy
must serve the static frontend and forward API routes such as `/auth/login`,
`/auth/session`, `/warehouses`, `/ready` and `/india-incidents` to FastAPI.
The frontend's API base is empty in production so fetch URLs resolve against
the same host. Proxy routing, TLS, DNS, and hosting configuration are **not**
provided by this patch.

Same-origin routing matches RESQNET's `Secure`, `HttpOnly`, `SameSite=Lax`
session cookies. Cross-origin API hosting is intentionally unsupported by
this frontend configuration; it requires a separate cookie/CORS/security
review.

## Environment behavior

| Runtime | API base | Authentication |
| --- | --- | --- |
| Vite dev at `http://localhost:5173` or `:5174` | `http://localhost:8000` by default; explicitly allowed `http://localhost:8001` | Enabled |
| Other development hostname | Same-origin relative requests | Disabled |
| HTTPS non-local production | Same-origin relative requests | Enabled |
| Local `vite preview` of production build | Same-origin relative requests | Disabled |
| Plain-HTTP public production | Rejected | Rejected |

`VITE_API_URL` may be omitted in production, or may equal the exact frontend
HTTPS origin. Another hostname, port, or scheme is rejected rather than
silently sending credentials there. In localhost development only
`http://localhost:8000` and `http://localhost:8001` are accepted as explicit API URLs.

**Do not store secrets in `VITE_*` variables:** Vite embeds these values in
public JavaScript bundles. The production backend requires its own server-side
secrets and the guarded `production_auth_app:create_app` entry point.

## Local verification

```powershell
cd frontend
node --test
npm run build
```

Local development auth should continue to work on `http://localhost:5173`
with `development_auth_app` running on port 8000 by default, or port 8001 when explicitly configured. Testing production login
requires the actual HTTPS reverse-proxy staging environment; `vite preview`
locally does not prove that cookie and session handling works in production.
