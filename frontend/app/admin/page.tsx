"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError, apiRequest, redirectToLogin } from "../../lib/api";
import { WorkspaceNav } from "../../components/WorkspaceNav";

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

/**
 * The admin overview, plus the seller-application queue.
 *
 * Approval is the one admin action that grants a role, so it lives here rather
 * than being left as an API-only capability. Every button still relies on the
 * server: the page shows what `/api/v1/admin/sellers` returned, and a caller
 * without the admin role is refused by the route, not by the missing button.
 */
export default function AdminPage() {
  const [summary, setSummary] = useState<Summary>();
  const [sellers, setSellers] = useState<Seller[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState("");

  const load = useCallback(() => {
    Promise.all([
      apiRequest<Summary>("/api/v1/admin/summary"),
      apiRequest<Seller[]>("/api/v1/admin/sellers"),
    ])
      .then(([counts, applications]) => {
        setSummary(counts);
        setSellers(applications);
      })
      .catch((reason) => {
        if (reason instanceof ApiError && reason.status === 401) {
          redirectToLogin();
          return;
        }
        setError(
          reason instanceof Error
            ? reason.message
            : "Admin access is unavailable",
        );
      });
  }, []);

  useEffect(load, [load]);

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
          ? `${seller.business_name} approved. The account now holds the seller role.`
          : `${seller.business_name} rejected.`,
      );
      load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That did not work.");
    } finally {
      setBusy("");
    }
  }

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">Operations</p>
      <h1>Admin overview</h1>
      <p>Administrative data is protected by backend RBAC.</p>
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      <section className="feature-grid">
        {summary &&
          Object.entries(summary).map(([label, value]) => (
            <article key={label}>
              <span>{label.replaceAll("_", " ")}</span>
              <h2>{value}</h2>
              <p>Current local count</p>
            </article>
          ))}
      </section>

      <h2>Seller applications</h2>
      {sellers.length === 0 ? (
        <p>No applications yet.</p>
      ) : (
        <section className="history-list">
          {sellers.map((seller) => (
            <article className="history-item" key={seller.id}>
              <div>
                <h2>{seller.business_name}</h2>
                <p>{seller.status}</p>
              </div>
              <div className="actions">
                <button
                  className="primary"
                  type="button"
                  onClick={() => decide(seller, "approve")}
                  disabled={busy === seller.id || seller.status === "APPROVED"}
                >
                  Approve
                </button>
                <button
                  className="secondary"
                  type="button"
                  onClick={() => decide(seller, "reject")}
                  disabled={busy === seller.id || seller.status === "REJECTED"}
                >
                  Reject
                </button>
              </div>
            </article>
          ))}
        </section>
      )}

      <p className="notice">
        Raw scan images are not included in this dashboard.
      </p>
    </main>
  );
}
