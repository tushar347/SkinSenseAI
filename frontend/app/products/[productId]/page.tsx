"use client";

import { use, useState } from "react";
import { ApiError, apiRequest } from "../../../lib/api";
import { useT } from "../../../lib/i18n";
import { useResource } from "../../../lib/useResource";
import { useWishlist } from "../../../lib/wishlist";
import { WorkspaceNav } from "../../../components/WorkspaceNav";
import {
  Badge,
  Card,
  ErrorState,
  Field,
  Loading,
  MascotTip,
  MedicalNotice,
} from "../../../components/ui";

type Product = {
  id: string;
  name: string;
  routine_role: string | null;
  price: number | null;
  verified: boolean;
  brand: string | null;
  category: string | null;
};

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

type Suitability = {
  verdict: string;
  reasons: Reason[];
  unknown_ingredients: string[];
  unreviewed_ingredients: string[];
  skipped_checks: string[];
  notes: string[];
  message: string;
  safety_notice: string;
};

function taka(value: number | null): string {
  return value === null ? "—" : `BDT ${value.toLocaleString("en-BD")}`;
}

/**
 * Which badge tone a verdict gets.
 *
 * `INSUFFICIENT_EVIDENCE` is deliberately **not** the reassuring tone. The
 * knowledge base ships empty, so it is what almost every product returns today,
 * and styling it like "fine" would tell a reader that silence is safety.
 */
function verdictTone(verdict: string): "ok" | "warn" | "danger" | "default" {
  if (verdict === "GOOD") return "ok";
  if (verdict === "OKAY") return "warn";
  if (verdict === "AVOID") return "danger";
  return "default";
}

export default function ProductDetailPage({
  params,
}: {
  params: Promise<{ productId: string }>;
}) {
  const { productId } = use(params);
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [suitability, setSuitability] = useState<Suitability | null>(null);
  const [suitabilityError, setSuitabilityError] = useState("");
  const [checking, setChecking] = useState(false);
  const wishlist = useWishlist();

  const { data: product, error, loading, refresh } = useResource(
    () => apiRequest<Product>(`/api/v1/products/${productId}`),
    [productId],
  );

  async function checkSuitability() {
    setChecking(true);
    setSuitabilityError("");
    try {
      setSuitability(
        await apiRequest<Suitability>("/api/v1/products/suitability", {
          method: "POST",
          body: JSON.stringify({ product_id: productId }),
        }),
      );
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) return;
      setSuitabilityError(
        reason instanceof Error ? reason.message : t("products.suitabilityFailed"),
      );
    } finally {
      setChecking(false);
    }
  }

  async function add() {
    setBusy(true);
    setMessage("");
    try {
      await apiRequest("/api/v1/marketplace/cart/items", {
        method: "POST",
        body: JSON.stringify({ product_id: productId, quantity: 1 }),
      });
      setMessage(t("products.added"));
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) return;
      setMessage(reason instanceof Error ? reason.message : t("products.addFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">
        <a href="/products">{t("nav.products")}</a>
      </p>

      {loading && <Loading label={t("common.loading")} />}
      {error !== null && (
        <ErrorState
          error={error}
          onRetry={refresh}
          title={t("products.notFound")}
        />
      )}

      {product && (
        <>
          <h1>{product.name}</h1>
          <div className="row">
            {product.verified && <Badge tone="ok">{t("products.verified")}</Badge>}
            {product.routine_role && <Badge>{product.routine_role}</Badge>}
          </div>

          <p className="lede section">{taka(product.price)}</p>

          {message && (
            <p role="status" className="notice notice-ok">
              {message}
            </p>
          )}

          <div className="actions">
            <button className="primary" onClick={add} disabled={busy}>
              {busy ? t("products.adding") : t("products.addToCart")}
            </button>
            <button
              className="secondary"
              aria-pressed={wishlist.has(product.id)}
              onClick={() => wishlist.toggle(product.id)}
            >
              {wishlist.has(product.id)
                ? t("products.unsave")
                : t("products.save")}
            </button>
            <a className="ghost" href="/cart">
              {t("nav.cart")}
            </a>
          </div>

          <section className="grid grid-3 section">
            <Card>
              <Field label={t("products.brand")}>
                {product.brand ?? t("products.independent")}
              </Field>
            </Card>
            <Card>
              <Field label={t("products.category")}>
                {product.category ?? t("common.notAvailable")}
              </Field>
            </Card>
            <Card>
              <Field label={t("products.role")}>
                {product.routine_role ?? t("common.notAvailable")}
              </Field>
            </Card>
          </section>

          <section className="section">
            <h2>{t("products.suitability")}</h2>
            <Card tone="lavender" className="stack-tight">
              <p className="muted">{t("products.suitabilityHint")}</p>
              <button className="secondary" onClick={checkSuitability} disabled={checking}>
                {checking
                  ? t("products.suitabilityChecking")
                  : t("products.suitabilityCheck")}
              </button>
            </Card>

            {suitabilityError && (
              <p role="alert" className="notice notice-error section">
                {suitabilityError}
              </p>
            )}

            {suitability && (
              <Card className="stack-tight section">
                <div className="row">
                  <Badge tone={verdictTone(suitability.verdict)}>
                    {suitability.verdict}
                  </Badge>
                </div>
                <p>{suitability.message}</p>

                {suitability.reasons.length > 0 && (
                  <>
                    <h3>{t("products.suitabilityReasons")}</h3>
                    <ul className="plain-list">
                      {suitability.reasons.map((reason, index) => (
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
                  </>
                )}

                {suitability.unreviewed_ingredients.length > 0 && (
                  <p className="notice notice-warn">
                    {t("products.suitabilityUnreviewed", {
                      count: suitability.unreviewed_ingredients.length,
                    })}
                  </p>
                )}
                {suitability.unknown_ingredients.length > 0 && (
                  <p className="notice notice-warn">
                    {t("products.suitabilityUnknown", {
                      count: suitability.unknown_ingredients.length,
                    })}
                  </p>
                )}

                {suitability.skipped_checks.length > 0 && (
                  <>
                    <h3>{t("products.suitabilitySkipped")}</h3>
                    <ul className="plain-list muted">
                      {suitability.skipped_checks.map((check, index) => (
                        <li key={`${check}-${index}`}>{check}</li>
                      ))}
                    </ul>
                  </>
                )}

                <MedicalNotice>{suitability.safety_notice}</MedicalNotice>
              </Card>
            )}
          </section>

          <section className="section">
            <h2>{t("products.ingredients")}</h2>
            {/* There is still no public endpoint that lists a product's
             * ingredients by name: `/api/v1/products/{id}` returns the catalogue
             * row and `/api/v1/ingredients` returns the whole reference list with
             * no product link. The page says so rather than showing an empty list
             * that looks like "this product has no ingredients". The suitability
             * panel above reads the same table server-side and reports what it
             * could not review, so a missing list is now visible as a verdict
             * rather than as a blank. Wiring a read endpoint is M4-2. */}
            <Card tone="lavender">
              <p className="muted">{t("products.noIngredients")}</p>
            </Card>
          </section>

          <div className="section">
            <MascotTip>{t("products.lede")}</MascotTip>
          </div>
        </>
      )}
    </main>
  );
}
