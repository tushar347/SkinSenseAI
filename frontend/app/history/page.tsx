"use client";

import { useState } from "react";
import { apiRequest } from "../../lib/api";
import { useT } from "../../lib/i18n";
import { showsNoModelBadge } from "../../lib/resultSource";
import { useResource } from "../../lib/useResource";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import {
  Badge,
  EmptyState,
  ErrorState,
  Loading,
  MedicalNotice,
} from "../../components/ui";

type Scan = {
  scan_id: string;
  status: string;
  message: string;
  model_version: string;
  mock: boolean;
  /** `mock: false` does not mean a real model answered — see the report page. */
  result_source: "model" | "mock" | "none";
  created_at: string;
};

export default function HistoryPage() {
  const t = useT();
  const [busy, setBusy] = useState("");
  const { data, error, loading, refresh } = useResource(
    () => apiRequest<Scan[]>("/api/v1/skin/scans"),
    [],
  );

  async function remove(scanId: string) {
    // `window.confirm` rather than a modal: a delete needs a confirmation, and a
    // hand-rolled dialog would need focus management, an escape handler and a
    // backdrop before it was usable. The native one has all three.
    if (!window.confirm(t("history.deleteConfirm"))) return;
    setBusy(scanId);
    try {
      await apiRequest(`/api/v1/skin/scans/${scanId}`, { method: "DELETE" });
      refresh();
    } catch (reason) {
      window.alert(reason instanceof Error ? reason.message : t("errors.generic"));
    } finally {
      setBusy("");
    }
  }

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("nav.history")}</p>
      <h1>{t("history.title")}</h1>
      <p className="lede">{t("history.lede")}</p>
      <MedicalNotice />

      <section className="section">
        {loading && <Loading label={t("common.loading")} cards={2} />}
        {error !== null && (
          <ErrorState
            error={error}
            onRetry={refresh}
            title={t("history.loadFailed")}
          />
        )}
        {data && data.length === 0 && (
          <EmptyState
            title={t("history.empty")}
            body={t("history.emptyBody")}
            action={
              <a className="primary" href="/skin-check">
                {t("home.startCheck")}
              </a>
            }
          />
        )}
        {data && data.length > 0 && (
          <div className="history-list">
            {data.map((scan) => (
              <article className="history-item" key={scan.scan_id}>
                <div>
                  <span className="faint">
                    {new Date(scan.created_at).toLocaleDateString()}
                  </span>
                  <h2>{scan.status}</h2>
                  <p className="muted">{scan.message}</p>
                  <div className="row">
                    <Badge>
                      {t("history.model")}: {scan.model_version}
                    </Badge>
                    {scan.mock && <Badge tone="mock">{t("common.sampleData")}</Badge>}
                    {showsNoModelBadge(scan.result_source) && (
                      <Badge tone="warn">{t("report.noModelRan")}</Badge>
                    )}
                  </div>
                </div>
                <div className="row">
                  <a
                    className="secondary btn-small"
                    href={`/skin-report/${scan.scan_id}`}
                  >
                    {t("history.viewReport")}
                  </a>
                  <button
                    className="ghost btn-small"
                    onClick={() => remove(scan.scan_id)}
                    disabled={busy === scan.scan_id}
                  >
                    {busy === scan.scan_id
                      ? t("common.deleting")
                      : t("common.delete")}
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
    </main>
  );
}
