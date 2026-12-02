// Only deliberately non-live and timestamped GDACS references may be shown.
export const SNAPSHOT_MAX_AGE_SECONDS = 24 * 60 * 60

export function isReadOnlyGdacsSnapshot(data) {
  return data?.source === 'GDACS' &&
    data?.mode === 'last_known_good' &&
    data?.current === false &&
    Array.isArray(data?.incidents) &&
    Number.isSafeInteger(data.age_seconds) &&
    data.age_seconds >= 0 &&
    data.age_seconds <= SNAPSHOT_MAX_AGE_SECONDS &&
    typeof data.verified_at === 'string' &&
    Number.isFinite(Date.parse(data.verified_at)) &&
    data.total_events === data.incidents.length
}
