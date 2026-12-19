"use client";

import { useState, type FormEvent } from "react";
import { apiRequest } from "../../lib/api";
import { useT, LanguageToggle } from "../../lib/i18n";
import { Mascot } from "../../components/ui";

export default function ForgotPasswordPage() {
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
      // The response never carries a token, and it is identical for an address
      // that has an account and one that does not, so this page can show only
      // the generic confirmation. The old version printed
      // `result.reset_token` — a field the endpoint does not return, and which
      // would have been an account-enumeration and token-leak bug if it had.
      await apiRequest<{ success: boolean; message: string }>(
        "/api/v1/auth/forgot-password",
        { method: "POST", body: JSON.stringify({ email: data.get("email") }) },
      );
      setMessage(t("passwordReset.sent"));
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

      <h1>{t("passwordReset.forgotTitle")}</h1>
      <p className="lede">{t("passwordReset.forgotLede")}</p>

      <form onSubmit={submit}>
        <div className="field">
          <label htmlFor="email">{t("auth.email")}</label>
          <input id="email" name="email" type="email" autoComplete="email" required />
        </div>
        <button className="primary" type="submit" disabled={busy}>
          {busy ? t("passwordReset.sending") : t("passwordReset.sendButton")}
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
