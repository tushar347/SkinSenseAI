"use client";

import { useState } from "react";
import { ApiError, apiRequest, apiUpload } from "../../lib/api";
import { captureFixKey } from "../../lib/captureHints";
import { useT } from "../../lib/i18n";
import {
  renderableSkinType,
  showsNoModelBadge,
  skinTypeLineKey,
} from "../../lib/skinTypeResult";
import { useResource } from "../../lib/useResource";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  Loading,
  MedicalNotice,
  Meter,
  MockBadge,
} from "../../components/ui";

type Consent = { consent_type: string; granted: boolean };

type SkinTypeAnswer = {
  status: string;
  result_source: "model" | "mock" | "none";
  accepted: boolean;
  issues: string[];
  quality?: { accepted: boolean; issues: string[] };
  predicted_class: string | null;
  predicted_class_label: string | null;
  scores: Record<string, number>;
  confidence_category: "LOW" | "MODERATE" | "HIGH";
  message: string;
  model_version: string;
  model_name: string;
  safety_notice: string;
};

const SCAN_CONSENT = "SCAN_PROCESSING";

const CONFIDENCE_KEY = {
  HIGH: "skinType.confidenceHigh",
  MODERATE: "skinType.confidenceModerate",
  LOW: "skinType.confidenceLow",
} as const;

/**
 * One photo in, one skin-type answer out, and nothing kept.
 *
 * Three things this page does that a simpler version would not:
 *
 * **It branches on `result_source`, not on a mock flag.** A rejected photo and an
 * unavailable model both involve no mock, so a page reading a flag prints
 * "Approved model result." for an answer nothing produced. `lib/skinTypeResult.ts`
 * owns the branch so `scripts/test-api.mjs` can test it — nothing this repository
 * runs can exercise JSX.
 *
 * **It never renders a class for an abstention.** The server withholds
 * `predicted_class` when it abstains, and `renderableSkinType` refuses one even
 * if it arrived: the abstention tells the reader to answer the questionnaire, and
 * a label beside that sentence would contradict it.
 *
 * **A rejection is an answer, not an error.** The gate returns 200 with issue
 * codes, and this page shows the same translated fix hints the scan report uses —
 * `lib/captureHints.ts`, the same mapping — so the two cannot drift apart.
 *
 * The empty state is the page before any photo is chosen: there is deliberately
 * no history to list, because nothing is stored. M3.10 is where a stored history
 * would belong, designed once with its retention rule.
 */
