"use client";

import { useState, type FormEvent } from "react";
import { apiRequest } from "../../lib/api";
import { useT } from "../../lib/i18n";
import { useResource } from "../../lib/useResource";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import {
  Badge,
  Card,
  ErrorState,
  Loading,
  MascotTip,
} from "../../components/ui";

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
  const t = useT();
  const [channel, setChannel] = useState<Channel | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const { data: status, error: loadError, loading, refresh } = useResource(
    () => apiRequest<Status>("/api/v1/verification/status"),
    [],
  );

  async function run(action: () => Promise<void>, success: string) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await action();
      if (success) setMessage(success);
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : t("verification.failed"),
      );
    } finally {
      setBusy(false);
    }
  }

  async function sendEmail() {
    await run(async () => {
      await apiRequest("/api/v1/verification/email/send", { method: "POST" });
      setChannel("EMAIL");
    }, t("verification.sent"));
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
    }, t("verification.sent"));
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
      refresh();
    }, t("verification.confirmed"));
  }

  return (
    <main className="shell">
      <WorkspaceNav />
      <div className="check">
        <p className="eyebrow">{t("nav.verification")}</p>
        <h1>{t("verification.title")}</h1>
        <p className="lede">{t("verification.lede")}</p>

        {loading && <Loading label={t("common.loading")} />}
        {loadError !== null && (
          <ErrorState
            error={loadError}
            onRetry={refresh}
            title={t("verification.loadFailed")}
          />
        )}

        {error && (
          <p role="alert" className="notice notice-error">
            {error}
          </p>
        )}
        {message && (
          <p role="status" className="notice notice-ok">
            {message}
          </p>
        )}

        {status && !channel && (
          <>
            <Card className="section">
              <div className="row-between">
                <h2>{t("verification.emailLabel")}</h2>
                <Badge tone={status.email_verified ? "ok" : "warn"}>
                  {status.email_verified
                    ? t("verification.verified")
                    : t("verification.notVerified")}
                </Badge>
              </div>
              <p className="muted">{status.email}</p>
              {status.email_verified ? (
                <p className="notice notice-ok">
                  {status.email_verified_at
                    ? t("verification.verifiedOn", {
                        date: new Date(status.email_verified_at).toLocaleString(),
                      })
                    : t("verification.alreadyVerified")}
                </p>
              ) : (
                <button
                  className="primary"
                  type="button"
                  onClick={sendEmail}
                  disabled={busy}
                >
                  {busy ? t("verification.sending") : t("verification.sendEmail")}
                </button>
              )}
            </Card>

            <Card className="section">
              <div className="row-between">
                <h2>{t("verification.phoneLabel")}</h2>
                {status.phone && (
                  <Badge tone={status.phone_verified ? "ok" : "warn"}>
                    {status.phone_verified
                      ? t("verification.verified")
                      : t("verification.notVerified")}
                  </Badge>
                )}
              </div>
              <p className="muted">
                {status.phone ?? t("verification.noPhone")}
                {status.phone_verified && status.phone_verified_at
                  ? ` · ${t("verification.verifiedOn", {
                      date: new Date(status.phone_verified_at).toLocaleString(),
                    })}`
                  : ""}
              </p>
              <form onSubmit={sendPhone}>
                <div className="field">
                  <label htmlFor="phone">{t("verification.phoneLabel")}</label>
                  <input
                    id="phone"
                    name="phone"
                    type="tel"
                    autoComplete="tel"
                    placeholder={t("verification.phonePlaceholder")}
                    defaultValue={status.phone ?? ""}
                    required
                  />
                  <p className="field-hint">{t("verification.phoneHelp")}</p>
                </div>
                <button className="secondary" type="submit" disabled={busy}>
                  {busy
                    ? t("verification.sending")
                    : status.phone
                      ? t("verification.changeNumber")
                      : t("verification.sendPhone")}
                </button>
              </form>
              {status.phone && (
                <p className="muted">{t("verification.phoneChangeNote")}</p>
              )}
            </Card>
          </>
        )}

        {channel && (
          <Card tone="blush" className="section">
            <h2>{t("verification.codeTitle")}</h2>
            <p className="muted">{t("verification.codeHelp")}</p>
            <form onSubmit={confirm}>
              <div className="field">
                <label htmlFor="code">{t("verification.codeLabel")}</label>
                <input
                  id="code"
                  name="code"
                  autoComplete="one-time-code"
                  inputMode="numeric"
                  maxLength={16}
                  required
                />
              </div>
              <button className="primary" type="submit" disabled={busy}>
                {busy
                  ? t("verification.confirming")
                  : t("verification.confirmButton")}
              </button>
              <button
                className="secondary"
                type="button"
                onClick={() => setChannel(null)}
                disabled={busy}
              >
                {t("common.cancel")}
              </button>
            </form>
          </Card>
        )}

        <div className="section">
          <MascotTip>{t("verification.deliveryNote")}</MascotTip>
        </div>
      </div>
    </main>
  );
}
