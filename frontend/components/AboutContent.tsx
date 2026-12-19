"use client";

import { useT, type TranslationKey } from "../lib/i18n";
import { Card, Mascot, MedicalNotice } from "./ui";

/**
 * The body of `/about`.
 *
 * It lives in its own file because a `"use client"` page cannot export
 * `metadata`, and this page needs both: the copy is translated, so it has to be
 * a client component, and it is the one public page a search engine should
 * index, so it has to keep its title and description. A server page that renders
 * this client child satisfies both without giving up either.
 */
const PRINCIPLES: { title: TranslationKey; body: TranslationKey }[] = [
  { title: "about.principle1Title", body: "about.principle1Body" },
  { title: "about.principle2Title", body: "about.principle2Body" },
  { title: "about.principle3Title", body: "about.principle3Body" },
  { title: "about.principle4Title", body: "about.principle4Body" },
];

export function AboutContent() {
  const t = useT();
  return (
    <main className="check shell">
      <nav className="nav">
        <a className="brand" href="/">
          <Mascot small />
          <strong>{t("nav.brand")}</strong>
        </a>
        <span className="nav-links">
          <a href="/login">{t("nav.signIn")}</a>
        </span>
      </nav>

      <p className="eyebrow">{t("about.eyebrow")}</p>
      <h1>{t("about.title")}</h1>
      <p className="lede">{t("about.lede")}</p>

      <section className="section stack-tight">
        <p>{t("about.p1")}</p>
        <p>{t("about.p2")}</p>
        <p>{t("about.p3")}</p>
      </section>

      <section className="feature-grid">
        {PRINCIPLES.map((item) => (
          <Card key={item.title} interactive>
            <h2>{t(item.title)}</h2>
            <p>{t(item.body)}</p>
          </Card>
        ))}
      </section>

      <div className="section">
        <MedicalNotice />
      </div>

      <div className="actions">
        <a className="primary" href="/skin-check">
          {t("home.startCheck")}
        </a>
        <a className="secondary" href="/dashboard">
          {t("errors.goDashboard")}
        </a>
      </div>
    </main>
  );
}
