"use client";

import { useState, type FormEvent } from "react";
import { apiRequest } from "../../lib/api";
import { useT } from "../../lib/i18n";
import { useResource } from "../../lib/useResource";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import { Badge, Card, ErrorState, Loading } from "../../components/ui";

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
  const t = useT();
  const [setup, setSetup] = useState<Setup | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const { data: status, error: loadError, loading, refresh } = useResource(
    () => apiRequest<Status>("/api/v1/two-factor/status"),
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
      setError(reason instanceof Error ? reason.message : t("security.failed"));
    } finally {
      setBusy(false);
    }
  }

  async function beginSetup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    await run(async () => {
      setSetup(
        await apiRequest<Setup>("/api/v1/two-factor/setup", {
          method: "POST",
          body: JSON.stringify({ password: String(data.get("password") ?? "") }),
        }),
      );
    }, "");
  }

  async function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    await run(async () => {
      const result = await apiRequest<Confirm>("/api/v1/two-factor/confirm", {
        method: "POST",
        body: JSON.stringify({ code: String(data.get("code") ?? "") }),
      });
      setCodes(result.recovery_codes);
      setSetup(null);
      refresh();
    }, t("security.enabled"));
  }

  async function disable(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!window.confirm(t("security.disableConfirm"))) return;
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
      refresh();
    }, t("security.disabled"));
  }

  async function regenerate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!window.confirm(t("security.regenerateConfirm"))) return;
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
      refresh();
    }, t("security.regenerated"));
  }

  return (
    <main className="shell">
      <WorkspaceNav />
      <div className="check">
        <p className="eyebrow">{t("nav.security")}</p>
        <h1>{t("security.title")}</h1>
        <p className="lede">{t("security.lede")}</p>

        {loading && <Loading label={t("common.loading")} />}
        {loadError !== null && (
          <ErrorState
            error={loadError}
            onRetry={refresh}
            title={t("security.loadFailed")}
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

        {status && !status.available && !status.enabled && (
          <p className="notice notice-warn section">
            {t("security.notAvailableForRole")}
          </p>
        )}

        {codes && (
          <Card tone="blush" className="section stack-tight">
            <h2>{t("security.recoveryTitle")}</h2>
            <p>{t("security.recoveryHelp")}</p>
            <ul className="recovery-codes">
              {codes.map((code) => (
                <li key={code}>{code}</li>
              ))}
            </ul>
          </Card>
        )}

        {setup && (
          <Card className="section">
            <h2>{t("security.setupTitle")}</h2>
            <p className="muted">{setup.note}</p>
            <p>{t("security.setupHelp")}</p>
            <p className="secret">
              <code>{chunk(setup.secret)}</code>
            </p>
            <form onSubmit={confirm}>
              <div className="field">
                <label htmlFor="code">{t("security.codeLabel")}</label>
                <input
                  id="code"
                  name="code"
                  autoComplete="one-time-code"
                  inputMode="numeric"
                  required
                />
              </div>
              <button className="primary" type="submit" disabled={busy}>
                {busy ? t("security.confirming") : t("security.confirmButton")}
              </button>
            </form>
          </Card>
        )}

        {status?.enabled && !setup && (
          <>
            <Card tone="lavender" className="section stack-tight">
              <div className="row-between">
                <span className="faint">{t("security.statusLabel")}</span>
                <Badge tone="ok">{t("security.statusEnabled")}</Badge>
              </div>
              <p className="muted">
                {t("security.statusSince", {
                  date: status.confirmed_at ?? t("common.unknown"),
                })}{" "}
                {t("security.codesLeft", {
                  count: status.recovery_codes_remaining,
                })}
              </p>
            </Card>

            <Card className="section">
              <h2>{t("security.regenerateTitle")}</h2>
              <p className="muted">{t("security.regenerateHelp")}</p>
              <form onSubmit={regenerate}>
                <div className="field">
                  <label htmlFor="regen-password">
                    {t("security.passwordLabel")}
                  </label>
                  <input
                    id="regen-password"
                    name="password"
                    type="password"
                    autoComplete="current-password"
                    required
                  />
                </div>
                <button className="secondary" type="submit" disabled={busy}>
                  {busy ? t("security.regenerating") : t("security.regenerate")}
                </button>
              </form>
            </Card>

            <Card className="section">
              <h2>{t("security.disableTitle")}</h2>
              <p className="muted">{t("security.disableHelp")}</p>
              <form onSubmit={disable}>
                <div className="field">
                  <label htmlFor="disable-password">
                    {t("security.passwordLabel")}
                  </label>
                  <input
                    id="disable-password"
                    name="password"
                    type="password"
                    autoComplete="current-password"
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="disable-code">
                    {t("security.disableCodeLabel")}
                  </label>
                  <input
                    id="disable-code"
                    name="code"
                    autoComplete="one-time-code"
                    required
                  />
                </div>
                <button className="danger" type="submit" disabled={busy}>
                  {busy ? t("security.disabling") : t("security.disableButton")}
                </button>
              </form>
            </Card>
          </>
        )}

        {status?.available && !status.enabled && !setup && (
          <Card className="section">
            <h2>{t("security.enableTitle")}</h2>
            <form onSubmit={beginSetup}>
              <div className="field">
                <label htmlFor="setup-password">
                  {t("security.passwordLabel")}
                </label>
                <input
                  id="setup-password"
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  required
                />
              </div>
              <button className="primary" type="submit" disabled={busy}>
                {busy ? t("security.settingUp") : t("security.setupButton")}
              </button>
            </form>
          </Card>
        )}
      </div>
    </main>
  );
}
