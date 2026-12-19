"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { ApiError, apiRequest, redirectToLogin } from "../../lib/api";

type Status = {
  available: boolean;
  enabled: boolean;
  confirmed_at: string | null;
  recovery_codes_remaining: number;
};

type Setup = { secret: string; provisioning_uri: string; note: string };
type Confirm = { recovery_codes: string[]; note: string };

/**
 * Group the secret into fours. Authenticator apps display it that way, and a
 * 32-character unbroken block is where transcription errors happen.
 */
function chunk(value: string): string {
  return value.replace(/(.{4})/g, "$1 ").trim();
}

export default function TwoFactorPage() {
  const [status, setStatus] = useState<Status | null>(null);
  const [setup, setSetup] = useState<Setup | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    apiRequest<Status>("/api/v1/two-factor/status")
      .then(setStatus)
      .catch((reason) => {
        if (reason instanceof ApiError && reason.status === 401) {
          redirectToLogin();
          return;
        }
        setError(
          reason instanceof Error
            ? reason.message
            : "Unable to load security settings",
        );
      })
      .finally(() => setLoading(false));
  }, []);

  useEffect(load, [load]);

  async function run(action: () => Promise<void>, success: string) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await action();
      setMessage(success);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }

  async function beginSetup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const password = String(data.get("password") ?? "");
    await run(async () => {
      setSetup(await apiRequest<Setup>("/api/v1/two-factor/setup", {
        method: "POST",
        body: JSON.stringify({ password }),
      }));
    }, "");
  }

  async function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const code = String(data.get("code") ?? "");
    await run(async () => {
      const result = await apiRequest<Confirm>("/api/v1/two-factor/confirm", {
        method: "POST",
        body: JSON.stringify({ code }),
      });
      setCodes(result.recovery_codes);
      setSetup(null);
      load();
    }, "Two-factor authentication is on.");
  }

  async function disable(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    await run(async () => {
      await apiRequest("/api/v1/two-factor/disable", {
        method: "POST",
        body: JSON.stringify({
          password: String(data.get("password") ?? ""),
          code: String(data.get("code") ?? ""),
        }),
      });
      setCodes(null);
      load();
    }, "Two-factor authentication is off.");
  }

  async function regenerate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    await run(async () => {
      const result = await apiRequest<Confirm>(
        "/api/v1/two-factor/recovery-codes",
        {
          method: "POST",
          body: JSON.stringify({ password: String(data.get("password") ?? "") }),
        },
      );
      setCodes(result.recovery_codes);
      load();
    }, "New recovery codes issued. The old ones no longer work.");
  }

  return (
    <main className="check shell">
      <a href="/dashboard">Back to dashboard</a>
      <h1>Two-factor authentication</h1>
      <p>
        A password can be stolen. A second factor means a stolen password is not
        enough to open your account.
      </p>

      {loading && <p>Loading...</p>}
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}

      {status && !status.available && !status.enabled && (
        <p className="notice">
          Two-factor is available to seller and admin accounts. If your account
          holds one of those roles and you still see this, sign out and in again.
        </p>
      )}

      {codes && (
        <section>
          <h2>Save your recovery codes</h2>
          <p>
            Each code works once. They are the only way in if you lose your
            authenticator, and they are shown now for the last time.
          </p>
          <ul className="recovery-codes">
            {codes.map((code) => (
              <li key={code}>{code}</li>
            ))}
          </ul>
        </section>
      )}

      {setup && (
        <section>
          <h2>Add it to your authenticator</h2>
          <p>{setup.note}</p>
          <p>
            In your authenticator app choose &ldquo;enter a setup key&rdquo; and
            type this in. Most apps also accept a QR code; generating one needs a
            library this project does not install, so the key is shown instead.
          </p>
          <p className="secret">
            <code>{chunk(setup.secret)}</code>
          </p>
          <form onSubmit={confirm}>
            <label htmlFor="code">Code from the app</label>
            <input
              id="code"
              name="code"
              autoComplete="one-time-code"
              inputMode="numeric"
              required
            />
            <button className="primary" type="submit" disabled={busy}>
              Turn on two-factor
            </button>
          </form>
        </section>
      )}

      {status?.enabled && !setup && (
        <>
          <p className="notice">
            On since {status.confirmed_at ?? "an earlier session"}.{" "}
            {status.recovery_codes_remaining} recovery code(s) left.
          </p>
          <section>
            <h2>Replace your recovery codes</h2>
            <p>The current ones stop working immediately.</p>
            <form onSubmit={regenerate}>
              <label htmlFor="regen-password">Current password</label>
              <input
                id="regen-password"
                name="password"
                type="password"
                autoComplete="current-password"
                required
              />
              <button className="secondary" type="submit" disabled={busy}>
                Issue new codes
              </button>
            </form>
          </section>
          <section>
            <h2>Turn it off</h2>
            <p>You need your password and a current code.</p>
            <form onSubmit={disable}>
              <label htmlFor="disable-password">Current password</label>
              <input
                id="disable-password"
                name="password"
                type="password"
                autoComplete="current-password"
                required
              />
              <label htmlFor="disable-code">Code or recovery code</label>
              <input id="disable-code" name="code" autoComplete="one-time-code" required />
              <button className="secondary" type="submit" disabled={busy}>
                Turn off two-factor
              </button>
            </form>
          </section>
        </>
      )}

      {status?.available && !status.enabled && !setup && (
        <section>
          <h2>Turn it on</h2>
          <form onSubmit={beginSetup}>
            <label htmlFor="setup-password">Current password</label>
            <input
              id="setup-password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
            />
            <button className="primary" type="submit" disabled={busy}>
              Set up two-factor
            </button>
          </form>
        </section>
      )}
    </main>
  );
}
