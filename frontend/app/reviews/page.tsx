"use client";

import { useT } from "../../lib/i18n";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import { EmptyState, MascotTip } from "../../components/ui";

/**
 * Reviews — a placeholder, and the page says so.
 *
 * The roadmap lists reviews under M4-7, gated on a **verified purchase**, and
 * there is no review table, no endpoint and no way to prove a purchase yet. The
 * two options were to leave `/reviews` as a 404, or to render something that
 * looks like a review list. The first is honest but breaks the navigation; the
 * second would be a fabricated review feed.
 *
 * So this page states that the feature does not exist and why. A placeholder
 * that tells the truth is not the same as a stub that pretends.
 */
export default function ReviewsPage() {
  const t = useT();
  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("nav.products")}</p>
      <h1>{t("reviews.title")}</h1>
      <p className="lede">{t("reviews.lede")}</p>

      <section className="section">
        <EmptyState
          title={t("reviews.emptyTitle")}
          body={t("reviews.notBuilt")}
        />
      </section>

      <div className="section">
        <MascotTip>{t("reviews.emptyBody")}</MascotTip>
      </div>
    </main>
  );
}
