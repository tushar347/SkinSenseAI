"use client";

import { useState } from "react";
import { apiRequest } from "../../lib/api";
import { useT } from "../../lib/i18n";
import { useResource } from "../../lib/useResource";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  Loading,
  MascotTip,
} from "../../components/ui";

type Summary = {
  users: number;
  scans: number;
  quality_rejections: number;
  abstentions: number;
  products: number;
  datasets: number;
  models: number;
};

type Seller = {
  id: string;
  user_id: string;
  business_name: string;
  status: string;
};

/** The seven counters `/api/v1/admin/summary` returns, in a fixed display order. */
const SUMMARY_KEYS = [
  "users",
  "scans",
  "quality_rejections",
  "abstentions",
  "products",
  "datasets",
  "models",
] as const;

/**
 * The admin overview, plus the seller-application queue.
 *
 * Approval is the one admin action that grants a role, so it lives here rather
 * than being left as an API-only capability. Every button still relies on the
 * server: the page shows what `/api/v1/admin/sellers` returned, and a caller
 * without the admin role is refused by the route, not by the missing button.
 */
export default function AdminPage() {
  const t = useT();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");

  const { data, error: loadError, loading, refresh } = useResource(async () => {
    const [summary, sellers] = await Promise.all([
      apiRequest<Summary>("/api/v1/admin/summary"),
      apiRequest<Seller[]>("/api/v1/admin/sellers"),
    ]);
    return { summary, sellers };
  }, []);

  async function decide(seller: Seller, decision: "approve" | "reject") {
    setBusy(seller.id);
    setError("");
    setMessage("");
    try {
      await apiRequest(`/api/v1/admin/sellers/${seller.id}/${decision}`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      setMessage(
        decision === "approve"
          ? t("admin.approvedDetail", { name: seller.business_name })
          : t("admin.rejectedDetail", { name: seller.business_name }),
      );
      refresh();
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : t("admin.decisionFailed"),
      );
    } finally {
      setBusy("");
    }
  }

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("nav.admin")}</p>
      <h1>{t("admin.title")}</h1>
      <p className="lede">{t("admin.lede")}</p>

      {loading && <Loading label={t("common.loading")} cards={2} />}
      {loadError !== null && (
        <ErrorState
          error={loadError}
          onRetry={refresh}
          title={t("admin.loadFailed")}
        />
      )}

      {error && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
      {message && (
        <p role="status" className="notice notice-ok">
          {message}
        </p>
      )}

      {data && (
        <>
          <section className="section">
            <h2>{t("admin.summary")}</h2>
            <div className="grid grid-3">
              {SUMMARY_KEYS.map((key) => (
                <Card key={key} className="stack-tight">
                  <span className="eyebrow">{key.replaceAll("_", " ")}</span>
                  <h3>{data.summary[key]}</h3>
                  <p className="faint">{t("admin.countNote")}</p>
                </Card>
              ))}
            </div>
          </section>

          <section className="section">
            <h2>{t("admin.sellers")}</h2>
            {data.sellers.length === 0 ? (
              <EmptyState
                title={t("admin.noPending")}
                body={t("admin.countNote")}
              />
            ) : (
              <div className="history-list">
                {data.sellers.map((seller) => (
                  <Card key={seller.id}>
                    <div className="row-between">
                      <h3>{seller.business_name}</h3>
                      <Badge
                        tone={
                          seller.status === "APPROVED"
                            ? "ok"
                            : seller.status === "REJECTED"
                              ? "danger"
                              : "warn"
                        }
                      >
                        {seller.status}
                      </Badge>
                    </div>
                    <div className="row">
                      <button
                        className="primary btn-small"
                        type="button"
                        onClick={() => decide(seller, "approve")}
                        disabled={
                          busy === seller.id || seller.status === "APPROVED"
                        }
                      >
                        {busy === seller.id
                          ? t("admin.approving")
                          : t("admin.approve")}
                      </button>
                      <button
                        className="secondary btn-small"
                        type="button"
                        onClick={() => decide(seller, "reject")}
                        disabled={
                          busy === seller.id || seller.status === "REJECTED"
                        }
                      >
                        {busy === seller.id
                          ? t("admin.rejecting")
                          : t("admin.reject")}
                      </button>
                    </div>
                  </Card>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      <div className="section">
        <MascotTip>{t("admin.noImagesNote")}</MascotTip>
      </div>
    </main>
  );
}
