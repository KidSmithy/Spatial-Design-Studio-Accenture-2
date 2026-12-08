// Every backend call goes through api(). A failure throws an ApiError carrying the backend's own
// message, so the UI can show it. Nothing here substitutes data for a failed request.

export class ApiError extends Error {
  constructor(message, status, backendResponded) {
    super(message);
    this.name = 'ApiError';
    this.status = status; // HTTP status, or null if no response arrived
    this.backendResponded = backendResponded; // true if the FastAPI backend itself answered
  }
}

const configuredBackendUrl = (import.meta.env.VITE_BACKEND_URL || '').replace(/\/+$/, '');
const isLocalBackend =
  !configuredBackendUrl ||
  /^https?:\/\/(localhost|127\.0\.0\.1)(:\d+)?(\/|$)/i.test(configuredBackendUrl);

export function resolveBackendUrl(path) {
  if (!path || typeof path !== 'string') return path;
  if (/^(https?:|data:|blob:)/i.test(path)) return path;
  if (configuredBackendUrl && path.startsWith('/')) {
    return `${configuredBackendUrl}${path}`;
  }
  return path;
}

function rewriteMediaUrls(value) {
  if (!configuredBackendUrl || value == null) return value;
  if (typeof value === 'string') {
    return value.startsWith('/media/') ? `${configuredBackendUrl}${value}` : value;
  }
  if (Array.isArray(value)) {
    return value.map(rewriteMediaUrls);
  }
  if (typeof value === 'object') {
    const out = {};
    for (const [k, v] of Object.entries(value)) {
      out[k] = rewriteMediaUrls(v);
    }
    return out;
  }
  return value;
}

function isOffline() {
  return typeof navigator !== 'undefined' && navigator.onLine === false;
}

export async function api(path, options) {
  let response;
  try {
    response = await fetch(resolveBackendUrl(path), options);
  } catch (networkError) {
    const message = isOffline()
      ? 'No internet connection. Check your Wi-Fi or network connection and try again.'
      : isLocalBackend
        ? `Cannot reach the local backend (${networkError.message}). Start it with: python -m uvicorn backend.main:app --port 8000`
        : `Cannot reach the backend server (${networkError.message}). Check your internet connection and try again.`;
    throw new ApiError(message, null, false);
  }

  const text = await response.text();
  const isJson = (response.headers.get('content-type') || '').includes('application/json');

  if (!response.ok) {
    if (isJson) {
      const body = JSON.parse(text);
      const detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body);
      throw new ApiError(detail, response.status, true);
    }
    // A non-JSON error did not come from the backend (for example the dev proxy failing to connect)
    const message = isOffline()
      ? 'No internet connection. Check your Wi-Fi or network connection and try again.'
      : isLocalBackend
        ? `The local backend did not answer (${response.status} ${response.statusText}). ` +
          'Start it with: python -m uvicorn backend.main:app --port 8000'
        : `Unable to reach the backend server (${response.status} ${response.statusText}). ` +
          'Check your internet connection or try again shortly.';
    throw new ApiError(message, response.status, false);
  }
  if (!isJson) {
    throw new ApiError(`Expected JSON from ${path} but received ${response.headers.get('content-type')}`, response.status, false);
  }
  return rewriteMediaUrls(JSON.parse(text));
}

// Timestamps arrive as ISO strings with no zone. They are shown exactly as the camera recorded them.
export function showTimestamp(iso) {
  return iso.replace('T', ' ');
}
