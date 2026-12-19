"use client";

import { useState, type FormEvent } from "react";
import { ApiError, apiUpload } from "../../lib/api";
import { useT } from "../../lib/i18n";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import {
  Card,
  Field,
  Loading,
  MascotTip,
  MockBadge,
} from "../../components/ui";

/**
 * What `/api/v1/scanner/inspect` answers with.
 *
 * `ocr_provider` is echoed back so the page can name the reader that produced
 * the text instead of implying a model looked at the picture. When the reader is
 * missing the server returns `OCR_UNAVAILABLE` as the provider and the status,
 * and the page says so rather than showing an empty result that reads like a
 * failed analysis.
 */
type InspectResult = {
  barcode: string | null;
  ocr_provider: string;
  ocr_status: string;
  text: string | null;
  candidate: {
    raw_text: string | null;
    barcode: string | null;
    candidate_name: string | null;
  };
  message: string;
};

export default function ScannerPage() {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<InspectResult | null>(null);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    setResult(null);
    try {
      setResult(await apiUpload<InspectResult>("/api/v1/scanner/inspect", form));
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) return;
      setError(reason instanceof Error ? reason.message : t("scanner.failed"));
    } finally {
      setBusy(false);
    }
  }

  const unavailable = result?.ocr_status === "OCR_UNAVAILABLE";

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("nav.scanner")}</p>
      <h1>{t("scanner.title")}</h1>
      <p className="lede">{t("scanner.lede")}</p>

      <Card tone="blush" className="section">
        <form onSubmit={submit}>
          <div className="field">
            <label htmlFor="image">{t("scanner.imageLabel")}</label>
            <input
              id="image"
              name="image"
              type="file"
              accept="image/jpeg,image/png,image/webp"
              required
            />
          </div>
          <button className="primary" type="submit" disabled={busy}>
            {busy ? t("scanner.inspecting") : t("scanner.inspect")}
          </button>
        </form>
      </Card>

      {busy && (
        <div className="section">
          <Loading label={t("scanner.inspecting")} />
        </div>
      )}

      {error && (
        <p role="alert" className="notice notice-error section">
          {error}
        </p>
      )}

      {result && (
        <section className="section">
          <div className="row-between">
            <h2>{t("scanner.resultTitle")}</h2>
            {/* The reader is a local OCR engine, not a model, and the badge says
             * which one ran so the result is never mistaken for an analysis. */}
            <MockBadge />
          </div>

          {unavailable ? (
            <p className="notice notice-warn">{t("scanner.ocrUnavailable")}</p>
          ) : (
            <>
              <Card className="stack-tight">
                <h3>{t("scanner.candidate")}</h3>
                <Field label={t("scanner.candidate")}>
                  {result.candidate.candidate_name ?? t("scanner.noText")}
                </Field>
                <Field label={t("scanner.barcode")}>
                  {result.barcode ?? t("common.none")}
                </Field>
                <Field label={t("scanner.ocrProvider")}>
                  {result.ocr_provider}
                </Field>
                <p className="muted">{result.message}</p>
              </Card>

              <Card tone="quiet" className="stack-tight section">
                <h3>{t("scanner.detectedText")}</h3>
                <p className="muted">{result.text || t("scanner.noText")}</p>
              </Card>
            </>
          )}

          <div className="section">
            <MascotTip>{t("scanner.confirmHint")}</MascotTip>
          </div>
        </section>
      )}
    </main>
  );
}
