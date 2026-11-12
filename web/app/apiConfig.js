// Backend location. On Vercel set NEXT_PUBLIC_API_BASE_URL per environment
// (e.g. https://api.example.com); NEXT_PUBLIC_* vars are inlined at build
// time, so changing it requires a redeploy. Falls back to the local API.
export const API_BASE_URL = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");

// Same host as the API, ws:// or wss:// to match http:// or https://.
export const WS_BASE_URL = API_BASE_URL.replace(/^http/, "ws");

// Resolves an API path like "/api/assets" against API_BASE_URL; absolute
// URLs pass through unchanged.
export const apiUrl = (path) => (/^https?:\/\//.test(path) ? path : `${API_BASE_URL}${path}`);
