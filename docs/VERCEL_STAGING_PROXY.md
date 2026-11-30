# RESQNET Vercel staging reverse proxy

The Vite build uses a **same-origin** API base in HTTPS production. The `frontend/vercel.json` rewrites only known RESQNET API paths to the separate HTTPS Render backend. This keeps the browser's request URL on the Vercel staging host, matching the `Secure`, `HttpOnly`, `SameSite=Lax` session cookie and exact `FRONTEND_URL` origin policy. This is not authorization: FastAPI enforces authentication, RBAC and CSRF.

## Environments

- Frontend: `https://resqnet-git-resqnet-v2-dev-rt-e21e.vercel.app` (branch-specific preview address)
- Backend: `https://resqnet-staging-api.onrender.com` (Docker staging service)
- Vercel build framework: Vite, with **Root Directory `frontend`**, output `dist`.
- Render `FRONTEND_URL` must be exactly the Vercel branch URL above (without a trailing slash).
- Render `DATABASE_URL` must use the **direct** Neon staging connection with `postgresql+psycopg` and `sslmode=verify-full`; do not upload local `.env` or database files.
- Production domain `resqnet-mu.vercel.app` and the existing Render `main` service must remain untouched.

## Routes and protection

Only the existing app's API routes are proxied: `/auth/*`, warehouse, allocation, recommendation, routing and incident routes, plus `/health` and `/ready`. Do not add a broad `/:path*` rewrite; it can intercept frontend assets and normal routes. Sensitive API response paths specify `Cache-Control: private, no-store, max-age=0`. The backend must independently return appropriate no-store headers for responses containing private data, even on direct requests to its Render domain.

**Do not publicly recruit users or create real disaster-response operations yet.** The fresh Neon DB contains no staging accounts. Provision a new staging-only admin/operator by a separately reviewed secure procedure; do not copy development passwords or users. Verify CSRF, role enforcement, rate limiting, cookie scope and login/logout via the Vercel HTTPS host. With a reverse proxy, Render may see a proxy IP instead of the original client; assess and fix the authentication rate-limit IP model before multi-user exposure. Vercel Preview Deployment Protection may prevent outside visitors from accessing staging; keep it enabled during tests and do not share bypass secrets.

## Local verification

From `frontend` run `node --test` and `npm run build`. The Vercel rewrite file takes effect only on a new **Preview** deployment of `resqnet-v2-dev`, not on `localhost:5173`.

## Post-deployment smoke tests (no credentials)

1. Open `https://resqnet-git-resqnet-v2-dev-rt-e21e.vercel.app/health`. Verify the Render JSON `status: healthy`, not HTML.
2. Open `/ready` at the **same Vercel host**. Verify ready status and DB response, not HTML.
3. Load the dashboard from the Vercel branch URL. Verify no accidental calls to the separate Render hostname from the browser.
4. **Before testing login**, establish staging-only accounts and a safe process for rotating credentials. Authentication smoke tests are a separate checkpoint.

Vercel official documentation: https://vercel.com/docs/routing/rewrites
