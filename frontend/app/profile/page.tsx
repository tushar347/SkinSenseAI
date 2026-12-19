"use client";

import { useEffect, useState, type FormEvent } from "react";
import { ApiError, apiRequest } from "../../lib/api";
import { useT } from "../../lib/i18n";
import { useResource } from "../../lib/useResource";
import { useUser } from "../../lib/user";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import { Card, ErrorState, Loading } from "../../components/ui";

type SkinProfile = {
  skin_type_self_reported: string | null;
  primary_concerns: string[];
  sensitivity_self_reported: string | null;
  routine_preference: string | null;
  budget_range: string | null;
  notes: string | null;
};

type Profile = { id: string; user_id: string; display_name: string | null };
type Consent = { id: string; consent_type: string; granted: boolean };

const CONSENT_KEYS = {
  SCAN_PROCESSING: "profile.consentScan",
  IMAGE_HISTORY_STORAGE: "profile.consentHistory",
  RESEARCH_TRAINING: "profile.consentResearch",
} as const;

const SKIN_TYPES = ["OILY", "DRY", "COMBINATION", "NORMAL", "SENSITIVE"];
const SENSITIVITY = ["LOW", "MEDIUM", "HIGH"];
const PREFERENCE = ["MINIMAL", "BALANCED", "COMPLETE"];
const BUDGET = ["UNDER_1500", "1500_TO_4000", "ABOVE_4000", "ANY"];

