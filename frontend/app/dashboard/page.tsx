"use client";

import { apiRequest } from "../../lib/api";
import { useT } from "../../lib/i18n";
import { useResource } from "../../lib/useResource";
import { useUser } from "../../lib/user";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import { Card, ErrorState, Loading } from "../../components/ui";

type Scan = {
  scan_id: string;
  status: string;
  message: string;
  created_at: string;
};

export default function DashboardPage() {
  const t = useT();
  // The account comes from the shared provider, so this page and the nav above it
  // make one `/auth/me` request between them rather than one each.
  const { me } = useUser();
  const { data, error, loading, refresh } = useResource(async () => {
    const history = await apiRequest<Scan[]>("/api/v1/skin/scans");
    return { history };
  }, []);

  return (
    <main className="shell">
      <WorkspaceNav />
      <section className="hero">
        <p className="eyebrow">{t("dashboard.eyebrow")}</p>
        <h1>
          {me
            ? t("dashboard.greeting", { email: me.email })
            : t("dashboard.loadingWorkspace")}
        </h1>
        <p className="lede">{t("dashboard.lede")}</p>
        <div className="actions">
          <a className="primary" href="/skin-check">
            {t("home.startCheck")}
          </a>
          <a className="secondary" href="/routine">
            {t("dashboard.viewRoutine")}
          </a>
        </div>
      </section>

      {loading && <Loading label={t("dashboard.loadingWorkspace")} cards={3} />}
      {error !== null && <ErrorState error={error} onRetry={refresh} />}
      {data && (
        <section className="grid grid-3">
          <Card tone="blush">
            <span className="eyebrow">{t("dashboard.recentScans")}</span>
            <h2>{data.history.length}</h2>
            <p className="muted">
              {data.history[0]?.message ?? t("dashboard.noScans")}
            </p>
            <p>
              <a href="/history">{t("nav.history")}</a>
            </p>
          </Card>

          <Card tone="lavender">
            <span className="eyebrow">{t("dashboard.profileCard")}</span>
            <p>
              <a href="/profile">{t("dashboard.profileLink")}</a>
            </p>
            <p>
              <a href="/products">{t("dashboard.shopLink")}</a>
            </p>
            <p>
              <a href="/orders">{t("dashboard.ordersLink")}</a>
            </p>
            <p>
              <a href="/wishlist">{t("dashboard.wishlistLink")}</a>
            </p>
          </Card>

          <Card>
            <span className="eyebrow">{t("dashboard.securityCard")}</span>
            <p>
              <a href="/sessions">{t("dashboard.sessionsLink")}</a>
            </p>
            <p>
              <a href="/security">{t("dashboard.twoFactorLink")}</a>
            </p>
            <p>
              <a href="/verification">{t("dashboard.verificationLink")}</a>
            </p>
          </Card>
        </section>
      )}
    </main>
  );
}
