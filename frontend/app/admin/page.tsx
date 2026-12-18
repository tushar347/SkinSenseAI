"use client";

import { useEffect, useState } from "react";
import { ApiError, apiRequest, redirectToLogin } from "../../lib/api";

type Summary = {
  users: number;
  scans: number;
  quality_rejections: number;
  abstentions: number;
  products: number;
  datasets: number;
  models: number;
};

export default function AdminPage() {
  const [summary, setSummary] = useState<Summary>();
  const [error, setError] = useState("");
  useEffect(() => {
    apiRequest<Summary>("/api/v1/admin/summary")
      .then(setSummary)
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
  return (
    <main className="shell">
      <a href="/dashboard">Back to dashboard</a>
      <p className="eyebrow">Operations</p>
      <h1>Admin overview</h1>
      <p>Administrative data is protected by backend RBAC.</p>
      {error && <p className="notice">{error}</p>}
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
      <p className="notice">
        Raw scan images are not included in this dashboard.
      </p>
    </main>
  );
}
