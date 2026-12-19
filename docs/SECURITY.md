# Security Policy

> **Public-safe policy only.** This file states what the system does and what is
> planned. It contains no vulnerability details, no exploit detail and no audit
> findings — those live in `.claude-context/`, which is never committed.
> Status vocabulary: **Done** (verified), **Partial**, **Mock-only**, **Planned**.

## Reporting a vulnerability

Report privately to the repository owner. Do not open a public issue for a
security problem, and do not include real user data in a report.

## What the system does today

**Authentication and sessions**
- Passwords are hashed with Argon2. Plaintext passwords are never stored or logged.
- Access tokens are short-lived JWTs. Refresh tokens are stored **only as SHA-256 hashes** in `user_sessions`, with rotation and revocation.
- The web frontend authenticates with **httpOnly cookies**, so no script running on the page can read the access or refresh token. A `Bearer` header is still accepted for non-browser clients and takes precedence over the cookie.
- The refresh cookie is path-scoped to `/api/v1/auth`, so the long-lived token is not attached to every API call.
- Cookie-authenticated state-changing requests (`POST`/`PUT`/`PATCH`/`DELETE`) must carry an `X-CSRF-Token` header matching a readable CSRF cookie. The header is compared in constant time. Header-authenticated requests are exempt, because a cross-origin page cannot set an `Authorization` header without a preflight the server controls.
- Every access token carries the session it belongs to, and a request is refused when that session is revoked **or expired**. Revoking a session therefore takes effect on the next request rather than when the token happens to expire.
- Users can list their signed-in devices and revoke one, all others, or every session. Revoking someone else's session id returns 404, so the endpoint cannot confirm that another user's session exists.
- Role checks are enforced **server-side** on every protected route. The frontend only hides UI; it is never the authority.
- Login is timing-equalized: an unknown email is verified against a dummy hash so response time does not reveal whether an account exists.
- **Optional TOTP two-factor authentication** is available to seller, admin and owner accounts. When an account has a *confirmed* factor, a correct password returns a short-lived challenge instead of tokens — no session is created and no cookie is set until the second factor is presented. The challenge token carries its own `type`, so it can never be mistaken for an access or refresh token.
  - The shared secret is **encrypted at rest** (Fernet, AES-128-CBC + HMAC). A database leak is therefore not a 2FA bypass.
  - The factor stays disabled until the user proves they registered the secret, so a half-finished setup cannot lock anybody out of their own account.
  - A used code cannot be replayed inside its 30-second step.
  - Ten single-use recovery codes are issued at confirmation and stored only as SHA-256 hashes. Regenerating them invalidates the previous set immediately.
  - Turning the factor off, or regenerating recovery codes, requires the current password. A lost device is recovered through an admin reset, which revokes every session of the target account and writes an audit row.
  - An unreadable stored secret **fails closed**: the login is refused rather than silently downgraded to password-only.

**Contact verification (Mock-only)**
- An account can prove control of its email address and of one Bangladeshi phone number. **Delivery is mock-only**: codes go through the messaging adapter, whose default senders print to the console in development and refuse to emit in any other environment. No network call is made by anything shipped today.
- Only the **SHA-256 hash** of a code is stored, so a leaked table of codes is not directly usable.
- A code is **single use**, lasts 15 minutes, and a new code for the same channel replaces the old one — "resend" cannot leave a guessable code alive.
- Wrong guesses are counted **per code** and the code is burned at 5. Six digits is a million possibilities; the rate limiter alone would still permit a few hundred tries per window.
- Wrong, expired and burned codes all return **one** message, so a response cannot confirm that a destination is registered or that a code was issued.
- A caller can only verify the address **already on the account**. The email send endpoint takes no address from the request body, so it cannot be used to prove control of somebody else's address.
- A phone number belongs to **at most one account**, enforced by a unique index. Changing a number clears the verification on the old one, because the new number has not been proven.
- Verification is **recorded as a fact, not enforced as a wall**. An unverified account signs in exactly as before, so turning the feature on cannot lock out existing accounts.
- A verification never appears in a response body, a status payload or an audit row.

