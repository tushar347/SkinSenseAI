const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Tokens = { access_token: string; refresh_token: string };

const CSRF_COOKIE = "skinsense_csrf";
const CSRF_HEADER = "X-CSRF-Token";
const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

/** Error carrying the HTTP status, so callers can tell 401 from 403 from 500. */
export class ApiError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** Read the CSRF cookie the server set. It is deliberately not httpOnly. */
function csrfToken(): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie
    .split("; ")
    .find((entry) => entry.startsWith(`${CSRF_COOKIE}=`));
  return match ? decodeURIComponent(match.slice(CSRF_COOKIE.length + 1)) : null;
}

/**
 * The credentials now live in httpOnly cookies, which the browser attaches on its
 * own and JavaScript cannot read. `credentials: "include"` is what makes that
 * work cross-origin; the CSRF header is the half of the double-submit check that
 * a cross-origin page cannot forge.
 */
function authHeaders(options: RequestInit): Record<string, string> {
  const headers: Record<string, string> = {};
  // FormData must set its own multipart boundary, so Content-Type is left off.
  if (!(options.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }
  const method = (options.method ?? "GET").toUpperCase();
  if (UNSAFE_METHODS.has(method)) {
    const token = csrfToken();
    if (token) headers[CSRF_HEADER] = token;
  }
  return headers;
}

function mergeHeaders(
  base: Record<string, string>,
  extra: HeadersInit | undefined,
): Record<string, string> {
  if (!extra) return base;
  if (extra instanceof Headers) {
    return { ...base, ...Object.fromEntries(extra.entries()) };
  }
  if (Array.isArray(extra)) {
    return { ...base, ...Object.fromEntries(extra) };
  }
  return { ...base, ...(extra as Record<string, string>) };
}

async function readError(response: Response): Promise<ApiError> {
  const body = await response.json().catch(() => ({}));
  const message =
    body?.error?.message ?? body?.detail ?? `Request failed (${response.status})`;
  return new ApiError(message, response.status);
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    ...options,
    credentials: "include",
    headers: mergeHeaders(authHeaders(options), options.headers),
  });
  if (!response.ok) throw await readError(response);
  return (await response.json().catch(() => ({}))) as T;
}

/** Multipart upload with the same cookie and CSRF handling as `apiRequest`. */
export async function apiUpload<T>(path: string, form: FormData): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    method: "POST",
    body: form,
    credentials: "include",
    headers: authHeaders({ method: "POST", body: form }),
  });
  if (!response.ok) throw await readError(response);
  return (await response.json().catch(() => ({}))) as T;
}

/** Send the user to sign in. Used when the access cookie is absent or expired. */
export function redirectToLogin(): void {
  if (typeof window !== "undefined") window.location.href = "/login";
}

export { API_URL };
