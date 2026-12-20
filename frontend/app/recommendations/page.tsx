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
  MascotTip,
  MedicalNotice,
} from "../../components/ui";

type Reason = {
  rule: string;
  ingredient: string;
  flag: string;
  value: string;
  severity: string;
  explanation: string;
  source: string | null;
  confidence: string;
};

type ListedProduct = {
  product_id: string;
  name: string;
  brand: string | null;
  category: string | null;
  routine_role: string | null;
  price: number | null;
  verdict: string;
  reason_code: string | null;
  explanation: string | null;
  fills_role_gap: boolean;
  similar_to: string | null;
  shared_ingredients: string[];
  reasons: Reason[];
  notes: string[];
};

type MissingSignal = { signal: string; reason: string };

type RecommendationResponse = {
  recommendations: ListedProduct[];
  not_recommended: ListedProduct[];
  unassessed_products: ListedProduct[];
  totals: Record<string, number>;
  budget_ceiling: number | null;
  budget_state: string;
  missing_signals: MissingSignal[];
  notes: string[];
  safety_notice: string;
};

/** Prices are Bangladeshi Taka. No currency conversion happens anywhere. */
function taka(value: number | null): string {
  return value === null ? "—" : `BDT ${value.toLocaleString("en-BD")}`;
}

/**
 * Which badge tone a verdict gets.
 *
 * `INSUFFICIENT_EVIDENCE` is deliberately **not** the reassuring tone, for the
 * same reason as on the product page: the knowledge base ships empty, so it is
 * what almost every product returns today, and styling it like "fine" would
 * tell a reader that silence is safety.
 */
function verdictTone(verdict: string): "ok" | "warn" | "danger" | "default" {
  if (verdict === "GOOD") return "ok";
  if (verdict === "OKAY") return "warn";
  if (verdict === "AVOID") return "danger";
  return "default";
}

function ProductCard({ item }: { item: ListedProduct }) {
  const t = useT();
  return (
    <Card className="stack-tight">
      <div className="row">
        <Badge tone={verdictTone(item.verdict)}>{item.verdict}</Badge>
        {item.fills_role_gap && (
          <Badge>{t("recommendations.fillsGap")}</Badge>
        )}
        {item.routine_role && <Badge>{item.routine_role}</Badge>}
      </div>

      <h3>
        <a href={`/products/${item.product_id}`}>{item.name}</a>
      </h3>
      <p className="muted">
        {taka(item.price)} · {item.brand ?? t("products.independent")}
      </p>

      {item.explanation && <p>{item.explanation}</p>}

      {item.reasons.length > 0 && (
        <ul className="plain-list">
          {item.reasons.map((reason, index) => (
            <li key={`${reason.rule}-${reason.ingredient}-${index}`}>
              {reason.explanation}
              {reason.source && (
                <span className="muted">
                  {" "}
                  — {t("products.suitabilitySource")}: {reason.source} (
                  {reason.confidence})
                </span>
              )}
            </li>
          ))}
        </ul>
      )}

      {item.similar_to && (
        <p className="muted">
          {t("recommendations.similarTo", {
            name: item.similar_to,
            ingredients: item.shared_ingredients.join(", "),
          })}
        </p>
      )}
    </Card>
  );
}

export default function RecommendationsPage() {
  const t = useT();
  const { data, error, loading, refresh } = useResource(
    () => apiRequest<RecommendationResponse>("/api/v1/recommendations"),
    [],
  );

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">
        <a href="/products">{t("nav.products")}</a>
      </p>
      <h1>{t("recommendations.title")}</h1>
      <p className="lede">{t("recommendations.lede")}</p>

      {loading && <Loading label={t("common.loading")} cards={3} />}
      {error !== null && (
        <ErrorState error={error} onRetry={refresh} title={t("recommendations.loadFailed")} />
      )}

      {data && (
        <>
          {data.notes.length > 0 && (
            <section className="section">
              <h2>{t("recommendations.howThisWorks")}</h2>
              <ul className="plain-list muted">
                {data.notes.map((note, index) => (
                  <li key={index}>{note}</li>
                ))}
              </ul>
            </section>
          )}

          {data.missing_signals.length > 0 && (
            <section className="section">
              <h2>{t("recommendations.missingSignals")}</h2>
              {data.missing_signals.map((item) => (
                <p key={item.signal} className="notice notice-warn">
                  <strong>{item.signal}</strong> — {item.reason}
                </p>
              ))}
            </section>
          )}

          <section className="section">
            <h2>{t("recommendations.recommended")}</h2>
            {data.recommendations.length === 0 ? (
              <EmptyState
                title={t("recommendations.noneTitle")}
                body={t("recommendations.noneBody")}
              />
            ) : (
              <div className="grid grid-3">
                {data.recommendations.map((item) => (
                  <ProductCard key={item.product_id} item={item} />
                ))}
              </div>
            )}
          </section>

          {data.unassessed_products.length > 0 && (
            <section className="section">
              <h2>
                {t("recommendations.unassessed", {
                  count: data.unassessed_products.length,
                })}
              </h2>
              <p className="muted">{t("recommendations.unassessedHint")}</p>
              <div className="grid grid-3">
                {data.unassessed_products.map((item) => (
                  <ProductCard key={item.product_id} item={item} />
                ))}
              </div>
            </section>
          )}

          {data.not_recommended.length > 0 && (
            <section className="section">
              <h2>
                {t("recommendations.notRecommended", {
                  count: data.not_recommended.length,
                })}
              </h2>
              <p className="muted">{t("recommendations.notRecommendedHint")}</p>
              <div className="grid grid-3">
                {data.not_recommended.map((item) => (
                  <ProductCard key={item.product_id} item={item} />
                ))}
              </div>
            </section>
          )}

          <div className="section">
            <MedicalNotice>{data.safety_notice}</MedicalNotice>
          </div>
        </>
      )}

      <div className="section">
        <MascotTip>{t("recommendations.tip")}</MascotTip>
      </div>
    </main>
  );
}
