const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Tokens = { access_token: string; refresh_token: string };

const CSRF_COOKIE = "skinsense_csrf";
const CSRF_HEADER = "X-CSRF-Token";
const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

const REFRESH_PATH = "/api/v1/auth/refresh";
const LOGIN_PATH = "/login";

/**
 * Paths where a 401 must **not** be read as "the session expired".
 *
 * The server uses 401 for two unrelated things: `CurrentUser` failing, and a
 * handler rejecting a **credential the caller supplied in the body**. Retrying the
 * second kind is not merely useless, it is harmful, because refresh rotates — it
 * revokes the session and mints a new one.
 *
 * - `POST /api/v1/account` and the two-factor routes answer 401 for an incorrect
 *   password, so a retry would revoke the caller's own session every time somebody
 *   mistyped it.
 * - `POST /api/v1/verification/confirm` answers 401 for a wrong code and
 *   **increments the attempt counter before raising**. `MAX_ATTEMPTS` is 5, so a
 *   retry would spend two of a caller's five guesses on one typo, and a user who
 *   mistyped twice would burn a code they had never entered correctly.
 * - `POST /api/v1/two-factor/confirm` and `.../disable` answer 401 from
 *   `verify_second_factor` for a wrong or replayed TOTP code.
 * - `/auth/login` and `/auth/login/2fa` answer 401 for bad credentials, and there
 *   is no session to renew.
 * - `/auth/refresh` is here because retrying it would recurse: a dead refresh token
 *   cannot be renewed by the thing that renews it.
 *
 * The proper fix is for the server to stop overloading 401 — RFC 9110 says 401
 * means the request lacks valid authentication credentials for the target resource,
 * which a wrong body password is not, and 403 fits that case better. That is a
 * backend change with ~70 assertions across six test files attached to it, so it is
 * recorded as a TODO rather than smuggled into this one.
 */
const NO_REFRESH_PATHS = new Set([
  "/api/v1/auth/login",
  "/api/v1/auth/login/2fa",
  "/api/v1/auth/refresh",
  "/api/v1/auth/logout",
  "/api/v1/auth/register",
  "/api/v1/auth/forgot-password",
  "/api/v1/auth/reset-password",
  "/api/v1/account",
  "/api/v1/two-factor/setup",
  "/api/v1/two-factor/confirm",
  "/api/v1/two-factor/disable",
  "/api/v1/two-factor/recovery-codes",
  "/api/v1/verification/confirm",
]);

/** Error carrying the HTTP status, so callers can tell 401 from 403 from 500. */
export class ApiError extends Error {
  readonly status: number;
  /**
   * The server's `error.details` object, when it sent one.
   *
   * Some refusals are only actionable if the caller can act on the specifics —
   * checkout's 409 names the cart items whose product is gone. Keeping the
   * details here means a page does not have to re-parse the response body.
   */
  readonly details: Record<string, unknown>;
  constructor(
    message: string,
    status: number,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.details = details;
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

function hasHeader(headers: HeadersInit | undefined, name: string): boolean {
  if (!headers) return false;
  const wanted = name.toLowerCase();
  if (headers instanceof Headers) return headers.has(name);
  if (Array.isArray(headers)) {
    return headers.some(([key]) => key.toLowerCase() === wanted);
  }
  return Object.keys(headers).some((key) => key.toLowerCase() === wanted);
}

async function readError(response: Response): Promise<ApiError> {
  const body = await response.json().catch(() => ({}));
  const message =
    body?.error?.message ?? body?.detail ?? `Request failed (${response.status})`;
  const details =
    body?.error?.details && typeof body.error.details === "object"
      ? (body.error.details as Record<string, unknown>)
      : {};
  return new ApiError(message, response.status, details);
}

/**
 * Whether a 401 on this request is worth a refresh attempt.
 *
 * A bearer caller is excluded on purpose. The refresh endpoint reads the refresh
 * **cookie**, which may belong to a different identity than the header the caller
 * supplied — retrying would send the request under the wrong session rather than
 * the one that was refused.
 */
function canRefresh(path: string, options: RequestInit): boolean {
  const withoutQuery = path.split("?")[0];
  if (NO_REFRESH_PATHS.has(withoutQuery)) return false;
  return !hasHeader(options.headers, "Authorization");
}

/**
 * The one refresh in flight, shared by every caller that needs one.
 *
 * This is a correctness requirement, not an optimisation. Refresh **rotates**: it
 * revokes the session the presented token belongs to and mints a new one. Two
 * concurrent refreshes carrying the same cookie would both find the same live
 * session, both revoke it, and both mint a replacement — leaving the browser
 * holding whichever cookie landed last while the other session was already
 * revoked.
 *
 * A page that fires several requests at once (`Promise.all` in `useResource`) is
 * the normal way to reach this, because an expired access cookie fails all of
 * them at the same moment.
 */
let inFlightRefresh: Promise<boolean> | null = null;

function refreshSession(): Promise<boolean> {
  if (inFlightRefresh === null) {
    inFlightRefresh = fetch(`${API_URL}${REFRESH_PATH}`, {
      method: "POST",
      credentials: "include",
      headers: authHeaders({ method: "POST" }),
    })
      .then((response) => response.ok)
      // A network failure is not a reason to throw here: the caller is about to
      // receive the original 401, which is the more useful answer.
      .catch(() => false)
      .finally(() => {
        // Cleared before the awaiting callers resume, so a request that arrives
        // afterwards starts a fresh attempt rather than joining a finished one.
        inFlightRefresh = null;
      });
  }
  return inFlightRefresh;
}

async function send<T>(
  path: string,
  options: RequestInit,
  retried: boolean,
): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    ...options,
    credentials: "include",
    headers: mergeHeaders(authHeaders(options), options.headers),
  });
  if (!response.ok) {
    const error = await readError(response);
    if (error.status === 401 && !retried && canRefresh(path, options)) {
      const refreshed = await refreshSession();
      if (refreshed) {
        // The CSRF token rotates on refresh, and `authHeaders` reads the cookie
        // again on the retry, so the retried request carries the new one. Bodies
        // here are strings or FormData, both of which survive being sent twice.
        return send<T>(path, options, true);
      }
    }
    throw error;
  }
  return (await response.json().catch(() => ({}))) as T;
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  return send<T>(path, options, false);
}

/** Multipart upload with the same cookie, CSRF and refresh handling as `apiRequest`. */
export async function apiUpload<T>(path: string, form: FormData): Promise<T> {
  return send<T>(path, { method: "POST", body: form }, false);
}

/**
 * Send the user to sign in. Used when the access cookie is absent or expired.
 *
 * A no-op when they are already on `/login`: reloading that page would clear the
 * form they are filling in, and if anything on it ever answered 401 the redirect
 * would loop.
 */
export function redirectToLogin(): void {
  if (typeof window === "undefined") return;
  if (window.location.pathname === LOGIN_PATH) return;
  window.location.href = LOGIN_PATH;
}

export { API_URL };