export default function ProfilePage() {
  const t = useT();
  const { me } = useUser();
  const [message, setMessage] = useState("");
  const [tone, setTone] = useState<"ok" | "error">("ok");
  const [busy, setBusy] = useState(false);
  const [skin, setSkin] = useState<SkinProfile | null>(null);

  const { data, error, loading, refresh } = useResource(async () => {
    const [skinProfile, consents, profile] = await Promise.all([
      apiRequest<SkinProfile>("/api/v1/skin/profile"),
      apiRequest<Consent[]>("/api/v1/consents"),
      apiRequest<Profile>("/api/v1/profile"),
    ]);
    return { skinProfile, consents, profile };
  }, []);

  useEffect(() => {
    if (data) setSkin(data.skinProfile);
  }, [data]);

  function report(reason: unknown, fallback: string) {
    setTone(reason instanceof Error ? "error" : "ok");
    setMessage(reason instanceof Error ? reason.message : fallback);
  }

  async function saveSkin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    try {
      const updated = await apiRequest<SkinProfile>("/api/v1/skin/profile", {
        method: "PUT",
        body: JSON.stringify({
          skin_type_self_reported: form.get("skin_type") || null,
          primary_concerns: String(form.get("concerns") ?? "")
            .split(",")
            .map((item) => item.trim())
            .filter(Boolean),
          sensitivity_self_reported: form.get("sensitivity") || null,
          routine_preference: form.get("preference") || null,
          budget_range: form.get("budget") || null,
          notes: form.get("notes") || null,
        }),
      });
      setSkin(updated);
      report(null, t("profile.saved"));
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) return;
      report(reason, t("profile.saveFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function saveDisplayName(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    try {
      await apiRequest<Profile>("/api/v1/profile", {
        method: "PATCH",
        body: JSON.stringify({ display_name: form.get("display_name") || null }),
      });
      report(null, t("profile.saved"));
      refresh();
    } catch (reason) {
      report(reason, t("profile.saveFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function setConsent(type: string, granted: boolean) {
    setBusy(true);
    try {
      await apiRequest(`/api/v1/consents/${type}`, {
        method: "PUT",
        body: JSON.stringify({ granted }),
      });
      report(null, t("profile.consentUpdated"));
      refresh();
    } catch (reason) {
      report(reason, t("errors.generic"));
    } finally {
      setBusy(false);
    }
  }

  async function exportData() {
    setBusy(true);
    try {
      const payload = await apiRequest<unknown>("/api/v1/account/export");
      // A download rather than a new tab: the export is the user's own data and
      // the point is that they leave with a copy of it.
      const blob = new Blob([JSON.stringify(payload, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `skinsense-export-${new Date().toISOString().slice(0, 10)}.json`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (reason) {
      report(reason, t("errors.generic"));
    } finally {
      setBusy(false);
    }
  }

  async function deleteAccount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!window.confirm(t("profile.deleteConfirm"))) return;
    const form = new FormData(event.currentTarget);
    setBusy(true);
    try {
      await apiRequest("/api/v1/account", {
        method: "DELETE",
        body: JSON.stringify({ password: form.get("password") }),
      });
      window.location.href = "/";
    } catch (reason) {
      report(reason, t("profile.deleteFailed"));
      setBusy(false);
    }
  }

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("nav.profile")}</p>
      <h1>{t("profile.title")}</h1>
      <p className="lede">{t("profile.lede")}</p>

      {loading && <Loading label={t("profile.loadingProfile")} />}
      {error !== null && <ErrorState error={error} onRetry={refresh} />}

      {message && (
        <p
          role="status"
          className={`notice ${tone === "error" ? "notice-error" : "notice-ok"}`}
        >
          {message}
        </p>
      )}

      {skin && (
        <form onSubmit={saveSkin} className="form-wide section">
          <div className="field">
            <label htmlFor="skin_type">{t("profile.skinType")}</label>
            <select
              id="skin_type"
              name="skin_type"
              defaultValue={skin.skin_type_self_reported ?? ""}
            >
              <option value="">{t("common.none")}</option>
              {SKIN_TYPES.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="concerns">{t("profile.concerns")}</label>
            <input
              id="concerns"
              name="concerns"
              defaultValue={skin.primary_concerns.join(", ")}
            />
          </div>

          <div className="field">
            <label htmlFor="sensitivity">{t("profile.sensitivity")}</label>
            <select
              id="sensitivity"
              name="sensitivity"
              defaultValue={skin.sensitivity_self_reported ?? ""}
            >
              <option value="">{t("common.none")}</option>
              {SENSITIVITY.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="preference">{t("profile.preference")}</label>
            <select
              id="preference"
              name="preference"
              defaultValue={skin.routine_preference ?? ""}
            >
              <option value="">{t("common.none")}</option>
              {PREFERENCE.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="budget">{t("profile.budget")}</label>
            <select
              id="budget"
              name="budget"
              defaultValue={skin.budget_range ?? ""}
            >
              <option value="">{t("common.none")}</option>
              {BUDGET.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="notes">{t("profile.notes")}</label>
            <textarea id="notes" name="notes" defaultValue={skin.notes ?? ""} />
          </div>

          <button className="primary" type="submit" disabled={busy}>
            {busy ? t("common.saving") : t("profile.saveProfile")}
          </button>
        </form>
      )}

      {data && (
        <section className="section">
          <h2>{t("profile.accountSection")}</h2>
          <Card>
            <form onSubmit={saveDisplayName}>
              <div className="field">
                <label htmlFor="display_name">{t("profile.displayName")}</label>
                <input
                  id="display_name"
                  name="display_name"
                  maxLength={120}
                  defaultValue={data.profile.display_name ?? ""}
                />
                <p className="field-hint">{t("profile.displayNameHelp")}</p>
              </div>
              <button className="primary" type="submit" disabled={busy}>
                {busy ? t("common.saving") : t("common.save")}
              </button>
            </form>
            <div className="field section">
              <span className="faint">{t("profile.email")}</span>
              <span>{me?.email ?? t("common.loading")}</span>
              <p className="field-hint">{t("profile.emailHelp")}</p>
            </div>
          </Card>
        </section>
      )}

      {data && (
        <section className="section">
          <h2>{t("profile.consentsSection")}</h2>
          <p className="muted">{t("profile.consentsLede")}</p>
          <div className="grid">
            {data.consents.map((consent) => (
              <Card key={consent.id}>
                <div className="row-between">
                  <div>
                    <h3>
                      {t(
                        CONSENT_KEYS[
                          consent.consent_type as keyof typeof CONSENT_KEYS
                        ] ?? "profile.consentScan",
                      )}
                    </h3>
                    <span className="faint">{consent.consent_type}</span>
                  </div>
                  <button
                    className={consent.granted ? "secondary" : "primary"}
                    onClick={() =>
                      setConsent(consent.consent_type, !consent.granted)
                    }
                    disabled={busy}
                  >
                    {consent.granted
                      ? t("profile.withdraw")
                      : t("profile.grant")}
                  </button>
                </div>
              </Card>
            ))}
          </div>
        </section>
      )}

      <section className="section">
        <h2>{t("profile.privacySection")}</h2>
        <Card tone="lavender">
          <p>{t("profile.exportLede")}</p>
          <button className="secondary" onClick={exportData} disabled={busy}>
            {busy ? t("profile.exporting") : t("profile.exportData")}
          </button>
        </Card>

        <Card tone="blush" className="section">
          <h3>{t("profile.deleteAccount")}</h3>
          <p>{t("profile.deleteLede")}</p>
          <form onSubmit={deleteAccount}>
            <div className="field">
              <label htmlFor="delete-password">
                {t("profile.deletePassword")}
              </label>
              <input
                id="delete-password"
                name="password"
                type="password"
                autoComplete="current-password"
                required
              />
            </div>
            <button className="danger" type="submit" disabled={busy}>
              {busy ? t("profile.deleting") : t("profile.deleteButton")}
            </button>
          </form>
        </Card>
      </section>
    </main>
  );
}
