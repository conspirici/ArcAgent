/*
 * Turns whatever went wrong into a sentence a person can act on. Raw
 * exception text, HTTP internals, JSON parse errors and stack traces are
 * for developers (and the server logs); users get the fallback instead.
 *
 *   throw await apiError(res, "Couldn't save the contact.");
 *   catch (err) { showToast(friendlyError(err, "Couldn't save the contact."), 'error'); }
 */

const OFFLINE = "Can't reach the server. Check your connection and try again.";
const GENERIC = 'Something went wrong. Please try again.';

// Anything matching this reads as developer output, not a user message.
const TECHNICAL = new RegExp([
  'failed to fetch', 'networkerror', 'load failed', 'network request failed',
  'unexpected token', 'json', 'syntaxerror', 'typeerror', 'referenceerror',
  'traceback', 'exception', 'httperror', 'errno', 'econn', 'etimedout',
  'object object', 'internal server error', 'status code', 'undefined', 'null',
  'https?://', 'sqlalchemy', 'psycopg', '\\bat [\\w$.<>]+ \\(',
].join('|'), 'i');

const MAX_LENGTH = 220;

export function friendlyError(err, fallback = GENERIC) {
  if (err?.name === 'AbortError') return fallback;
  const message = typeof err === 'string' ? err : err?.message;
  if (err instanceof TypeError && /fetch|network|load failed/i.test(message || '')) return OFFLINE;
  if (!message || message.length > MAX_LENGTH || TECHNICAL.test(message)) return fallback;
  return message;
}

// FastAPI sends `detail` as a string, or as a list of validation errors
// ({ msg, loc }) for rejected input; pydantic prefixes messages with
// "Value error, ".
function detailText(detail) {
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => (typeof d === 'string' ? d : d?.msg))
      .filter(Boolean)
      .map((m) => m.replace(/^Value error,\s*/i, ''))
      .join('; ');
  }
  return '';
}

/** An Error carrying the server's explanation when it's fit to show. */
export async function apiError(res, fallback = GENERIC) {
  let detail = '';
  try {
    detail = detailText((await res.clone().json())?.detail);
  } catch {
    // Not JSON (e.g. a proxy error page).
  }
  if (!detail && (res.status === 401 || res.status === 403)) {
    detail = "You don't have access to this. Try signing out and back in.";
  }
  return new Error(friendlyError(detail, fallback));
}
