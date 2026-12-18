"use client";

import { useEffect, useState } from "react";
import { ApiError, apiRequest, redirectToLogin } from "../../lib/api";

type Scan = {
  scan_id: string;
  status: string;
  message: string;
  model_version: string;
  created_at: string;
};

export default function HistoryPage() {
  const [scans, setScans] = useState<Scan[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    apiRequest<Scan[]>("/api/v1/skin/scans")
      .then(setScans)
      .catch((reason) => {
        if (reason instanceof ApiError && reason.status === 401) {
          redirectToLogin();
          return;
        }
        setError(
          reason instanceof Error ? reason.message : "Unable to load history",
        );
      });
  }, []);
  async function remove(scanId: string) {
    await apiRequest(`/api/v1/skin/scans/${scanId}`, { method: "DELETE" });
    setScans((current) => current.filter((scan) => scan.scan_id !== scanId));
  }
  return (
    <main className="shell">
      <a href="/dashboard">Back to dashboard</a>
      <h1>Scan history</h1>
      <p>
        History shows screening records only. It does not establish improvement
        or worsening.
      </p>
      {error && <p className="notice">{error}</p>}
      <section className="feature-grid">
        {scans.map((scan) => (
          <article key={scan.scan_id}>
            <span>{new Date(scan.created_at).toLocaleDateString()}</span>
            <h2>{scan.status}</h2>
            <p>{scan.message}</p>
            <p>Model: {scan.model_version}</p>
            <div className="actions">
              <a className="secondary" href={`/skin-report/${scan.scan_id}`}>
                View report
              </a>
              <button
                className="secondary"
                onClick={() => remove(scan.scan_id)}
              >
                Delete
              </button>
            </div>
          </article>
        ))}
      </section>
      {scans.length === 0 && <p className="notice">No saved scans yet.</p>}
    </main>
  );
}
