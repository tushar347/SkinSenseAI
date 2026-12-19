"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import { apiRequest, type Tokens } from "../lib/api";
import { useT } from "../lib/i18n";

type LoginResult = Partial<Tokens> & {
  two_factor_required: boolean;
  challenge_token: string | null;
};

type Me = { roles: string[] };

/** The accounts that may use the admin workspace. Mirrors `ADMIN_ROLES` server-side. */
const ADMIN_ROLES = new Set(["ADMIN", "OWNER"]);

/**
 * Where a signed-in account should land.
 *
 * The role is read **after** the password has already been accepted, so this
 * cannot be used to find out whether an account holds a role: a caller who
 * cannot sign in never reaches it. That is the whole reason the three portals do
 * not enforce anything server-side — a role is already discoverable by anybody
 * who can sign in, because `/api/v1/admin/summary` answers 403 for a customer
 * and 200 for an admin, so an extra check would buy no security and would let a
 * mis-clicked portal refuse a correct password.
 *
 * A failed lookup falls back to `/dashboard`, which every account can open, so
 * the worst case is one extra redirect rather than a dead end.
 */
async function destination(): Promise<string> {
  try {
    const me = await apiRequest<Me>("/api/v1/auth/me");
    if (me.roles.some((role) => ADMIN_ROLES.has(role))) return "/admin";
  } catch {
    // Fall through to the dashboard.
  }
  return "/dashboard";
}

type Props = {
  heading: string;
  lede: string;
  /** Rendered under the form — the footnote, which differs per portal. */
  children?: ReactNode;
};

/**
 * The one sign-in form behind `/login`, `/seller/login` and `/admin/login`.
 *
 * They are three doors onto the same auth backend, so the credential exchange
 * and the second-factor step live here once. Duplicating them per portal would
 * mean three places to fix the next time the flow changes, and the second-factor
 * step is exactly the kind of code that must not drift.
 *
 * `heading` and `lede` are passed in rather than looked up, because the three
 * portals differ only in those two strings and in the footnote; everything about
 * the flow itself is shared and is translated here.
 */
export function LoginForm({ heading, lede, children }: Props) {
  const t = useT();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // Set only when the server answers "a second factor is owed". The challenge
  // is a short-lived token, so it lives in component state and never in storage.
  const [challenge, setChallenge] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setBusy(true);
    const data = new FormData(event.currentTarget);
    try {
      // The server sets httpOnly cookies; nothing is stored in the page.
      const result = await apiRequest<LoginResult>("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({
          email: data.get("email"),
          password: data.get("password"),
        }),
      });
      if (result.two_factor_required && result.challenge_token) {
        setChallenge(result.challenge_token);
        return;
      }
      window.location.href = await destination();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("errors.generic"));
    } finally {
      setBusy(false);
    }
  }

  async function submitCode(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setBusy(true);
    const data = new FormData(event.currentTarget);
    try {
      await apiRequest<LoginResult>("/api/v1/auth/login/2fa", {
        method: "POST",
        body: JSON.stringify({
          challenge_token: challenge,
          code: data.get("code"),
        }),
      });
      window.location.href = await destination();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("errors.generic"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {!challenge ? (
        <>
          <h1>{heading}</h1>
          <p className="lede">{lede}</p>
          <form onSubmit={submit}>
            <div className="field">
              <label htmlFor="email">{t("auth.email")}</label>
              <input
                id="email"
                name="email"
                type="email"
                autoComplete="email"
                required
              />
            </div>
            <div className="field">
              <label htmlFor="password">{t("auth.password")}</label>
              <input
                id="password"
                name="password"
                type="password"
                autoComplete="current-password"
                required
              />
            </div>
            <button className="primary" type="submit" disabled={busy}>
              {busy ? t("auth.signingIn") : t("auth.signInButton")}
            </button>
          </form>
          {children}
        </>
      ) : (
        <>
          <h1>{t("auth.twoFactorTitle")}</h1>
          <p className="lede">{t("auth.twoFactorLede")}</p>
          <form onSubmit={submitCode}>
            <div className="field">
              <label htmlFor="code">{t("auth.code")}</label>
              <input
                id="code"
                name="code"
                inputMode="text"
                autoComplete="one-time-code"
                autoFocus
                required
              />
            </div>
            <button className="primary" type="submit" disabled={busy}>
              {busy ? t("auth.verifying") : t("auth.verifyButton")}
            </button>
            <button
              className="secondary"
              type="button"
              onClick={() => setChallenge(null)}
              disabled={busy}
            >
              {t("auth.backToSignIn")}
            </button>
          </form>
        </>
      )}
      {error && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
    </>
  );
}
