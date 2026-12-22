# RESQNET — Signed Login Proxy (Staging)

## Purpose

The Vercel staging frontend uses a server-side login proxy to establish
trusted client-IP attribution for login rate limiting.

Render's raw socket peer may be an ingress proxy rather than the original
visitor. Client-supplied forwarding headers must not be trusted directly.

## Active staging architecture

- Frontend: Vercel preview deployment for `resqnet-v2-dev`.
- Login route: `/auth/login` is rewritten to `/api/auth-login`.
- Function: `frontend/api/auth-login.js` signs a canonical, timestamped
  client-IP assertion using HMAC-SHA256.
- Backend: `backend/signed_login_proxy.py` validates the signature using
  constant-time comparison, canonical IP validation and a 120-second
  maximum clock-skew window.
- Enforcement: staging Render uses
  `RESQNET_REQUIRE_SIGNED_LOGIN_PROXY=1`.
- Signing key: `RESQNET_LOGIN_PROXY_HMAC_KEY` is configured server-side.
  The same secret must be configured on the Vercel function and staging
  Render. It must never be exposed through `VITE_*` variables.

The `/auth/login` rewrite must appear before the broader `/auth/:path*`
rewrite in `frontend/vercel.json`.

## Staging verification

The following staging checks have been completed:

- Admin login through the Vercel preview frontend.
- Dashboard access after login.
- Session persistence after refreshing the page.
- Logout and unauthenticated access after logout.
- Operator access to the admin-only pending allocations endpoint returns
  HTTP 403.
- Admin access to the same endpoint returns HTTP 200.

These checks verify the tested authentication and role-enforcement paths.
They do not constitute a complete security audit or production certification.

## Security requirements

- Keep `RESQNET_LOGIN_PROXY_HMAC_KEY` server-side and out of Git.
- Never trust arbitrary client-supplied `X-Forwarded-For`,
  `X-Real-IP` or custom visitor-IP headers.
- Keep `FORWARDED_ALLOW_IPS` unset unless a separately reviewed trusted
  proxy configuration explicitly requires it.
- Do not set `FORWARDED_ALLOW_IPS=*` on a publicly reachable backend.
- Keep the signing key distinct from other application secrets.
- Keep the Vercel function target restricted to staging.
- Keep production Vercel and Render configuration independent.
- A signature authenticates the proxy's IP assertion; it does not replace
  password verification, session authentication, CSRF protection or RBAC.
- Key rotation must be coordinated across Vercel and Render. A mismatch
  should fail closed.

## Limitations

This mechanism provides trusted login IP attribution. It does not prevent
distributed denial-of-service attacks or replace provider-level protections.

The staging smoke tests do not establish production readiness.

## Production boundary

The staging login proxy must not be reused for production by simply changing
its destination URL. Production requires an independently reviewed proxy
configuration, secrets, deployment settings and end-to-end verification.