export default function SkinTypePage() {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<SkinTypeAnswer | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  const { data, error, loading, refresh } = useResource(
    () => apiRequest<Consent[]>("/api/v1/consents"),
    [],
  );
  const consentGranted =
    data?.find((item) => item.consent_type === SCAN_CONSENT)?.granted ?? false;

  async function grantConsent() {
    setBusy(true);
    try {
      await apiRequest(`/api/v1/consents/${SCAN_CONSENT}`, {
        method: "PUT",
        body: JSON.stringify({ granted: true }),
      });
      refresh();
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) return;
      setFailed(reason instanceof Error ? reason.message : t("scan.consentFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function submit(form: FormData) {
    const image = form.get("image");
    if (!(image instanceof File) || image.size === 0) {
      setFailed(t("scan.chooseFirst"));
      return;
    }
    setBusy(true);
    setFailed(null);
    setAnswer(null);
    try {
      setAnswer(await apiUpload<SkinTypeAnswer>("/api/v1/skin/type", form));
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) return;
      setFailed(reason instanceof Error ? reason.message : t("skinType.failed"));
    } finally {
      setBusy(false);
    }
  }

  const rendered = answer
    ? renderableSkinType(answer.status, answer.predicted_class)
    : null;
  const ranked = answer
    ? Object.entries(answer.scores).sort(([, a], [, b]) => b - a)
    : [];

  return (
    <main className="shell">
      <WorkspaceNav />
      <div className="check">
        <p className="eyebrow">{t("skinType.eyebrow")}</p>
        <h1>{t("skinType.title")}</h1>
        <p className="lede">{t("skinType.lede")}</p>
        <MedicalNotice />

        {loading && <Loading label={t("common.loading")} />}
        {error !== null && <ErrorState error={error} onRetry={refresh} />}

        {data && !consentGranted && (
          <Card tone="blush" className="section">
            <h2>{t("onboarding.consentTitle")}</h2>
            <p>{t("scan.consentNeeded")}</p>
            <p className="muted">{t("onboarding.consentScanHelp")}</p>
            <button className="primary" onClick={grantConsent} disabled={busy}>
              {busy ? t("scan.allowing") : t("scan.allowButton")}
            </button>
          </Card>
        )}

        {data && consentGranted && (
          <form action={submit} className="section">
            <div className="field">
              <label htmlFor="image">{t("skinType.imageLabel")}</label>
              <input
                id="image"
                name="image"
                type="file"
                accept="image/jpeg,image/png,image/webp"
                required
              />
              <p className="field-hint">{t("skinType.imageHint")}</p>
            </div>
            <button className="primary" type="submit" disabled={busy}>
              {busy ? t("skinType.submitting") : t("skinType.submitButton")}
            </button>
            {/* Nothing is stored, so there is nothing to come back to. Saying so
             * is the honest answer to "where are my past results?", and it is the
             * reason this is a decision rather than an omission. */}
            <p className="field-hint">{t("skinType.notStored")}</p>
          </form>
        )}

        {/* The empty state, stated rather than implied by a bare form. The form
         * above is the input; this is what the page is for and what it will not
         * do, so a reader who arrives with no photo yet is told the terms
         * instead of guessing them from a file picker. */}
        {data && consentGranted && answer === null && !busy && failed === null && (
          <div className="section">
            <EmptyState
              title={t("skinType.emptyTitle")}
              body={t("skinType.emptyBody")}
            />
          </div>
        )}

        {failed && (
          <p role="status" className="notice notice-error">
            {failed}
          </p>
        )}

        {answer && !answer.accepted && (
          <Card tone="blush" className="section">
            <h2>{t("skinType.rejectedTitle")}</h2>
            <p className="muted">{t("skinType.rejectedBody")}</p>
            {answer.issues.length > 0 && (
              <>
                <p className="muted">{t("report.retakeAdvice")}</p>
                <ul className="list">
                  {answer.issues.map((issue) => (
                    <li key={issue}>{t(captureFixKey(issue))}</li>
                  ))}
                </ul>
              </>
            )}
          </Card>
        )}

        {answer && answer.accepted && (
          <section className="section">
            <h2>
              {rendered
                ? t("skinType.result", { label: answer.predicted_class_label ?? rendered })
                : t("skinType.noResult")}
            </h2>

            <div className="row">
              <Badge tone="default">
                {t("skinType.confidence")}:{" "}
                {t(CONFIDENCE_KEY[answer.confidence_category])}
              </Badge>
              {answer.result_source === "mock" && <MockBadge />}
              {showsNoModelBadge(answer.result_source) && (
                // A badge is a label, not a sentence: `.badge` sets
                // `white-space: nowrap`, so a full sentence inside one would
                // overflow a narrow phone rather than wrap. The sentence lives in
                // the model card below, where it has room.
                <Badge tone="warn">{t("skinType.noModelBadge")}</Badge>
              )}
            </div>

            <p className="lede section">{answer.message}</p>

            {/* An abstention names the questionnaire, and the action beside it is
             * the questionnaire — not a retake. Telling somebody to take a better
             * photo when the answer was "a photo cannot tell us this" would send
             * them round the loop. */}
            {answer.status === "UNCERTAIN" && (
              <div className="actions">
                <a className="primary" href="/onboarding">
                  {t("skinType.answerQuestionnaire")}
                </a>
              </div>
            )}

            <section className="grid grid-3 section">
              <Card tone="blush">
                <span className="eyebrow">{t("report.imageQuality")}</span>
                <h2>
                  {answer.quality?.accepted
                    ? t("report.qualityAccepted")
                    : t("report.qualityRetake")}
                </h2>
                <p className="muted">{t("report.noQualityIssues")}</p>
              </Card>

              <Card tone="lavender">
                <span className="eyebrow">{t("report.model")}</span>
                <h2>{answer.model_name}</h2>
                <p className="muted">{answer.model_version}</p>
                <p className="muted">{t(skinTypeLineKey(answer.result_source))}</p>
                {/* The server's `safety_notice` is English-only, so it sits here
                 * with the rest of the machine-generated output rather than as
                 * page copy: the translated notice above is what the reader
                 * needs, and this is what the model said. */}
                <p className="faint">{answer.safety_notice}</p>
              </Card>

              <Card>
                <span className="eyebrow">{t("skinType.labelSpace")}</span>
                <p className="muted">{t("skinType.sensitiveExcluded")}</p>
              </Card>
            </section>

            {ranked.length > 0 && (
              <section className="section">
                <h2>{t("skinType.scores")}</h2>
                <p className="muted">{t("skinType.scoresNote")}</p>
                <Card className="stack-tight">
                  {ranked.map(([label, score]) => (
                    <Meter key={label} label={label} value={score} />
                  ))}
                </Card>
              </section>
            )}
          </section>
        )}
      </div>
    </main>
  );
}
