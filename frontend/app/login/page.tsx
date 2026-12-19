"use client";

import { LoginForm } from "../../components/LoginForm";
import { useT } from "../../lib/i18n";
import { LanguageToggle } from "../../lib/i18n";
import { Mascot } from "../../components/ui";

export default function LoginPage() {
  const t = useT();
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

      <LoginForm
        heading={t("auth.signInTitle")}
        lede={t("auth.signInLede")}
      >
        <p>
          <a href="/register">{t("auth.noAccount")}</a>
        </p>
        <p>
          <a href="/forgot-password">{t("auth.forgotPassword")}</a>
        </p>
        {/* The three portals are three doors onto one auth backend, so the
         * links are here for a person who knows which workspace they want —
         * not as a gate. A customer who signs in here and follows an admin
         * link is refused by the API, not by this page. */}
        <p className="muted">
          {t("auth.workspaceLinks")}{" "}
          <a href="/seller/login">{t("nav.seller")}</a> ·{" "}
          <a href="/admin/login">{t("nav.admin")}</a>
        </p>
      </LoginForm>
    </main>
  );
}
