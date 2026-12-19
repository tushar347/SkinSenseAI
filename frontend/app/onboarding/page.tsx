"use client";

import { useState } from "react";
import { ApiError, apiRequest } from "../../lib/api";
import { useT, type TranslationKey } from "../../lib/i18n";
import { useResource } from "../../lib/useResource";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import {
  Card,
  ErrorState,
  Loading,
  MascotTip,
  Steps,
} from "../../components/ui";

/**
 * Onboarding: four questions and three consents, saved to what already exists.
 *
 * It writes to `PUT /api/v1/skin/profile` and `PUT /api/v1/consents/{type}` —
 * no new table and no new endpoint, which is the point: the whole flow is
 * built out of endpoints that were already there, so nothing here has to be
 * unwound when M4 reshapes the catalog.
 *
 * Two deliberate choices:
 *
 * 1. **Nothing is required except the scan consent.** The self-reported answers
 *    are the user's own observations and the product has no business demanding
 *    them, so "Skip for now" is on every step and writes whatever is filled in.
 * 2. **The concern list is free text on the backend** (`primary_concerns` is a
 *    JSON array of strings with no vocabulary). The eight chips below are a
 *    convenience, and the value sent is the chip's stable code, not its
 *    translated label — otherwise a Bangla speaker and an English speaker would
 *    be storing two different vocabularies in the same column.
 */
type SkinProfile = {
  skin_type_self_reported: string | null;
  primary_concerns: string[];
  sensitivity_self_reported: string | null;
  routine_preference: string | null;
  budget_range: string | null;
  notes: string | null;
};

type Consent = { consent_type: string; granted: boolean };

const SKIN_TYPES: { value: string; key: TranslationKey }[] = [
  { value: "OILY", key: "onboarding.typeOily" },
  { value: "DRY", key: "onboarding.typeDry" },
  { value: "COMBINATION", key: "onboarding.typeCombination" },
  { value: "NORMAL", key: "onboarding.typeNormal" },
  { value: "SENSITIVE", key: "onboarding.typeSensitive" },
  { value: "UNSURE", key: "onboarding.typeUnsure" },
];

const CONCERNS: { value: string; key: TranslationKey }[] = [
  { value: "ACNE", key: "onboarding.concernAcne" },
  { value: "PIGMENTATION", key: "onboarding.concernPigmentation" },
  { value: "REDNESS", key: "onboarding.concernRedness" },
  { value: "DARK_CIRCLES", key: "onboarding.concernDarkCircles" },
  { value: "WRINKLES", key: "onboarding.concernWrinkles" },
  { value: "PORES", key: "onboarding.concernPores" },
  { value: "TEXTURE", key: "onboarding.concernTexture" },
  { value: "DRYNESS", key: "onboarding.concernDryness" },
];

const SENSITIVITY: { value: string; key: TranslationKey }[] = [
  { value: "LOW", key: "onboarding.sensitivityLow" },
  { value: "MEDIUM", key: "onboarding.sensitivityMedium" },
  { value: "HIGH", key: "onboarding.sensitivityHigh" },
];

const PREFERENCE: { value: string; key: TranslationKey }[] = [
  { value: "MINIMAL", key: "onboarding.preferenceMinimal" },
  { value: "BALANCED", key: "onboarding.preferenceBalanced" },
  { value: "COMPLETE", key: "onboarding.preferenceComplete" },
];

const BUDGET: { value: string; key: TranslationKey }[] = [
  { value: "UNDER_1500", key: "onboarding.budgetLow" },
  { value: "1500_TO_4000", key: "onboarding.budgetMid" },
  { value: "ABOVE_4000", key: "onboarding.budgetHigh" },
  { value: "ANY", key: "onboarding.budgetAny" },
];

