"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { ApiError, apiRequest, redirectToLogin } from "../../lib/api";

type Status = {
  email: string;
  email_verified: boolean;
  email_verified_at: string | null;
  phone: string | null;
  phone_verified: boolean;
  phone_verified_at: string | null;
};

type Channel = "EMAIL" | "PHONE";

/**
 * Two facts about the backend shape the whole page.
 *
 * 1. A code is never in a response. It reaches the user only through the
 *    messaging adapter, so this page has nowhere to show a code and never tries.
 *    In development the adapter prints it to the server console; in any other
 *    environment it refuses to emit at all.
 * 2. Verification is a fact, not a gate. An unverified account signs in exactly
 *    as before, so this page never blocks anything and never says "you must".
 */
export default function VerificationPage() {
  const [status, setStatus] = useState<Status | null>(null);
  const [channel, setChannel] = useState<Channel | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    apiRequest<Status>("/api/v1/verification/status")
      .then(setStatus)
      .catch((reason) => {
        if (reason instanceof ApiError && reason.status === 401) {
          redirectToLogin();
          return;
        }
        setError(
          reason instanceof Error
            ? reason.message
            : "Unable to load verification settings",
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
      if (success) setMessage(success);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }

  async function sendEmail() {
    await run(async () => {
      await apiRequest("/api/v1/verification/email/send", { method: "POST" });
      setChannel("EMAIL");
    }, "Code sent. In development it is printed to the server console.");
  }

  async function sendPhone(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    await run(async () => {
      await apiRequest("/api/v1/verification/phone/send", {
        method: "POST",
        body: JSON.stringify({ phone: String(data.get("phone") ?? "") }),
      });
      setChannel("PHONE");
    }, "Code sent. In development it is printed to the server console.");
  }

  async function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!channel) return;
    const data = new FormData(event.currentTarget);
    await run(async () => {
      await apiRequest("/api/v1/verification/confirm", {
        method: "POST",
        body: JSON.stringify({
          channel,
          code: String(data.get("code") ?? ""),
        }),
      });
      setChannel(null);
      load();
    }, "Verified.");
  }

  const codeForm = channel && (
    <section>
      <h2>Enter the code</h2>
      <p>
        It is six digits and lasts 15 minutes. Asking for another code makes the
        previous one stop working.
      </p>
      <form onSubmit={confirm}>
        <label htmlFor="code">Code</label>
        <input
          id="code"
          name="code"
          autoComplete="one-time-code"
          inputMode="numeric"
          maxLength={16}
          required
        />
        <button className="primary" type="submit" disabled={busy}>
          Confirm
        </button>
        <button
          className="secondary"
          type="button"
          onClick={() => setChannel(null)}
          disabled={busy}
        >
          Cancel
        </button>
      </form>
    </section>
  );

  return (
    <main className="check shell">
      <a href="/dashboard">Back to dashboard</a>
      <h1>Verify your contact details</h1>
      <p>
        A verified email or number is how we know a reset request really came
        from you. It is optional: your account keeps working either way.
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

      {status && !channel && (
        <>
          <section>
            <h2>Email</h2>
            <p>
              {status.email}
              {status.email_verified
                ? ` — verified on ${status.email_verified_at}`
                : " — not verified yet"}
            </p>
            {status.email_verified ? (
              <p className="notice">This address is already verified.</p>
            ) : (
              <button className="primary" type="button" onClick={sendEmail} disabled={busy}>
                Send a code to this address
              </button>
            )}
          </section>

          <section>
            <h2>Phone</h2>
            <p>
              {status.phone
                ? `${status.phone}${status.phone_verified ? ` — verified on ${status.phone_verified_at}` : " — not verified yet"}`
                : "No number on this account."}
            </p>
            <form onSubmit={sendPhone}>
              <label htmlFor="phone">Bangladeshi number</label>
              <input
                id="phone"
                name="phone"
                type="tel"
                autoComplete="tel"
                placeholder="01712345678"
                defaultValue={status.phone ?? ""}
                required
              />
              <button className="secondary" type="submit" disabled={busy}>
                {status.phone ? "Change number and send a code" : "Send a code"}
              </button>
            </form>
            {status.phone && (
              <p>
                Changing the number clears the verification on the old one, because
                the new number has not been proven yet.
              </p>
            )}
          </section>
        </>
      )}

      {codeForm}
    </main>
  );
}
