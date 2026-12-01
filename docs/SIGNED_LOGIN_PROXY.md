# Signed login IP attribution — staged rollout

## Why

Our Vercel frontend uses external rewrites to a public Render FastAPI service.
Render's raw socket peer is an ingress proxy, not necessarily a visitor.
Never accept `X-Forwarded-For`, `X-Real-IP`, or custom visitor-IP headers
from clients at Render without an authenticated upstream boundary.

## Components (code only; NOT YET ACTIVE)

- `frontend/api/auth-login.js` is a **server-side** Vercel Function, which
  reads Vercel's overwritten `x-forwarded-for` header, signs a canonical
  timestamped IP assertion, and forwards the login request to Render.
- `backend/signed_login_proxy.py` validates that assertion using HMAC-SHA256,
  constant-time comparison, canonical IP syntax and a 120-second time window.
- `backend/auth_api.py` keeps the legacy socket peer behavior unless the
  environment flag is enabled, so committing this code does not disrupt
  existing deployments.
- The function has a hardcoded **staging-only** Render target. Do not reuse
  this function or rewrite for the production frontend until that endpoint
  has been designed and configured independently.

## Activation requires a separate, deliberate step

1. Generate **one random 32+ byte signing key**. Configure the exact same
   string as server-side `RESQNET_LOGIN_PROXY_HMAC_KEY` in **staging-only**
   Vercel function environments and staging Render. Do not prefix with `VITE_`
   or expose it in frontend JavaScript. The key must be distinct from other
   RESQNET secrets.
2. Verify that Vercel's staging frontend function serves a POST at
   `/api/auth-login`, with a legitimate cookie and proper 401 / 429 handling.
   The function is inert unless the route is explicitly rewritten.
3. In `frontend/vercel.json`, add a rewrite **before** the broad `/auth/:path*`
   rewrite, mapping `/auth/login` to `/api/auth-login`. Make sure this is
   **branch-scoped**; never accidentally affect the old production frontend.
4. Test correct login via Vercel and see no 503/502 responses. Confirm
   logout, refresh persistence, and RBAC.
5. Only then set `RESQNET_REQUIRE_SIGNED_LOGIN_PROXY=1` on **staging Render**.
   This makes direct untrusted login POSTs on Render return 403, while
   valid Vercel login requests continue to work. Test before public use.
6. Keep `FORWARDED_ALLOW_IPS` unset. Never set `*` on a publicly reachable
   Render backend.

## Safety and limitations

- Browser may call the public Render API directly, but the enforced login
  route will require a valid Vercel function signature; forged headers fail.
- A signature covers a **specific login route** and timestamped client IP;
  it does not authorize the login itself. Password and origin checks still
  run normally. Use HTTPS between both providers and keep the key secret.
- This secures IP *attribution* for logins, not distributed denial-of-service
  prevention. Retain username limits and provider edge protections.
- Both service clocks must be synchronized; max skew is 120 seconds.
- Do not send the signing key or database credentials in chat or Git.
- Rotate keys through a coordinated two-service deployment. A key mismatch
  intentionally fails closed; do not silently revert to arbitrary headers.
