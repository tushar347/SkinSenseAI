"use client";

import { useState } from "react";
import { ApiError, apiRequest, apiUpload } from "../../lib/api";
import { useT } from "../../lib/i18n";
import { useResource } from "../../lib/useResource";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import {
  Card,
  ErrorState,
  Loading,
  MascotTip,
  MedicalNotice,
} from "../../components/ui";

type Consent = { consent_type: string; granted: boolean };
type ScanResult = { scan_id?: string; message?: string };

const SCAN_CONSENT = "SCAN_PROCESSING";

export default function SkinCheckPage() {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [tone, setTone] = useState<"ok" | "error">("ok");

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
      setMessage("");
      refresh();
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) return;
      setTone("error");
      setMessage(reason instanceof Error ? reason.message : t("scan.consentFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function submit(form: FormData) {
    const image = form.get("image");
    if (!(image instanceof File) || image.size === 0) {
      setTone("error");
      setMessage(t("scan.chooseFirst"));
      return;
    }
    setBusy(true);
    setMessage("");
    try {
      const body = await apiUpload<ScanResult>("/api/v1/skin/scan", form);
      if (body.scan_id) {
        window.location.href = `/skin-report/${body.scan_id}`;
        return;
      }
      setTone("error");
      setMessage(body.message ?? t("scan.failed"));
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) return;
      setTone("error");
      setMessage(reason instanceof Error ? reason.message : t("scan.failed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="shell">
      <WorkspaceNav />
      <div className="check">
        <p className="eyebrow">{t("nav.newCheck")}</p>
        <h1>{t("scan.title")}</h1>
        <p className="lede">{t("scan.lede")}</p>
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
              <label htmlFor="image">{t("scan.imageLabel")}</label>
              <input
                id="image"
                name="image"
                type="file"
                accept="image/jpeg,image/png,image/webp"
                required
              />
              <p className="field-hint">{t("scan.imageHint")}</p>
            </div>
            <button className="primary" type="submit" disabled={busy}>
              {busy ? t("scan.submitting") : t("scan.submitButton")}
            </button>
          </form>
        )}

        {message && (
          <p
            role="status"
            className={`notice ${tone === "error" ? "notice-error" : "notice-ok"}`}
          >
            {message}
          </p>
        )}

        <div className="section">
          <MascotTip>{t("onboarding.consentBody")}</MascotTip>
        </div>
      </div>
    </main>
  );
}
