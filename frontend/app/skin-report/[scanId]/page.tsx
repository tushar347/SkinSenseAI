"use client";

import { useEffect, useState } from "react";
import { apiRequest } from "../../../lib/api";

type Scan = {
  scan_id: string;
  status: string;
  quality?: {
    accepted: boolean;
    issues: string[];
    width?: number;
    height?: number;
    brightness?: number;
    blur_score?: number;
  };
  message: string;
  model_version: string;
  mock: boolean;
  probabilities: Record<string, number>;
  safety_notice: string;
  created_at: string;
};

function confidence(status: string, probabilities: Record<string, number>) {
  const top = Math.max(0, ...Object.values(probabilities));
  return status === "SUCCESS"
    ? top >= 0.9
      ? "HIGH"
      : top >= 0.75
        ? "MODERATE"
        : "LOW"
    : "LOW";
}

export default function ReportPage({
  params,
}: {
  params: Promise<{ scanId: string }>;
}) {
  const [scan, setScan] = useState<Scan>();
  const [error, setError] = useState("");
  useEffect(() => {
    const raw = localStorage.getItem("skinsense_tokens");
    if (!raw) {
      window.location.href = "/login";
      return;
    }
    params.then(({ scanId }) =>
      apiRequest<Scan>(
        `/api/v1/skin/scans/${scanId}`,
        {},
        JSON.parse(raw).access_token,
      )
        .then(setScan)
        .catch((reason) =>
          setError(
            reason instanceof Error ? reason.message : "Unable to load report",
          ),
        ),
    );
  }, [params]);
  if (error)
    return (
      <main className="check shell">
        <a href="/history">Back to history</a>
        <p className="notice">{error}</p>
      </main>
    );
  if (!scan)
    return (
      <main className="check shell">
        <p>Loading report...</p>
      </main>
    );
  const top = Object.entries(scan.probabilities).sort(
    ([, a], [, b]) => b - a,
  )[0];
  return (
    <main className="check shell">
      <a href="/history">Back to history</a>
      <p className="eyebrow">Automated screening report</p>
      <h1>
        {scan.status === "SUCCESS" && top
          ? `Possible visible concern: ${top[0]}`
          : "No reliable screening result"}
      </h1>
      <p className="lede">
        Screening confidence: {confidence(scan.status, scan.probabilities)}
      </p>
      <p>{scan.message}</p>
      <section className="feature-grid">
        <article>
          <span>IMAGE QUALITY</span>
          <h2>{scan.quality?.accepted ? "Accepted" : "Needs retake"}</h2>
          <p>
            {scan.quality?.issues?.join(", ") || "No quality issues recorded."}
          </p>
        </article>
        <article>
          <span>MODEL</span>
          <h2>{scan.model_version}</h2>
          <p>
            {scan.mock
              ? "Development mock result. Model has not yet been evaluated."
              : "Approved model result."}
          </p>
        </article>
        <article>
          <span>OBSERVED SCORES</span>
          <h2>{top ? top[0] : "Unavailable"}</h2>
          <p>Scores are screening signals, not clinical probabilities.</p>
        </article>
      </section>
      <p className="notice">{scan.safety_notice}</p>
      <div className="actions">
        <a className="primary" href="/routine">
          View routine
        </a>
      </div>
    </main>
  );
}
