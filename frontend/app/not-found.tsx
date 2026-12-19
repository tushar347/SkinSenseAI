"use client";

import { useT, LanguageToggle } from "../lib/i18n";
import { EmptyState, Mascot } from "../components/ui";

/**
 * The 404 page.
 *
 * A client component, because the copy is translated and there is no `metadata`
 * export to preserve — a 404 has no canonical URL worth describing. Next renders
 * this for any unmatched route, so the one thing it must do is offer a way out:
 * a blank page with a stack trace is the worst possible answer, and a redirect
 * to the dashboard would hide the fact that the link was wrong.
 */
export default function NotFound() {
  const t = useT();
  return (
    <main className="shell">
      <nav className="nav">
        <a className="brand" href="/">
          <Mascot small />
          <strong>{t("nav.brand")}</strong>
        </a>
        <span className="nav-links">
          <LanguageToggle />
        </span>
      </nav>

      <section className="section">
        <EmptyState
          title={t("errors.notFound")}
          body={t("errors.notFoundBody")}
          action={
            <div className="actions">
              <a className="primary" href="/dashboard">
                {t("errors.goDashboard")}
              </a>
              <a className="secondary" href="/">
                {t("errors.goHome")}
              </a>
            </div>
          }
        />
      </section>
    </main>
  );
}
