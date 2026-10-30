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

export async function api(path, options) {
  let response;
  try {
    response = await fetch(path, options);
  } catch (networkError) {
    throw new ApiError(
      `Cannot reach the backend (${networkError.message}). Is it running on port 8000?`,
      null,
      false,
    );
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
    throw new ApiError(
      `The backend did not answer (${response.status} ${response.statusText} from the web server). ` +
        'Start it with: python -m uvicorn backend.main:app --port 8000',
      response.status,
      false,
    );
  }
  if (!isJson) {
    throw new ApiError(`Expected JSON from ${path} but received ${response.headers.get('content-type')}`, response.status, false);
  }
  return JSON.parse(text);
}

// Timestamps arrive as ISO strings with no zone. They are shown exactly as the camera recorded them.
export function showTimestamp(iso) {
  return iso.replace('T', ' ');
}
