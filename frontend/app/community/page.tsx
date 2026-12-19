"use client";

import { useState, type FormEvent } from "react";
import { ApiError, apiRequest } from "../../lib/api";
import { useT, type TranslationKey } from "../../lib/i18n";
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

type Post = {
  id: string;
  title: string;
  body: string;
  category: string;
  content_type: string;
  created_at: string;
};

const CATEGORIES: { value: string; key: TranslationKey }[] = [
  { value: "QUESTIONS", key: "community.categoryQuestions" },
  { value: "ROUTINES", key: "community.categoryRoutines" },
  { value: "PRODUCTS", key: "community.categoryProducts" },
  { value: "GENERAL", key: "community.categoryGeneral" },
];

const REPORT_REASONS: { value: string; key: TranslationKey }[] = [
  { value: "SPAM", key: "community.reportSpam" },
  { value: "UNSAFE_ADVICE", key: "community.reportUnsafe" },
  { value: "HARASSMENT", key: "community.reportHarassment" },
  { value: "OTHER", key: "community.reportOther" },
];

export default function CommunityPage() {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [tone, setTone] = useState<"ok" | "error">("ok");
  const [reporting, setReporting] = useState<string | null>(null);

  const { data, error, loading, refresh } = useResource(
    () => apiRequest<Post[]>("/api/v1/community/posts"),
    [],
  );

  async function publish(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setMessage("");
    try {
      await apiRequest("/api/v1/community/posts", {
        method: "POST",
        body: JSON.stringify({
          title: form.get("title"),
          body: form.get("body"),
          category: form.get("category"),
        }),
      });
      event.currentTarget.reset();
      setTone("ok");
      setMessage(t("community.published"));
      refresh();
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) return;
      setTone("error");
      setMessage(
        reason instanceof Error ? reason.message : t("community.publishFailed"),
      );
    } finally {
      setBusy(false);
    }
  }

  async function report(postId: string, reason: string) {
    setBusy(true);
    try {
      await apiRequest(`/api/v1/community/posts/${postId}/reports`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      });
      setTone("ok");
      setMessage(t("community.reportSubmitted"));
      setReporting(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return;
      setTone("error");
      setMessage(
        err instanceof Error ? err.message : t("community.reportFailed"),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("community.eyebrow")}</p>
      <h1>{t("community.title")}</h1>
      <p className="lede">{t("community.lede")}</p>
      <p className="notice notice-warn">{t("community.noSkinData")}</p>

      {message && (
        <p
          role="status"
          className={`notice ${tone === "error" ? "notice-error" : "notice-ok"}`}
        >
          {message}
        </p>
      )}

      <Card tone="blush" className="section">
        <h2>{t("community.newPost")}</h2>
        <form onSubmit={publish}>
          <div className="field">
            <label htmlFor="title">{t("community.postTitle")}</label>
            <input id="title" name="title" minLength={3} maxLength={180} required />
          </div>
          <div className="field">
            <label htmlFor="category">{t("community.postCategory")}</label>
            <select id="category" name="category" defaultValue="QUESTIONS">
              {CATEGORIES.map((item) => (
                <option key={item.value} value={item.value}>
                  {t(item.key)}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="body">{t("community.postBody")}</label>
            <textarea id="body" name="body" maxLength={5000} required />
          </div>
          <button className="primary" type="submit" disabled={busy}>
            {busy ? t("community.publishing") : t("community.publish")}
          </button>
        </form>
      </Card>

      <section className="section">
        {loading && <Loading label={t("common.loading")} cards={2} />}
        {error !== null && (
          <ErrorState
            error={error}
            onRetry={refresh}
            title={t("community.loadFailed")}
          />
        )}
        {data && data.length === 0 && (
          <EmptyState
            title={t("community.emptyTitle")}
            body={t("community.emptyBody")}
          />
        )}
        {data && data.length > 0 && (
          <div className="stack">
            {data.map((post) => (
              <Card key={post.id}>
                <div className="row-between">
                  <Badge>{post.category}</Badge>
                  <span className="faint">
                    {new Date(post.created_at).toLocaleDateString()}
                  </span>
                </div>
                <h2>{post.title}</h2>
                <p className="muted">{post.body}</p>

                {reporting === post.id ? (
                  <div className="row section">
                    {REPORT_REASONS.map((reason) => (
                      <button
                        key={reason.value}
                        className="chip"
                        disabled={busy}
                        onClick={() => report(post.id, reason.value)}
                      >
                        {t(reason.key)}
                      </button>
                    ))}
                    <button
                      className="ghost btn-small"
                      onClick={() => setReporting(null)}
                    >
                      {t("common.cancel")}
                    </button>
                  </div>
                ) : (
                  <button
                    className="ghost btn-small"
                    onClick={() => setReporting(post.id)}
                  >
                    {t("community.report")}
                  </button>
                )}
              </Card>
            ))}
          </div>
        )}
      </section>

      <div className="section">
        <MascotTip>{t("community.lede")}</MascotTip>
      </div>
    </main>
  );
}
