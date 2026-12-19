"use client";

import { LoginForm } from "../../../components/LoginForm";
import { useT, LanguageToggle } from "../../../lib/i18n";
import { Mascot } from "../../../components/ui";

export default function AdminLoginPage() {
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
        heading={t("auth.adminTitle")}
        lede={t("auth.adminLede")}
      >
        <p className="muted">{t("auth.adminNote")}</p>
        <p>
          <a href="/login">{t("auth.signInTitle")}</a>
        </p>
      </LoginForm>
    </main>
  );
}
