"use client";

import { use } from "react";
import { apiRequest } from "../../../lib/api";
import { captureFixKey } from "../../../lib/captureHints";
import { useT } from "../../../lib/i18n";
import { resultLineKey, showsNoModelBadge } from "../../../lib/resultSource";
import { useResource } from "../../../lib/useResource";
import { WorkspaceNav } from "../../../components/WorkspaceNav";
import {
  Badge,
  Card,
  ErrorState,
  Loading,
  MedicalNotice,
  Meter,
  MockBadge,
} from "../../../components/ui";

type Scan = {
  scan_id: string;
  status: string;
  quality?: {
    accepted: boolean;
    issues: string[];
    width?: number;
    height?: number;
    brightness?: number;
    /**
     * M3.1's replacement for `blur_score`. A row written before that change has
     * `undefined` here rather than a stale number that would read as a
     * measurement of something else.
     */
    sharpness?: number;
    clipped_fraction?: number;
    flatness?: number;
    /**
     * Measured and reported, never used to reject: its rejection rate tracks how
     * a person's skin photographs. See `ai/inference/quality.py`.
     */
    skin_fraction?: number;
  };
  message: string;
  model_version: string;
  model_name: string;
  mock: boolean;
  /**
   * Whether a model produced this scan's output. `mock: false` does not mean a
   * real model answered — a quality-rejected or model-unavailable scan carries
   * it too, because nothing mock was involved. The server derives this from the
   * stored status so the two can never disagree.
   */
  result_source: "model" | "mock" | "none";
  predicted_class_label: string | null;
  probabilities: Record<string, number>;
  observations: string[];
  safety_notice: string;
  confidence_category: "LOW" | "MODERATE" | "HIGH";
  created_at: string;
};

const CONFIDENCE_KEY = {
  HIGH: "report.confidenceHigh",
  MODERATE: "report.confidenceModerate",
  LOW: "report.confidenceLow",
} as const;

/**
 * One scan's screening result.
 *
 * The confidence label comes from the server (`confidence_category`) rather than
 * being recomputed here. The old page worked it out from the top probability,
 * which meant the number the user saw and the number the audit trail recorded
 * were computed by two different pieces of code — and they could disagree.
 */
export default function ReportPage({
  params,
}: {
  params: Promise<{ scanId: string }>;
}) {
  const { scanId } = use(params);
  const t = useT();
  const { data: scan, error, loading, refresh } = useResource(
    () => apiRequest<Scan>(`/api/v1/skin/scans/${scanId}`),
    [scanId],
  );

  const ranked = scan
    ? Object.entries(scan.probabilities).sort(([, a], [, b]) => b - a)
    : [];
  const top = ranked[0];

  return (
    <main className="shell">
      <WorkspaceNav />
      <div className="check">
        <p className="eyebrow">{t("report.eyebrow")}</p>

        {loading && <Loading label={t("report.loadingReport")} />}
        {error !== null && (
          <ErrorState
            error={error}
            onRetry={refresh}
            title={t("report.loadFailed")}
          />
        )}

        {scan && (
          <>
            <h1>
              {scan.status === "SUCCESS" && top
                ? t("report.possibleConcern", {
                    label: scan.predicted_class_label ?? top[0],
                  })
                : t("report.noResult")}
            </h1>

            <div className="row">
              <Badge tone="default">
                {t("report.confidence")}:{" "}
                {t(CONFIDENCE_KEY[scan.confidence_category])}
              </Badge>
              {scan.mock && <MockBadge />}
              {showsNoModelBadge(scan.result_source) && (
                <Badge tone="warn">{t("report.noModelRan")}</Badge>
              )}
            </div>

            <p className="lede section">{scan.message}</p>
            {/* The server's `safety_notice` is English-only, so it is not passed
             * in: doing so would leave an untranslated sentence on a Bangla
             * page, and the rule that this notice always appears is met by the
             * component, not by that string. The server copy is still shown, but
             * in the model's own card where a machine-generated English line
             * belongs with the rest of the machine-generated output. */}
            <MedicalNotice />

            <section className="grid grid-3 section">
              <Card tone="blush">
                <span className="eyebrow">{t("report.imageQuality")}</span>
                <h2>
                  {scan.quality?.accepted
                    ? t("report.qualityAccepted")
                    : t("report.qualityRetake")}
                </h2>
                {/* M3.1's fix hints. This card used to print the gate's issue
                 * codes — `IMAGE_BLURRY, NOT_A_PHOTO` — which names the problem
                 * in a machine's vocabulary and tells the reader nothing about
                 * what to do. Each code maps to one instruction; the mapping
                 * lives in `lib/captureHints.ts` so it can be tested, because
                 * nothing this repository runs can exercise JSX. */}
                {scan.quality && scan.quality.issues.length > 0 ? (
                  <>
                    <p className="muted">{t("report.retakeAdvice")}</p>
                    <ul className="list">
                      {scan.quality.issues.map((issue) => (
                        <li key={issue}>{t(captureFixKey(issue))}</li>
                      ))}
                    </ul>
                  </>
                ) : (
                  <p className="muted">{t("report.noQualityIssues")}</p>
                )}
              </Card>

              <Card tone="lavender">
                <span className="eyebrow">{t("report.model")}</span>
                <h2>{scan.model_name}</h2>
                <p className="muted">{scan.model_version}</p>
                <p className="muted">
                  {/* `mock: false` is not the same as "a real model produced
                   * this". A scan rejected by the quality gate, or one answered
                   * while no model could serve, carries `mock: false` because
                   * nothing mock was involved — no model ran at all. Reading the
                   * flag alone made this card claim "Approved model result." for
                   * a scan that never reached a predictor. The branch lives in
                   * `lib/resultSource.ts` so `scripts/test-api.mjs` can test it. */}
                  {t(resultLineKey(scan.result_source))}
                </p>
                <p className="faint">{scan.safety_notice}</p>
              </Card>

              <Card>
                <span className="eyebrow">{t("report.observations")}</span>
                {scan.observations.length === 0 ? (
                  <p className="muted">{t("report.unavailable")}</p>
                ) : (
                  <ul className="list">
                    {scan.observations.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                )}
              </Card>
            </section>

            <section className="section">
              <h2>{t("report.scores")}</h2>
              <p className="muted">{t("report.scoresNote")}</p>
              {ranked.length === 0 ? (
                <p className="muted">{t("report.unavailable")}</p>
              ) : (
                <Card className="stack-tight">
                  {ranked.map(([label, score]) => (
                    <Meter key={label} label={label} value={score} />
                  ))}
                </Card>
              )}
            </section>

            <div className="actions">
              <a className="primary" href="/routine">
                {t("report.viewRoutine")}
              </a>
              <a className="secondary" href="/skin-check">
                {t("report.retake")}
              </a>
            </div>
          </>
        )}
      </div>
    </main>
  );
}
