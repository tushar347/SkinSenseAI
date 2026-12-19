"use client";

import { apiRequest } from "../../lib/api";
import { useT } from "../../lib/i18n";
import { useResource } from "../../lib/useResource";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  Loading,
} from "../../components/ui";

type Notification = {
  id: string;
  notification_type: string;
  title: string;
  body: string;
  read_at: string | null;
  created_at: string;
};

export default function NotificationsPage() {
  const t = useT();
  const { data, error, loading, refresh } = useResource(
    () => apiRequest<Notification[]>("/api/v1/notifications"),
    [],
  );

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("nav.notifications")}</p>
      <h1>{t("notifications.title")}</h1>
      <p className="lede">{t("notifications.lede")}</p>

      <section className="section">
        {loading && <Loading label={t("common.loading")} cards={2} />}
        {error !== null && (
          <ErrorState
            error={error}
            onRetry={refresh}
            title={t("notifications.loadFailed")}
          />
        )}
        {data && data.length === 0 && (
          <EmptyState
            title={t("notifications.emptyTitle")}
            body={t("notifications.emptyBody")}
          />
        )}
        {data && data.length > 0 && (
          <div className="history-list">
            {data.map((item) => (
              <Card key={item.id}>
                <div className="row-between">
                  <h2>{item.title}</h2>
                  <div className="row">
                    <Badge>{item.notification_type}</Badge>
                    {item.read_at === null && (
                      <Badge tone="warn">{t("notifications.unread")}</Badge>
                    )}
                  </div>
                </div>
                <p className="muted">{item.body}</p>
                <span className="faint">
                  {new Date(item.created_at).toLocaleString()}
                </span>
              </Card>
            ))}
          </div>
        )}
      </section>
    </main>
  );
}
