# Security Notes

The backend enforces ownership checks for profiles, scans, owned products, carts, and orders. Admin, research, seller, and moderation routes check roles server-side. Passwords use Argon2 and refresh tokens are stored hashed with rotation/revocation.

Uploaded images are type-checked, size-limited, decoded by Pillow, and stored under randomized private keys only when retention is enabled. Do not expose `storage/private` as static web content. Development reset tokens are returned only by the local reset endpoint; production should replace this with an email adapter.

Remaining hardening includes production secret management, rate limiting, security headers, and a formal threat-model review.
