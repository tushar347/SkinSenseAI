"use client";

import { useState, type FormEvent } from "react";
import { apiRequest } from "../../lib/api";
import { useT, LanguageToggle } from "../../lib/i18n";
import { Mascot } from "../../components/ui";

export default function ResetPasswordPage() {
  const t = useT();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const result = await apiRequest<{ success: boolean }>(
        "/api/v1/auth/reset-password",
        {
          method: "POST",
          body: JSON.stringify({
            token: data.get("token"),
            password: data.get("password"),
          }),
        },
      );
      setMessage(result.success ? t("passwordReset.resetDone") : t("passwordReset.failed"));
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : t("passwordReset.failed"),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="check shell">
      <nav className="nav">
        <a className="brand" href="/">
          <Mascot small />
          <strong>{t("nav.brand")}</strong>
        </a>
        <span className="nav-links">
          <LanguageToggle />
        </span>
      </nav>

      <h1>{t("passwordReset.resetTitle")}</h1>

      <form onSubmit={submit}>
        <div className="field">
          <label htmlFor="token">{t("passwordReset.tokenLabel")}</label>
          <input id="token" name="token" required />
          <p className="field-hint">{t("passwordReset.tokenHelp")}</p>
        </div>
        <div className="field">
          <label htmlFor="password">{t("passwordReset.newPassword")}</label>
          <input
            id="password"
            name="password"
            type="password"
            autoComplete="new-password"
            minLength={8}
            required
          />
        </div>
        <button className="primary" type="submit" disabled={busy}>
          {busy ? t("passwordReset.resetting") : t("passwordReset.resetButton")}
        </button>
      </form>

      {message && (
        <p role="status" className="notice notice-ok">
          {message}
        </p>
      )}
      {error && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}

      <p>
        <a href="/login">{t("auth.backToSignIn")}</a>
      </p>
    </main>
  );
}
