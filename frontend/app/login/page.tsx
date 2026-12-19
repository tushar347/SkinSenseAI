"use client";

import { FormEvent, useState } from "react";
import { apiRequest, Tokens } from "../../lib/api";

type LoginResult = Partial<Tokens> & {
  two_factor_required: boolean;
  challenge_token: string | null;
};

export default function LoginPage() {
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
      window.location.href = "/dashboard";
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to sign in");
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
      window.location.href = "/dashboard";
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "That code was not accepted",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="check shell">
      <a href="/">Back to SkinSense</a>
      {!challenge ? (
        <>
          <h1>Welcome back</h1>
          <p>Sign in to view your private profile, scans, and routine.</p>
          <form onSubmit={submit}>
            <label htmlFor="email">Email</label>
            <input id="email" name="email" type="email" autoComplete="email" required />
            <label htmlFor="password">Password</label>
            <input
              id="password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
            />
            <button className="primary" type="submit" disabled={busy}>
              {busy ? "Signing in..." : "Sign in"}
            </button>
          </form>
          <p>
            <a href="/register">Create an account</a>
          </p>
        </>
      ) : (
        <>
          <h1>One more step</h1>
          <p>
            Enter the 6-digit code from your authenticator app. If you lost it,
            one of your recovery codes works here instead.
          </p>
          <form onSubmit={submitCode}>
            <label htmlFor="code">Authentication code</label>
            <input
              id="code"
              name="code"
              inputMode="text"
              autoComplete="one-time-code"
              autoFocus
              required
            />
            <button className="primary" type="submit" disabled={busy}>
              {busy ? "Checking..." : "Verify"}
            </button>
            <button
              className="secondary"
              type="button"
              onClick={() => setChallenge(null)}
              disabled={busy}
            >
              Use a different account
            </button>
          </form>
        </>
      )}
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
    </main>
  );
}