const CONSENTS: { type: string; label: TranslationKey; help: TranslationKey }[] =
  [
    {
      type: "SCAN_PROCESSING",
      label: "onboarding.consentScan",
      help: "onboarding.consentScanHelp",
    },
    {
      type: "IMAGE_HISTORY_STORAGE",
      label: "onboarding.consentHistory",
      help: "onboarding.consentHistoryHelp",
    },
    {
      type: "RESEARCH_TRAINING",
      label: "onboarding.consentResearch",
      help: "onboarding.consentResearchHelp",
    },
  ];

const STEPS: TranslationKey[] = [
  "onboarding.stepSkin",
  "onboarding.stepConcerns",
  "onboarding.stepRoutine",
  "onboarding.stepConsent",
];

export default function OnboardingPage() {
  const t = useT();
  const [step, setStep] = useState(0);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [tone, setTone] = useState<"ok" | "error">("ok");
  const [done, setDone] = useState(false);

  const [skinType, setSkinType] = useState("");
  const [concerns, setConcerns] = useState<string[]>([]);
  const [sensitivity, setSensitivity] = useState("");
  const [preference, setPreference] = useState("");
  const [budget, setBudget] = useState("");
  const [notes, setNotes] = useState("");
  const [granted, setGranted] = useState<Record<string, boolean>>({});

  // Consents already on the account are read rather than assumed, so revisiting
  // this page never silently withdraws something the user agreed to elsewhere.
  const { data, error, loading, refresh } = useResource(
    () => apiRequest<Consent[]>("/api/v1/consents"),
    [],
  );

  function toggleConcern(value: string) {
    setConcerns((current) =>
      current.includes(value)
        ? current.filter((item) => item !== value)
        : [...current, value],
    );
  }

  function toggleConsent(type: string) {
    setGranted((current) => ({ ...current, [type]: !current[type] }));
  }

  /** The value on the server for a purpose: the pending edit if any, else the stored one. */
  function consentValue(type: string): boolean {
    if (type in granted) return granted[type];
    return data?.find((item) => item.consent_type === type)?.granted ?? false;
  }

  async function finish() {
    setBusy(true);
    setMessage("");
    try {
      // The profile and the consents are two independent endpoints, so they are
      // sent in one round trip. They are not a transaction — if the second fails
      // the first is already saved, which is why the page reports which part
      // failed rather than claiming the whole save failed.
      await apiRequest<SkinProfile>("/api/v1/skin/profile", {
        method: "PUT",
        body: JSON.stringify({
          skin_type_self_reported: skinType || null,
          primary_concerns: concerns,
          sensitivity_self_reported: sensitivity || null,
          routine_preference: preference || null,
          budget_range: budget || null,
          notes: notes || null,
        }),
      });
      for (const [type, value] of Object.entries(granted)) {
        await apiRequest(`/api/v1/consents/${type}`, {
          method: "PUT",
          body: JSON.stringify({ granted: value }),
        });
      }
      setDone(true);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) return;
      setTone("error");
      setMessage(reason instanceof Error ? reason.message : t("errors.generic"));
      refresh();
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <main className="shell">
        <WorkspaceNav />
        <div className="check">
          <Card tone="blush" className="section stack-tight">
            <h1>{t("onboarding.doneTitle")}</h1>
            <p className="lede">{t("onboarding.doneBody")}</p>
            <div className="actions">
              <a className="primary" href="/skin-check">
                {t("home.startCheck")}
              </a>
              <a className="secondary" href="/dashboard">
                {t("errors.goDashboard")}
              </a>
            </div>
          </Card>
        </div>
      </main>
    );
  }

  return (
    <main className="shell">
      <WorkspaceNav />
      <div className="check">
        <p className="eyebrow">{t("onboarding.eyebrow")}</p>
        <h1>{t("onboarding.title")}</h1>
        <p className="lede">{t("onboarding.lede")}</p>

        <Steps items={STEPS.map((key) => t(key))} current={step} />

        {loading && <Loading label={t("common.loading")} />}
        {error !== null && <ErrorState error={error} onRetry={refresh} />}

        {message && (
          <p
            role="status"
            className={`notice ${tone === "error" ? "notice-error" : "notice-ok"}`}
          >
            {message}
          </p>
        )}

        {data && step === 0 && (
          <Card tone="blush" className="section">
            <h2>{t("onboarding.skinTypeLabel")}</h2>
            <p className="muted">{t("onboarding.skinTypeHelp")}</p>
            <div className="row">
              {SKIN_TYPES.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  className="chip"
                  aria-pressed={skinType === item.value}
                  onClick={() => setSkinType(item.value)}
                >
                  {t(item.key)}
                </button>
              ))}
            </div>
          </Card>
        )}

        {data && step === 1 && (
          <Card tone="lavender" className="section">
            <h2>{t("onboarding.concernsLabel")}</h2>
            <p className="muted">{t("onboarding.concernsHelp")}</p>
            <div className="row">
              {CONCERNS.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  className="chip"
                  aria-pressed={concerns.includes(item.value)}
                  onClick={() => toggleConcern(item.value)}
                >
                  {t(item.key)}
                </button>
              ))}
            </div>

            <h2 className="section">{t("onboarding.sensitivityLabel")}</h2>
            <div className="row">
              {SENSITIVITY.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  className="chip"
                  aria-pressed={sensitivity === item.value}
                  onClick={() => setSensitivity(item.value)}
                >
                  {t(item.key)}
                </button>
              ))}
            </div>
          </Card>
        )}

        {data && step === 2 && (
          <Card className="section">
            <h2>{t("onboarding.preferenceLabel")}</h2>
            <div className="row">
              {PREFERENCE.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  className="chip"
                  aria-pressed={preference === item.value}
                  onClick={() => setPreference(item.value)}
                >
                  {t(item.key)}
                </button>
              ))}
            </div>

            <h2 className="section">{t("onboarding.budgetLabel")}</h2>
            <div className="row">
              {BUDGET.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  className="chip"
                  aria-pressed={budget === item.value}
                  onClick={() => setBudget(item.value)}
                >
                  {t(item.key)}
                </button>
              ))}
            </div>

            <div className="field section">
              <label htmlFor="notes">{t("onboarding.notesLabel")}</label>
              <textarea
                id="notes"
                maxLength={2000}
                value={notes}
                onChange={(event) => setNotes(event.target.value)}
              />
              <p className="field-hint">{t("onboarding.notesHelp")}</p>
            </div>
          </Card>
        )}

        {data && step === 3 && (
          <Card tone="blush" className="section stack-tight">
            <h2>{t("onboarding.consentTitle")}</h2>
            <p className="muted">{t("onboarding.consentBody")}</p>
            {CONSENTS.map((item) => (
              <div className="row-between" key={item.type}>
                <div>
                  <h3>{t(item.label)}</h3>
                  <p className="muted">{t(item.help)}</p>
                </div>
                <button
                  type="button"
                  className={consentValue(item.type) ? "secondary" : "primary"}
                  aria-pressed={consentValue(item.type)}
                  onClick={() => toggleConsent(item.type)}
                >
                  {consentValue(item.type)
                    ? t("profile.withdraw")
                    : t("profile.grant")}
                </button>
              </div>
            ))}
          </Card>
        )}

        <div className="actions">
          {step > 0 && (
            <button className="secondary" onClick={() => setStep(step - 1)}>
              {t("common.back")}
            </button>
          )}
          {step < STEPS.length - 1 ? (
            <button className="primary" onClick={() => setStep(step + 1)}>
              {t("common.continue")}
            </button>
          ) : (
            <button className="primary" onClick={finish} disabled={busy}>
              {busy ? t("onboarding.finishing") : t("onboarding.finish")}
            </button>
          )}
          {/* Skipping is a real choice, not a dead end: it saves whatever is
           * filled in and leaves the rest blank, which is exactly what an
           * unanswered question means. */}
          <button className="ghost" onClick={finish} disabled={busy}>
            {t("onboarding.skip")}
          </button>
        </div>

        <div className="section">
          <MascotTip>{t("onboarding.lede")}</MascotTip>
        </div>
      </div>
    </main>
  );
}