**Authorization and ownership**
- Ownership is checked on profiles, scans, owned products, carts and orders, so one user cannot read or delete another user's records.
- Admin, research, seller and moderation routes require their roles on the server.

**Uploads and storage**
- Uploaded images are content-type checked, size limited, decoded by Pillow, and stored under randomized private keys only when retention is enabled.
- `storage/private` must **never** be exposed as static web content. Images are never served from a public URL.
- Retention is off by default (`STORE_SCAN_IMAGES=false`).

**Secrets**
- Secrets are read from environment variables only. `.env` is never committed; `.env.example` documents variable **names** and safe placeholder values.
- No secret value is written to logs, docs or test fixtures.

**Payments**
- Card data is never stored. Payment providers sit behind an adapter; the default is a mock provider.

## Privacy commitments

- Face and skin photos are sensitive data. Consent is explicit and per purpose: `SCAN_PROCESSING`, `IMAGE_HISTORY_STORAGE`, `RESEARCH_TRAINING`. Research consent defaults to false and never follows automatically from using the app.
- **No face recognition, no identity matching, no face-embedding storage.** The product performs skin analysis only.
- Retention is minimal; deletion on request is a commitment, and account deletion plus data export are tracked in M1.

## Implemented hardening (verified by tests)

- Refuses to start outside development when the JWT signing secret is left at its default or is under 32 characters.
- Password-reset tokens are never returned in an API response.
- Rate limiting on login, register, password reset, refresh, scan, account export, account deletion, every two-factor step and both verification steps (sends and guesses). The limiter is **in-process and per-IP**; a Redis-backed per-account limiter is required before multi-worker deployment.
- httpOnly cookie auth with double-submit CSRF protection.
- Optional TOTP two-factor authentication for seller and admin accounts, with an encrypted secret, a replay guard, hashed single-use recovery codes and a fail-closed decryption path.
- Email and phone verification with hashed single-use codes, a per-code attempt counter and one indistinguishable failure message. Delivery is mock-only.
- Audit logging for sensitive actions, with credential-shaped keys redacted before the row is written.
- SQLite foreign-key enforcement is switched on per connection, so `ON DELETE CASCADE`/`SET NULL` actually run.

## Planned hardening (not yet implemented)

- Security headers (CSP, HSTS, frame options).
- `__Host-` cookie prefixes once the deployment is HTTPS-only.
- A dedicated encryption key for two-factor secrets, so `SECRET_KEY` can rotate without making every stored factor unreadable. Today the key is derived from `SECRET_KEY`, which means **rotating `SECRET_KEY` requires disabling 2FA first**.
- Real email and SMS providers behind the messaging adapter. Until one is wired, verification codes are printed to the console in development and are not delivered anywhere else.
- Phone verification for countries other than Bangladesh, which needs a country selector rather than a guess.
- A "new device signed in" notification (needs the M8 messaging adapters).
- A formal threat-model review and an independent penetration test before launch.

Until these are implemented, **do not deploy this system to production or expose
it to the public internet.**

## Legal text

Terms, Privacy, Returns, Seller Agreement and consent texts in this repository are
**placeholders marked "NEEDS LAWYER REVIEW"** and are not legal advice.

---

## Previous version of this document (preserved verbatim, 2026-12-19)

```text
# Security Notes

The backend enforces ownership checks for profiles, scans, owned products, carts, and orders. Admin, research, seller, and moderation routes check roles server-side. Passwords use Argon2 and refresh tokens are stored hashed with rotation/revocation.

Uploaded images are type-checked, size-limited, decoded by Pillow, and stored under randomized private keys only when retention is enabled. Do not expose `storage/private` as static web content. Development reset tokens are returned only by the local reset endpoint; production should replace this with an email adapter.

Remaining hardening includes production secret management, rate limiting, security headers, and a formal threat-model review.
```
