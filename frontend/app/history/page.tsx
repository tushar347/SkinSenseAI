"use client";

import { useEffect, useState } from "react";
import { apiRequest } from "../../lib/api";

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
    const raw = localStorage.getItem("skinsense_tokens");
    if (!raw) {
      window.location.href = "/login";
      return;
    }
    const token = JSON.parse(raw).access_token;
    apiRequest<Scan[]>("/api/v1/skin/scans", {}, token)
      .then(setScans)
      .catch((reason) =>
        setError(
          reason instanceof Error ? reason.message : "Unable to load history",
        ),
      );
  }, []);
  async function remove(scanId: string) {
    const raw = localStorage.getItem("skinsense_tokens");
    if (!raw) return;
    await apiRequest(
      `/api/v1/skin/scans/${scanId}`,
      { method: "DELETE" },
      JSON.parse(raw).access_token,
    );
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
