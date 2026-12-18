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
- Role checks are enforced **server-side** on every protected route. The frontend only hides UI; it is never the authority.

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

## Planned hardening (not yet implemented)

- Refuse to start outside development when the JWT signing secret is left at its default.
- Stop returning password-reset tokens in API responses; replace with an email adapter.
- Rate limiting on login, register, password reset and scan endpoints.
- Security headers (CSP, HSTS, frame options), CSRF protection.
- Move web session tokens to httpOnly cookies.
- Audit logging for every sensitive action.
- Two-factor authentication for admin and seller accounts.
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
