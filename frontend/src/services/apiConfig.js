/** Browser API routing policy for development and HTTPS production.
 * Production is intentionally same-origin: deploy the API behind an HTTPS
 * reverse proxy instead of relying on cross-site session cookies.
 */
export function resolveApiConfig({
  mode,
  origin,
  hostname,
  port,
  protocol,
  configuredUrl = ''
}) {
  if (!['development', 'production'].includes(mode)) {
    throw new Error('Unknown RESQNET frontend environment.')
  }

  // Inspect a real origin, not a user-supplied API path or relative URL.
  let parsed
  try {
    parsed = new URL(origin)
  } catch {
    throw new Error('Invalid frontend origin.')
  }

  if (
    parsed.origin !== origin ||
    parsed.hostname !== hostname ||
    parsed.port !== port ||
    parsed.protocol !== protocol ||
    parsed.username ||
    parsed.password ||
    parsed.pathname !== '/' ||
    parsed.search ||
    parsed.hash
  ) {
    throw new Error('Invalid frontend origin.')
  }

  const localDev =
    mode === 'development' &&
    hostname === 'localhost' &&
    protocol === 'http:' &&
    ['5173', '5174'].includes(port)

  if (localDev) {
    const baseUrl = configuredUrl || 'http://localhost:8000'

    if (!['http://localhost:8000', 'http://localhost:8001'].includes(baseUrl)) {
      throw new Error('Unsafe development API destination.')
    }

    return {
      baseUrl,
      authEnabled: true
    }
  }

  if (mode === 'development') {
    // Unrecognized dev origins never gain access to credentialed auth.
    if (configuredUrl) {
      throw new Error('Unsafe development API destination.')
    }
    return { baseUrl: '', authEnabled: false }
  }

  // Vite preview runs a production bundle on localhost without a real
  // production API. Do not silently send its requests to port 8000.
  if (['localhost', '127.0.0.1'].includes(hostname)) {
    if (configuredUrl) {
      throw new Error('Unsafe production preview API destination.')
    }
    return { baseUrl: '', authEnabled: false }
  }

  if (protocol !== 'https:') {
    throw new Error('Production frontend requires HTTPS.')
  }

  if (configuredUrl && configuredUrl !== origin) {
    throw new Error('Production API must use the same HTTPS origin.')
  }

  // Empty base URL resolves requests against the current HTTPS origin.
  return { baseUrl: '', authEnabled: true }
}

function browserApiConfig() {
  if (typeof window === 'undefined') {
    // Node's unit-test runtime has no browser origin; production browser
    // builds always use the strict origin checks below.
    return { baseUrl: 'http://localhost:8000', authEnabled: false }
  }

  const { origin, hostname, port, protocol } = window.location

  return resolveApiConfig({
    mode: import.meta.env?.DEV ? 'development' : 'production',
    origin,
    hostname,
    port,
    protocol,
    configuredUrl: import.meta.env?.VITE_API_URL || ''
  })
}

export const apiConfig = browserApiConfig()
