"use client";

import { useEffect, useState } from "react";
import { ApiError, apiRequest, redirectToLogin } from "../../lib/api";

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

function describe(session: Session): string {
  if (!session.user_agent) return "Unknown device";
  // The raw user-agent string is unreadable; pull out the one useful part.
  const browser = /Firefox\/|Edg\/|Chrome\/|Safari\//.exec(session.user_agent)?.[0];
  const system = /\(([^)]+)\)/.exec(session.user_agent)?.[1];
  const name = browser ? browser.replace("/", " ") : "Browser";
  return system ? `${name} · ${system}` : name;
}

function when(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "Unknown";
}

export default function SessionsPage() {
  const [sessions, setSessions] = useState<Session[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    apiRequest<SessionList>("/api/v1/sessions")
      .then((result) => setSessions(result.sessions))
      .catch((reason) => {
        if (reason instanceof ApiError && reason.status === 401) {
          redirectToLogin();
          return;
        }
        setError(
          reason instanceof Error ? reason.message : "Unable to load sessions",
        );
      })
      .finally(() => setLoading(false));
  }, []);

  async function revoke(id: string) {
    setBusy(true);
    setError("");
    try {
      await apiRequest(`/api/v1/sessions/${id}`, { method: "DELETE" });
      setSessions((current) => current.filter((item) => item.id !== id));
      setMessage("That device is signed out.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not sign out.");
    } finally {
      setBusy(false);
    }
  }

  async function revokeAll(keepCurrent: boolean) {
    setBusy(true);
    setError("");
    try {
      const result = await apiRequest<{ revoked: number }>(
        `/api/v1/sessions?keep_current=${keepCurrent}`,
        { method: "DELETE" },
      );
      if (!keepCurrent) {
        // Every session is gone, including this one, so the cookies are dead too.
        redirectToLogin();
        return;
      }
      setSessions((current) => current.filter((item) => item.current));
      setMessage(`Signed out ${result.revoked} other device(s).`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not sign out.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="check shell">
      <a href="/dashboard">Back to dashboard</a>
      <h1>Signed-in devices</h1>
      <p>
        These are the sessions that can access your account right now. Sign out
        anything you do not recognise.
      </p>
      {loading && <p>Loading sessions...</p>}
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      <div className="history-list">
        {sessions.map((session) => (
          <article className="history-item" key={session.id}>
            <div>
              <span>{session.current ? "THIS DEVICE" : "OTHER DEVICE"}</span>
              <h2>{describe(session)}</h2>
              <p>IP: {session.ip_address ?? "Unknown"}</p>
              <p>Last used: {when(session.last_used_at)}</p>
              <p>Expires: {when(session.expires_at)}</p>
            </div>
            {!session.current && (
              <button
                className="secondary"
                onClick={() => revoke(session.id)}
                disabled={busy}
              >
                Sign out
              </button>
            )}
          </article>
        ))}
      </div>
      {!loading && sessions.length === 0 && (
        <p className="notice">No active sessions.</p>
      )}
      {sessions.length > 1 && (
        <div className="actions">
          <button
            className="secondary"
            onClick={() => revokeAll(true)}
            disabled={busy}
          >
            Sign out other devices
          </button>
          <button className="primary" onClick={() => revokeAll(false)} disabled={busy}>
            Sign out everywhere
          </button>
        </div>
      )}
    </main>
  );
}
