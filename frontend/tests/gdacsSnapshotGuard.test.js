import test from 'node:test'
import assert from 'node:assert/strict'
import { isReadOnlyGdacsSnapshot, SNAPSHOT_MAX_AGE_SECONDS } from '../src/utils/gdacsSnapshotGuard.js'

const valid = () => ({
  source: 'GDACS',
  mode: 'last_known_good',
  current: false,
  verified_at: '2026-12-02T13:00:00Z',
  age_seconds: 120,
  total_events: 1,
  incidents: [{ id: 'GDACS-WF-5', location: 'Test' }]
})

test('only validated read-only GDACS reference is accepted', () => {
  assert.equal(isReadOnlyGdacsSnapshot(valid()), true)
  assert.equal(isReadOnlyGdacsSnapshot(null), false)
  assert.equal(isReadOnlyGdacsSnapshot({ ...valid(), current: true }), false)
  assert.equal(isReadOnlyGdacsSnapshot({ ...valid(), mode: 'live' }), false)
  assert.equal(isReadOnlyGdacsSnapshot({ ...valid(), verified_at: 'invalid' }), false)
  assert.equal(isReadOnlyGdacsSnapshot({ ...valid(), source: 'other' }), false)
  assert.equal(isReadOnlyGdacsSnapshot({ ...valid(), total_events: 9 }), false)
})

test('reject invalid and expired reference ages', () => {
  for (const age of [-1, 1.5, NaN, Infinity, SNAPSHOT_MAX_AGE_SECONDS + 1]) {
    assert.equal(isReadOnlyGdacsSnapshot({ ...valid(), age_seconds: age }), false)
  }
})

test('empty verified reference remains explicitly non-live', () => {
  assert.equal(isReadOnlyGdacsSnapshot({ ...valid(), incidents: [], total_events: 0 }), true)
})
