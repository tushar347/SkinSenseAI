"use client";

import { useState, type FormEvent } from "react";
import { apiRequest, type Tokens } from "../../lib/api";
import { useT, LanguageToggle } from "../../lib/i18n";
import { Mascot } from "../../components/ui";

export default function RegisterPage() {
  const t = useT();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setBusy(true);
    const data = new FormData(event.currentTarget);
    try {
      // The server sets httpOnly cookies; nothing is stored in the page.
      await apiRequest<Tokens>("/api/v1/auth/register", {
        method: "POST",
        body: JSON.stringify({
          email: data.get("email"),
          password: data.get("password"),
        }),
      });
      window.location.href = "/onboarding";
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : t("passwordReset.registerFailed"),
      );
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

      <h1>{t("auth.registerTitle")}</h1>
      <p className="lede">{t("auth.registerLede")}</p>

      <form onSubmit={submit}>
        <div className="field">
          <label htmlFor="email">{t("auth.email")}</label>
          <input id="email" name="email" type="email" autoComplete="email" required />
        </div>
        <div className="field">
          <label htmlFor="password">{t("auth.password")}</label>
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
          {busy ? t("auth.registering") : t("auth.registerButton")}
        </button>
      </form>

      {error && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}

      <p>
        <a href="/login">{t("auth.haveAccount")}</a>
      </p>
    </main>
  );
}
