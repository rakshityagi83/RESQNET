import test from 'node:test'
import assert from 'node:assert/strict'

import { resolveApiConfig } from '../src/services/apiConfig.js'

function config(origin, mode = 'production', configuredUrl = '') {
  const url = new URL(origin)
  return resolveApiConfig({
    mode,
    origin: url.origin,
    hostname: url.hostname,
    port: url.port,
    protocol: url.protocol,
    configuredUrl
  })
}

test('localhost Vite dev allows only the two approved backend ports and enables auth', () => {
  assert.deepEqual(config('http://localhost:5173', 'development'), {
    baseUrl: 'http://localhost:8000', authEnabled: true
  })

  assert.deepEqual(config('http://localhost:5174', 'development'), {
    baseUrl: 'http://localhost:8000', authEnabled: true
  })

  assert.deepEqual(config('http://localhost:5173', 'development', 'http://localhost:8001'), {
    baseUrl: 'http://localhost:8001', authEnabled: true
  })

  assert.deepEqual(config('http://localhost:5174', 'development', 'http://localhost:8001'), {
    baseUrl: 'http://localhost:8001', authEnabled: true
  })
})

test('localhost dev rejects arbitrary credential destinations', () => {
  assert.throws(
    () => config('http://localhost:5173', 'development', 'https://evil.example'),
    /Unsafe development API destination/
  )
})

test('non-local dev origin cannot enable authentication', () => {
  assert.deepEqual(config('http://192.0.2.7:5173', 'development'), {
    baseUrl: '', authEnabled: false
  })
})

test('production HTTPS enables same-origin authentication', () => {
  assert.deepEqual(config('https://resqnet.example'), {
    baseUrl: '', authEnabled: true
  })
})

test('production accepts only its own explicitly configured API origin', () => {
  assert.deepEqual(config('https://resqnet.example', 'production', 'https://resqnet.example'), {
    baseUrl: '', authEnabled: true
  })
  assert.throws(
    () => config('https://resqnet.example', 'production', 'https://api.resqnet.example'),
    /same HTTPS origin/
  )
})

test('insecure public production origin is refused', () => {
  assert.throws(
    () => config('http://resqnet.example'),
    /requires HTTPS/
  )
})

test('production localhost preview never falls back to the dev API', () => {
  assert.deepEqual(config('http://localhost:4173'), {
    baseUrl: '', authEnabled: false
  })
  assert.throws(
    () => config('http://localhost:4173', 'production', 'http://localhost:8000'),
    /Unsafe production preview API destination/
  )
})

test('unknown mode and malformed origin fail closed', () => {
  assert.throws(() => config('https://resqnet.example', 'staging'), /Unknown/)
  assert.throws(() => resolveApiConfig({
    mode: 'production', origin: 'https://resqnet.example/path',
    protocol: 'https:', hostname: 'resqnet.example', port: ''
  }), /Invalid frontend origin/)
})
