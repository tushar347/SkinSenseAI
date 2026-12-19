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

type Seller = {
  id?: string;
  business_name?: string;
  status?: string;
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
 */
export default function SellerPage() {
  const t = useT();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const { data, error: loadError, loading, refresh } = useResource(async () => {
    try {
      const profile = await apiRequest<Seller>("/api/v1/seller/profile");
      // Listings are role-gated too, so an approved seller is the only account
      // that reaches this call.
      const listings =
        profile.status === "APPROVED"
          ? await apiRequest<Listing[]>("/api/v1/seller/products")
          : [];
      return { profile, listings, readable: true };
    } catch (reason) {
      // `GET /seller/profile` requires the seller role, and the role is only
      // granted on approval. So a customer who has applied and is still PENDING
      // is refused by the server and cannot read their own application status.
      // That is a gap in the backend, not a page error, and showing a red panel
      // would make the page look broken to the very person who just applied.
      // The page says so in words instead, and `POST /seller/apply` still
      // answers 409 for a second application, which is what the form surfaces.
      if (reason instanceof ApiError && reason.status === 403) {
        return { profile: null, listings: [], readable: false };
      }
      throw reason;
    }
  }, []);

  const seller = data?.profile;
  const applied = Boolean(seller?.id);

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

      {data && !data.readable && (
        <p className="notice notice-warn section">
          {t("seller.statusUnreadable")}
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
            <h2>{seller?.business_name}</h2>
            <Badge tone={STATUS_TONE[seller?.status ?? ""] ?? "default"}>
              {t(STATUS_KEY[seller?.status ?? ""] ?? "seller.statusNotApplied")}
            </Badge>
          </div>
          <p className="muted">
            {t("seller.statusLabel")}:{" "}
            {t(STATUS_KEY[seller?.status ?? ""] ?? "seller.statusNotApplied")}
          </p>
          {seller?.status === "APPROVED" ? (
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
