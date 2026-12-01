import test from 'node:test';
import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
import handler, { signLoginRequest } from '../api/auth-login.js';

const key = `test-only-${'s'.repeat(48)}`;

function makeResponse() {
  const headers = new Map();
  return {
    headers,
    code: null,
    body: null,
    setHeader(name, value) { headers.set(name.toLowerCase(), value); return this; },
    status(status) { this.code = status; return this; },
    json(value) { this.body = value; return this; },
    send(value) { this.body = value; return this; },
  };
}

function makeRequest(extra = {}) {
  return {
    method: 'POST',
    headers: {
      'x-forwarded-for': '203.0.113.21',
      origin: 'https://resqnet.example',
      'content-type': 'application/json',
    },
    body: { username: 'testuser', password: 'not-a-real-password' },
    ...extra,
  };
}

async function withGateway(fn) {
  const originalSecret = process.env.RESQNET_LOGIN_PROXY_HMAC_KEY;
  const originalFetch = globalThis.fetch;
  process.env.RESQNET_LOGIN_PROXY_HMAC_KEY = key;
  try { await fn(); } finally {
    if (originalSecret === undefined) delete process.env.RESQNET_LOGIN_PROXY_HMAC_KEY;
    else process.env.RESQNET_LOGIN_PROXY_HMAC_KEY = originalSecret;
    globalThis.fetch = originalFetch;
  }
}

test('cross-language HMAC signing payload is deterministic', () => {
  const msg = 'resqnet-login-v1\n1234567890\n203.0.113.21\nPOST\n/auth/login';
  const expected = createHmac('sha256', key).update(msg, 'ascii').digest('hex');
  assert.equal(signLoginRequest(key, '203.0.113.21', '1234567890'), expected);
});

test('rejects non-POST requests without contacting backend', async () => {
  const res = makeResponse();
  await handler(makeRequest({ method: 'GET' }), res);
  assert.equal(res.code, 405);
});

test('rejects missing signing key', async () => {
  await withGateway(async () => {
    delete process.env.RESQNET_LOGIN_PROXY_HMAC_KEY;
    const res = makeResponse();
    await handler(makeRequest(), res);
    assert.equal(res.code, 503);
  });
});

test('rejects spoofable IP lists and invalid addresses', async () => {
  await withGateway(async () => {
    for (const ip of ['203.0.113.21, 198.51.100.3', 'untrusted', undefined]) {
      const req = makeRequest();
      req.headers['x-forwarded-for'] = ip;
      const res = makeResponse();
      await handler(req, res);
      assert.equal(res.code, 503);
    }
  });
});

test('rejects missing origin and non-JSON input', async () => {
  await withGateway(async () => {
    for (const headers of [
      { origin: undefined },
      { 'content-type': 'text/plain' },
    ]) {
      const req = makeRequest();
      Object.assign(req.headers, headers);
      const res = makeResponse();
      await handler(req, res);
      assert.equal(res.code, headers.origin === undefined && Object.hasOwn(headers, 'origin') ? 403 : 415);
    }
  });
});

test('valid request is signed, forwarded, and login cookie preserved', async () => {
  await withGateway(async () => {
    let observed;
    globalThis.fetch = async (url, options) => {
      observed = { url, options };
      return {
        status: 200,
        headers: {
          get(name) { return name === 'content-type' ? 'application/json' : null; },
          getSetCookie() { return ['resqnet_session=opaque; HttpOnly; Secure; SameSite=Lax; Path=/']; },
        },
        text: async () => '{"message":"Login successful"}',
      };
    };
    const res = makeResponse();
    await handler(makeRequest(), res);
    assert.equal(res.code, 200);
    assert.equal(res.headers.get('cache-control'), 'no-store');
    assert.equal(res.headers.get('set-cookie').length, 1);
    assert.equal(observed.options.redirect, 'manual');
    assert.equal(observed.options.headers.Origin, 'https://resqnet.example');
    const h = observed.options.headers;
    assert.equal(h['X-Resqnet-Login-IP'], '203.0.113.21');
    assert.equal(h['X-Resqnet-Login-Signature'], signLoginRequest(key, h['X-Resqnet-Login-IP'], h['X-Resqnet-Login-Timestamp']));
    assert.equal(observed.url, 'https://resqnet-staging-api.onrender.com/auth/login');
  });
});

test('unexpected backend redirects rejected', async () => {
  await withGateway(async () => {
    globalThis.fetch = async () => ({ status: 302, headers: { get: () => null } });
    const res = makeResponse();
    await handler(makeRequest(), res);
    assert.equal(res.code, 502);
  });
});

test('backend errors do not expose internal exception details', async () => {
  await withGateway(async () => {
    globalThis.fetch = async () => { throw new Error('private network detail'); };
    const res = makeResponse();
    await handler(makeRequest(), res);
    assert.equal(res.code, 502);
    assert.doesNotMatch(JSON.stringify(res.body), /private network detail/);
  });
});
