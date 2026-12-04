import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const config = JSON.parse(readFileSync(new URL('../vercel.json', import.meta.url), 'utf8'))
const apiOrigin = 'https://resqnet-staging-api.onrender.com'
const routes = [
  '/auth/login', '/auth/:path*', '/warehouses', '/warehouses/:path*',
  '/allocations/:path*', '/allocation/:path*',
  '/recommendations/:path*', '/routing/:path*',
  '/analyze-incident/:path*', '/india-incidents/snapshot',
  '/india-incidents', '/historical-incidents', '/priority-incidents', '/incidents',
  '/ops/gdacs', '/health', '/ready'
]

test('Vercel proxy config is valid JSON with supported routing keys', () => {
  assert.deepEqual(Object.keys(config).sort(), ['headers', 'rewrites'])
  assert.ok(Array.isArray(config.rewrites))
  assert.ok(Array.isArray(config.headers))
})

test('proxy has an exact allowlist of RESQNET API route patterns', () => {
  assert.deepEqual(config.rewrites.map(rule => rule.source), routes)
})

test('all non-login rewrites use the same expected HTTPS staging backend', () => {
  for (const rule of config.rewrites) {
    if (rule.source === '/auth/login') {
      assert.equal(rule.destination, '/api/auth-login')
      continue
    }
    assert.equal(rule.destination, apiOrigin + rule.source)
    assert.equal(new URL(rule.destination).origin, apiOrigin)
  }
})

test('signed login route is exact, first, and never bypassed by auth wildcard', () => {
  assert.deepEqual(config.rewrites[0], {
    source: '/auth/login',
    destination: '/api/auth-login'
  })
  assert.deepEqual(config.rewrites[1], {
    source: '/auth/:path*',
    destination: apiOrigin + '/auth/:path*'
  })
  assert.deepEqual(
    config.rewrites.filter(rule => rule.destination.startsWith('/api/'))
      .map(rule => rule.source),
    ['/auth/login']
  )
})

test('proxy never rewrites the React root, assets, or arbitrary URLs', () => {
  for (const source of config.rewrites.map(rule => rule.source)) {
    assert.ok(!['/', '/:path*', '/(.*)', '/assets/:path*'].includes(source))
    assert.ok(!source.startsWith('/api/'))
  }
})

test('auth, inventory, allocation and queue paths have no-store policy', () => {
  const protectedPaths = [
    '/auth/:path*', '/allocations/:path*', '/allocation/:path*',
    '/warehouses', '/warehouses/:path*', '/india-incidents/snapshot', '/ops/gdacs'
  ]
  for (const source of protectedPaths) {
    const headerRule = config.headers.find(rule => rule.source === source)
    assert.ok(headerRule, `Missing cache rule for ${source}`)
    assert.deepEqual(headerRule.headers, [
      { key: 'Cache-Control', value: 'private, no-store, max-age=0' }
    ])
  }
})

test('no rewrite targets production frontend or local development services', () => {
  const serialized = JSON.stringify(config)
  assert.ok(!serialized.includes('resqnet-mu.vercel.app'))
  assert.ok(!serialized.includes('localhost'))
  assert.ok(!serialized.includes('127.0.0.1'))
})

test('essential auth, health and readiness paths remain routable', () => {
  for (const path of ['/auth/:path*', '/health', '/ready']) {
    assert.ok(config.rewrites.some(rule => rule.source === path))
  }
})

test('static JSON does not embed credentials or permissive proxy headers', () => {
  const serialized = JSON.stringify(config)
  for (const token of ['password', 'apikey', 'secret', 'authorization', 'Access-Control-Allow-Origin']) {
    assert.ok(!serialized.toLowerCase().includes(token.toLowerCase()))
  }
})

test('verified GDACS reference route is separate and not cached publicly', () => {
  const snapshotIndex = config.rewrites.findIndex(rule => rule.source === '/india-incidents/snapshot')
  const liveIndex = config.rewrites.findIndex(rule => rule.source === '/india-incidents')
  assert.ok(snapshotIndex >= 0 && snapshotIndex < liveIndex)
  assert.equal(config.rewrites[snapshotIndex].destination, apiOrigin + '/india-incidents/snapshot')
  assert.ok(config.headers.some(rule => rule.source === '/india-incidents/snapshot' &&
    rule.headers.some(header => header.key === 'Cache-Control' && header.value.includes('no-store'))))
})

test('admin-only GDACS operations route never permits caching', () => {
  const rule = config.rewrites.find(item => item.source === '/ops/gdacs')
  assert.ok(rule)
  assert.equal(rule.destination, apiOrigin + '/ops/gdacs')
  assert.deepEqual(
    config.headers.find(item => item.source === '/ops/gdacs').headers,
    [{ key: 'Cache-Control', value: 'private, no-store, max-age=0' }]
  )
})
