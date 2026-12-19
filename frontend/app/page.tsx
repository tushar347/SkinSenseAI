"use client";

import { useT } from "../lib/i18n";
import { LanguageToggle } from "../lib/i18n";
import { Card, Mascot } from "../components/ui";

export default function HomePage() {
  const t = useT();
  return (
    <main className="shell">
      <nav className="nav">
        <span className="brand">
          <Mascot small />
          <strong>{t("nav.brand")}</strong>
        </span>
        <span className="nav-links">
          <a href="/login">{t("nav.signIn")}</a>
          <LanguageToggle />
        </span>
      </nav>

      <section className="hero rise">
        <p className="eyebrow">{t("home.eyebrow")}</p>
        <h1>{t("home.title")}</h1>
        <p className="lede">{t("home.lede")}</p>
        <div className="actions">
          <a className="primary" href="/skin-check">
            {t("home.startCheck")}
          </a>
          <a className="secondary" href="/about">
            {t("home.about")}
          </a>
        </div>
      </section>

      <section className="feature-grid" aria-label={t("home.eyebrow")}>
        <Card tone="blush" interactive>
          <span className="eyebrow">01</span>
          <h2>{t("home.feature1Title")}</h2>
          <p>{t("home.feature1Body")}</p>
        </Card>
        <Card tone="lavender" interactive>
          <span className="eyebrow">02</span>
          <h2>{t("home.feature2Title")}</h2>
          <p>{t("home.feature2Body")}</p>
        </Card>
        <Card interactive>
          <span className="eyebrow">03</span>
          <h2>{t("home.feature3Title")}</h2>
          <p>{t("home.feature3Body")}</p>
        </Card>
      </section>
    </main>
  );
}
