"use client";

import { useState } from "react";
import { apiRequest, redirectToLogin } from "../../lib/api";
import { useT } from "../../lib/i18n";
import { useResource } from "../../lib/useResource";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  Loading,
  MascotTip,
} from "../../components/ui";

type Session = {
  id: string;
  user_agent: string | null;
  ip_address: string | null;
  created_at: string | null;
  last_used_at: string | null;
  expires_at: string | null;
  current: boolean;
};

type SessionList = { sessions: Session[]; max_active_sessions: number };

/**
 * The raw user-agent string is unreadable; pull out the one useful part.
 *
 * The fallback is passed in rather than hard-coded, because "Unknown device" is
 * a translated string and this function is not a component.
 */
function describe(session: Session, fallback: string): string {
  if (!session.user_agent) return fallback;
  const browser = /Firefox\/|Edg\/|Chrome\/|Safari\//.exec(session.user_agent)?.[0];
  const system = /\(([^)]+)\)/.exec(session.user_agent)?.[1];
  const name = browser ? browser.replace("/", " ") : "Browser";
  return system ? `${name} · ${system}` : name;
}

export default function SessionsPage() {
  const t = useT();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const { data, error: loadError, loading, refresh } = useResource(
    () => apiRequest<SessionList>("/api/v1/sessions"),
    [],
  );
  const sessions = data?.sessions ?? [];

  async function revoke(id: string) {
    setBusy(true);
    setError("");
    try {
      await apiRequest(`/api/v1/sessions/${id}`, { method: "DELETE" });
      setMessage(t("sessions.revoked"));
      refresh();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("sessions.failed"));
    } finally {
      setBusy(false);
    }
  }

  async function revokeAll(keepCurrent: boolean) {
    if (!keepCurrent && !window.confirm(t("sessions.revokeAllConfirm"))) return;
    setBusy(true);
    setError("");
    try {
      const result = await apiRequest<{ revoked: number }>(
        `/api/v1/sessions?keep_current=${keepCurrent}`,
        { method: "DELETE" },
      );
      if (!keepCurrent) {
        // Every session is gone, including this one. The server has already sent
        // the cookie-deletion headers — the access cookie is httpOnly, so nothing
        // on this page could delete it — and this only navigates away from a page
        // whose data is no longer reachable.
        redirectToLogin();
        return;
      }
      setMessage(t("sessions.revokeOthersDone", { count: result.revoked }));
      refresh();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("sessions.failed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("nav.sessions")}</p>
      <h1>{t("sessions.title")}</h1>
      <p className="lede">{t("sessions.lede")}</p>

      {loading && <Loading label={t("common.loading")} cards={2} />}
      {loadError !== null && (
        <ErrorState
          error={loadError}
          onRetry={refresh}
          title={t("sessions.loadFailed")}
        />
      )}

      {error && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
      {message && (
        <p role="status" className="notice notice-ok">
          {message}
        </p>
      )}

      {data && sessions.length === 0 && (
        <EmptyState
          title={t("sessions.emptyTitle")}
          body={t("sessions.emptyBody")}
        />
      )}

      {sessions.length > 0 && (
        <div className="history-list section">
          {sessions.map((session) => (
            <Card key={session.id}>
              <div className="row-between">
                <Badge tone={session.current ? "ok" : "default"}>
                  {session.current
                    ? t("sessions.thisDevice")
                    : t("sessions.otherDevice")}
                </Badge>
                <span className="faint">
                  {session.ip_address ?? t("sessions.unknownIp")}
                </span>
              </div>
              <h2>{describe(session, t("sessions.unknownDevice"))}</h2>
              <p className="muted">
                {t("sessions.lastUsed")}:{" "}
                {session.last_used_at
                  ? new Date(session.last_used_at).toLocaleString()
                  : t("common.unknown")}
              </p>
              <p className="muted">
                {t("sessions.created")}:{" "}
                {session.created_at
                  ? new Date(session.created_at).toLocaleString()
                  : t("common.unknown")}
              </p>
              <p className="muted">
                {t("sessions.expires")}:{" "}
                {session.expires_at
                  ? new Date(session.expires_at).toLocaleString()
                  : t("common.unknown")}
              </p>
              {!session.current && (
                <button
                  className="secondary btn-small"
                  onClick={() => revoke(session.id)}
                  disabled={busy}
                >
                  {busy ? t("sessions.revoking") : t("sessions.revoke")}
                </button>
              )}
            </Card>
          ))}
        </div>
      )}

      {sessions.length > 1 && (
        <div className="actions">
          <button
            className="secondary"
            onClick={() => revokeAll(true)}
            disabled={busy}
          >
            {t("sessions.revokeOthers")}
          </button>
          <button className="danger" onClick={() => revokeAll(false)} disabled={busy}>
            {t("sessions.revokeAll")}
          </button>
        </div>
      )}

      <div className="section">
        <MascotTip>{t("sessions.ipNote")}</MascotTip>
      </div>
    </main>
  );
}
