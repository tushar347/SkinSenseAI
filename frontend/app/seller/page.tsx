"use client";

import { useState, type FormEvent } from "react";
import { ApiError, apiRequest } from "../../lib/api";
import { useT } from "../../lib/i18n";
import { useResource } from "../../lib/useResource";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import {
  Badge,
  Card,
  ErrorState,
  Loading,
  MascotTip,
} from "../../components/ui";

type Application = {
  applied: boolean;
  id?: string;
  business_name: string | null;
  status: string;
  created_at: string | null;
};

/** What the seller portal will eventually own; listed so the page says what is missing. */
type Listing = { id: string };

const STATUS_TONE: Record<string, "ok" | "warn" | "danger" | "default"> = {
  APPROVED: "ok",
  PENDING: "warn",
  REJECTED: "danger",
};

const STATUS_KEY: Record<string, "seller.statusApproved" | "seller.statusPending" | "seller.statusRejected" | "seller.statusNotApplied"> = {
  APPROVED: "seller.statusApproved",
  PENDING: "seller.statusPending",
  REJECTED: "seller.statusRejected",
};

/**
 * The seller landing page: application status, and the form to apply.
 *
 * This is the *entry* to the seller role, not the seller portal. The portal —
 * product CRUD, fulfilment, payouts, analytics — is M5. What is here is what
 * exists on the backend today: an application, its status, and the listings an
 * approved seller already has.
 *
 * The status comes from `GET /seller/application`, which any signed-in account
 * may call, rather than from `GET /seller/profile`, which needs the seller
 * role. The role is granted on approval, so `/profile` used to refuse the very
 * person who had just applied — the page that asks them to wait could not say
 * what it was waiting for.
 */
export default function SellerPage() {
  const t = useT();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const { data, error: loadError, loading, refresh } = useResource(async () => {
    const application = await apiRequest<Application>("/api/v1/seller/application");
    // Listings are role-gated, so only an approved seller reaches this call.
    // A 403 here would mean the application says APPROVED while the role says
    // otherwise, which is a real inconsistency and is left to surface as an
    // error rather than being swallowed.
    const listings =
      application.status === "APPROVED"
        ? await apiRequest<Listing[]>("/api/v1/seller/products")
        : [];
    return { application, listings };
  }, []);

  const application = data?.application;
  const applied = Boolean(application?.applied);

  async function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await apiRequest("/api/v1/seller/apply", {
        method: "POST",
        body: JSON.stringify({
          business_name: String(data.get("business_name") ?? ""),
        }),
      });
      setMessage(t("seller.applied"));
      refresh();
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 409) {
        setError(t("seller.alreadyApplied"));
      } else {
        setError(
          reason instanceof Error ? reason.message : t("seller.applyFailed"),
        );
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("nav.seller")}</p>
      <h1>{t("seller.title")}</h1>
      <p className="lede">{t("seller.lede")}</p>

      {loading && <Loading label={t("common.loading")} />}
      {loadError !== null && (
        <ErrorState
          error={loadError}
          onRetry={refresh}
          title={t("seller.loadFailed")}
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

      {data && !applied && (
        <Card tone="blush" className="section">
          <h2>{t("seller.applyButton")}</h2>
          <p className="muted">{t("seller.applyLede")}</p>
          <form onSubmit={apply}>
            <div className="field">
              <label htmlFor="business_name">{t("seller.businessName")}</label>
              <input
                id="business_name"
                name="business_name"
                minLength={2}
                maxLength={180}
                required
              />
            </div>
            <button className="primary" type="submit" disabled={busy}>
              {busy ? t("seller.applying") : t("seller.applyButton")}
            </button>
          </form>
        </Card>
      )}

      {data && applied && (
        <Card className="section stack-tight">
          <div className="row-between">
            <h2>{application?.business_name}</h2>
            <Badge tone={STATUS_TONE[application?.status ?? ""] ?? "default"}>
              {t(STATUS_KEY[application?.status ?? ""] ?? "seller.statusNotApplied")}
            </Badge>
          </div>
          <p className="muted">
            {t("seller.statusLabel")}:{" "}
            {t(STATUS_KEY[application?.status ?? ""] ?? "seller.statusNotApplied")}
          </p>
          {application?.status === "APPROVED" ? (
            <p className="muted">
              {t("seller.listings", { count: data.listings.length })}
            </p>
          ) : (
            <p className="muted">{t("seller.pendingBody")}</p>
          )}
        </Card>
      )}

      <div className="section">
        <MascotTip>{t("seller.noKycNote")}</MascotTip>
      </div>
    </main>
  );
}
