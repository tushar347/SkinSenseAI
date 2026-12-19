"use client";

import { useEffect, useState } from "react";
import { ApiError, apiRequest, apiUpload, redirectToLogin } from "../../lib/api";

type Consent = { consent_type: string; granted: boolean };
type ScanResult = { scan_id?: string; message?: string };

export default function SkinCheckPage() {
  const [message, setMessage] = useState("");
  const [consentGranted, setConsentGranted] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    apiRequest<Consent[]>("/api/v1/consents")
      .then((consents) =>
        setConsentGranted(
          Boolean(
            consents.find((item) => item.consent_type === "SCAN_PROCESSING")
              ?.granted,
          ),
        ),
      )
      .catch((reason) => {
        if (reason instanceof ApiError && reason.status === 401) {
          redirectToLogin();
          return;
        }
        setConsentGranted(false);
      });
  }, []);

  async function grantConsent() {
    setBusy(true);
    try {
      await apiRequest("/api/v1/consents/SCAN_PROCESSING", {
        method: "PUT",
        body: JSON.stringify({ granted: true }),
      });
      setConsentGranted(true);
      setMessage("");
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        redirectToLogin();
        return;
      }
      setMessage(reason instanceof Error ? reason.message : "Consent failed");
    } finally {
      setBusy(false);
    }
  }

  async function submit(form: FormData) {
    const image = form.get("image");
    if (!(image instanceof File) || image.size === 0) {
      setMessage("Choose a JPEG, PNG, or WebP image first.");
      return;
    }
    setBusy(true);
    try {
      const body = await apiUpload<ScanResult>("/api/v1/skin/scan", form);
      if (body.scan_id) {
        window.location.href = `/skin-report/${body.scan_id}`;
        return;
      }
      setMessage(body.message ?? "The scan could not be completed.");
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        redirectToLogin();
        return;
      }
      setMessage(
        reason instanceof Error
          ? reason.message
          : "The scan could not be completed.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="check shell">
      <a href="/">Back to SkinSense</a>
      <h1>Guided skin check</h1>
      <p>
        Use a clear, well-lit image. This development flow may return a mock
        result until an evaluated model is configured.
      </p>
      <p className="notice">
        This is an automated screening result, not a medical diagnosis.
      </p>
      {consentGranted === false && (
        <section>
          <p>
            Analysing a skin photo needs your explicit consent. Images are not
            kept unless you also allow image history.
          </p>
          <button className="primary" onClick={grantConsent} disabled={busy}>
            Allow photo analysis
          </button>
        </section>
      )}
      {consentGranted === true && (
        <form action={submit}>
          <label htmlFor="image">Skin image</label>
          <input
            id="image"
            name="image"
            type="file"
            accept="image/jpeg,image/png,image/webp"
            required
          />
          <button className="primary" type="submit" disabled={busy}>
            {busy ? "Reviewing..." : "Review image"}
          </button>
        </form>
      )}
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
    </main>
  );
}
