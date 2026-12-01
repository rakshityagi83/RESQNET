// Server-side Vercel Function for /auth/login (activated by a later rewrite).
// Vercel sanitizes x-forwarded-for at its edge; NEVER take the IP from JSON,
// query strings, or user-defined forwarding headers.
import { createHmac } from 'node:crypto';
import { isIP } from 'node:net';

const BACKEND_LOGIN_URL = 'https://resqnet-staging-api.onrender.com/auth/login';

export function signLoginRequest(secret, ip, timestamp) {
  const message = `resqnet-login-v1\n${timestamp}\n${ip}\nPOST\n/auth/login`;
  return createHmac('sha256', secret).update(message, 'ascii').digest('hex');
}

function fail(res, status, detail) {
  res.setHeader('Cache-Control', 'no-store');
  return res.status(status).json({ detail });
}

export default async function handler(req, res) {
  if (req.method !== 'POST') {
    res.setHeader('Allow', 'POST');
    return fail(res, 405, 'Method not allowed');
  }

  const secret = process.env.RESQNET_LOGIN_PROXY_HMAC_KEY;
  if (!secret || Buffer.byteLength(secret, 'utf8') < 32) {
    return fail(res, 503, 'Login gateway not configured');
  }

  // Vercel overwrites this header; reject unexpected chains rather than guess.
  const rawIp = req.headers['x-forwarded-for'];
  const ipType = typeof rawIp === 'string' ? isIP(rawIp) : 0;
  if (!ipType) {
    return fail(res, 503, 'Client address unavailable');
  }
  // Canonicalize IPv6 to match Python's ipaddress serializer.
  const ip = ipType === 6
    ? new URL(`http://[${rawIp}]`).hostname.slice(1, -1)
    : rawIp;

  const origin = req.headers.origin;
  if (typeof origin !== 'string' || !origin.startsWith('https://')) {
    return fail(res, 403, 'Origin required');
  }

  const contentType = req.headers['content-type'];
  if (typeof contentType !== 'string' ||
      !/^application\/json(?:\s*;|\s*$)/i.test(contentType)) {
    return fail(res, 415, 'JSON required');
  }

  if (!req.body || Array.isArray(req.body) || typeof req.body !== 'object') {
    return fail(res, 400, 'Invalid login body');
  }

  const body = JSON.stringify(req.body);
  if (Buffer.byteLength(body, 'utf8') > 2048) {
    return fail(res, 413, 'Login body too large');
  }

  const timestamp = String(Math.floor(Date.now() / 1000));
  const signature = signLoginRequest(secret, ip, timestamp);

  try {
    const upstream = await fetch(BACKEND_LOGIN_URL, {
      method: 'POST',
      redirect: 'manual',
      signal: AbortSignal.timeout(35000),
      headers: {
        'Accept': 'application/json',
        'Content-Type': 'application/json',
        'Origin': origin,
        'X-Resqnet-Login-IP': ip,
        'X-Resqnet-Login-Timestamp': timestamp,
        'X-Resqnet-Login-Signature': signature,
      },
      body,
    });

    // Do not forward an unexpected redirect to a different host.
    if (upstream.status >= 300 && upstream.status < 400) {
      return fail(res, 502, 'Unexpected login backend redirect');
    }

    res.setHeader('Cache-Control', 'no-store');
    const type = upstream.headers.get('content-type');
    if (type) res.setHeader('Content-Type', type);
    const retryAfter = upstream.headers.get('retry-after');
    if (retryAfter) res.setHeader('Retry-After', retryAfter);
    const cookies = upstream.headers.getSetCookie?.() || [];
    if (cookies.length) res.setHeader('Set-Cookie', cookies);

    return res.status(upstream.status).send(await upstream.text());
  } catch {
    return fail(res, 502, 'Login backend unavailable');
  }
}
