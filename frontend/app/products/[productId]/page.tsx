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

function taka(value: number | null): string {
  return value === null ? "—" : `BDT ${value.toLocaleString("en-BD")}`;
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
  const wishlist = useWishlist();

  const { data: product, error, loading, refresh } = useResource(
    () => apiRequest<Product>(`/api/v1/products/${productId}`),
    [productId],
  );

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
            <h2>{t("products.ingredients")}</h2>
            {/* There is no public endpoint that maps a product to its
             * ingredients: `/api/v1/products/{id}` returns the catalogue row and
             * `/api/v1/ingredients` returns the whole reference list with no
             * product link. The page says so rather than showing an empty list
             * that looks like "this product has no ingredients". Wiring the
             * `product_ingredients` table to a read endpoint is M4-2. */}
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
