# RESQNET — Vercel and Render Staging Proxy

## Purpose

The RESQNET staging frontend is hosted on Vercel and communicates with
the staging FastAPI backend on Render through same-origin API rewrites.

This document describes the staging arrangement only. It is not a
production deployment guide.

## Staging environment

- Frontend: Vercel preview deployment for branch `resqnet-v2-dev`.
- Preview URL: `https://resqnet-git-resqnet-v2-dev-rt-e21e.vercel.app`
- Backend: `https://resqnet-staging-api.onrender.com`
- Database: Neon staging project `resqnet-staging`, database `neondb`.
- Production Vercel and Render services are separate and outside this
  staging configuration.

## Request routing

The frontend uses Vercel rewrites to forward API requests to the staging
Render backend.

The login route `/auth/login` is handled by the server-side function
`/api/auth-login` before the broader `/auth/:path*` rewrite.

The login function signs the client-IP assertion for backend validation.
See `docs/SIGNED_LOGIN_PROXY.md` for the security design and limitations.

Other API routes are forwarded through the configured staging rewrites.
Sensitive API responses use the configured no-store cache policy.

## Staging authentication verification

The following checks have been completed through the Vercel preview
frontend:

- Admin login succeeded.
- The dashboard loaded after login.
- The authenticated session persisted after a page refresh.
- Logout succeeded.
- Access after logout was unauthenticated.
- An operator request to the admin-only pending allocations endpoint
  returned HTTP 403.
- An admin request to the same endpoint returned HTTP 200.

The staging account verification scripts also confirmed that the
expected admin and operator accounts exist.

These results verify the tested login, session and role-enforcement
paths. They are not a complete security audit or a guarantee that every
API route has been tested.

## Security boundaries

- Keep staging secrets in the relevant provider's server-side environment
  configuration.
- Never expose signing keys or backend credentials through `VITE_*`
  variables.
- Keep the signed login proxy target restricted to the staging backend.
- Do not trust arbitrary client-supplied forwarding headers.
- Keep staging and production credentials, databases and deployments
  independent.
- Do not use this staging configuration as production configuration
  without a separate review and end-to-end verification.

## Operational limitations

This staging setup is intended for development, demonstration and
verification.

It does not establish production disaster-response readiness. Production
operation would require separately reviewed infrastructure, security,
backups, recovery procedures, monitoring and operational ownership.

## Production boundary

Do not change production Vercel or Render services while maintaining
this staging environment. Staging changes must remain scoped to the
`resqnet-v2-dev` preview and its staging backend.
