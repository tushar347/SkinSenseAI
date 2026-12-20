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
 * `ocr_status` is one of `OCR_OK`, `OCR_MOCK`, `OCR_UNAVAILABLE` and
 * `OCR_FAILED`. The last three all produce no text, and the page must show a
 * different sentence for each: a mock result is a development stand-in, an
 * unavailable reader is an install problem, and a failed read means the reader
 * is installed and this photo did not work. Showing "no text was found" for all
 * three would make an operator look at the wrong thing.
 *
 * Every ingredient token read from the label appears in `ingredients`, matched
 * or not. An unmatched token is shown as unmatched rather than hidden, because a
 * shortened list is a different product.
 */
type IngredientCandidate = {
  raw: string;
  name: string;
  matched: boolean;
  matched_name: string | null;
};

type IngredientFacts = {
  name: string;
  known: boolean;
  reviewed: boolean;
  function: string | null;
  irritancy: string;
  comedogenicity: string;
  pregnancy_flag: string;
  sensitivity_flag: string;
  source: string | null;
  confidence: string;
  notes: string[];
};

type InspectResult = {
  barcode: string | null;
  ocr_provider: string;
  ocr_status: string;
  is_mock: boolean;
  ocr_error: string | null;
  text: string;
  ingredients: IngredientCandidate[];
  ingredient_names: string[];
  unmatched_count: number;
  complete: boolean;
  may_contain: string[];
  facts: IngredientFacts[];
  notes: string[];
  status_message: string;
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
  const mocked = result?.is_mock === true;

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

          <p className={unavailable || mocked ? "notice notice-warn" : "muted"}>
            {result.status_message}
          </p>

          {unavailable ? (
            <p className="notice notice-warn">{t("scanner.ocrUnavailable")}</p>
          ) : (
            <>
              <Card className="stack-tight">
                <Field label={t("scanner.barcode")}>
                  {result.barcode ?? t("common.none")}
                </Field>
                <Field label={t("scanner.ocrProvider")}>
                  {result.ocr_provider}
                </Field>
                <p className="muted">{result.message}</p>
              </Card>

              {result.ingredients.length > 0 && (
                <Card className="stack-tight section">
                  <h3>{t("scanner.ingredients")}</h3>
                  {!result.complete && (
                    <p className="notice notice-warn">
                      {t("scanner.incompleteList", {
                        count: result.unmatched_count,
                      })}
                    </p>
                  )}
                  <ul className="plain-list">
                    {result.ingredients.map((item, index) => (
                      <li key={`${item.raw}-${index}`}>
                        {item.matched ? (item.matched_name ?? item.name) : item.name}
                        {!item.matched && (
                          <span className="muted">
                            {" "}
                            — {t("scanner.unmatched")}
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                </Card>
              )}

              {result.facts.length > 0 && (
                <Card tone="quiet" className="stack-tight section">
                  <h3>{t("scanner.knowledgeBase")}</h3>
                  <p className="muted">{t("scanner.knowledgeBaseHint")}</p>
                  <ul className="plain-list">
                    {result.facts.map((fact) => (
                      <li key={fact.name}>
                        <strong>{fact.name}</strong>
                        {!fact.reviewed && (
                          <span className="muted">
                            {" "}
                            — {t("scanner.unreviewed")}
                          </span>
                        )}
                        {fact.reviewed && fact.source && (
                          <span className="muted">
                            {" "}
                            — {t("scanner.source")}: {fact.source} (
                            {fact.confidence})
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                </Card>
              )}

              {result.may_contain.length > 0 && (
                <Card tone="quiet" className="stack-tight section">
                  <h3>{t("scanner.mayContain")}</h3>
                  <p className="muted">{t("scanner.mayContainHint")}</p>
                  <ul className="plain-list">
                    {result.may_contain.map((line, index) => (
                      <li key={`${line}-${index}`}>{line}</li>
                    ))}
                  </ul>
                </Card>
              )}

              {result.notes.length > 0 && (
                <ul className="plain-list muted section">
                  {result.notes.map((note, index) => (
                    <li key={`${note}-${index}`}>{note}</li>
                  ))}
                </ul>
              )}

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
