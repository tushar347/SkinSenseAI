"use client";

import { useMemo, useState } from "react";
import { ApiError, apiRequest } from "../../lib/api";
import { useT } from "../../lib/i18n";
import { useResource } from "../../lib/useResource";
import { useWishlist } from "../../lib/wishlist";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  Loading,
} from "../../components/ui";

type Product = {
  id: string;
  name: string;
  routine_role: string | null;
  price: number | null;
  verified: boolean;
  brand: string | null;
  category: string | null;
};

/** Prices are Bangladeshi Taka. No currency conversion happens anywhere. */
function taka(value: number | null): string {
  return value === null ? "—" : `BDT ${value.toLocaleString("en-BD")}`;
}

export default function ProductsPage() {
  const t = useT();
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const wishlist = useWishlist();

  const { data, error, loading, refresh } = useResource(
    () => apiRequest<Product[]>("/api/v1/products"),
    [],
  );

  // Categories come from the catalog rather than a hard-coded list, so a new
  // category shows up in the filter without anybody editing this page.
  const categories = useMemo(() => {
    const names = new Set(
      (data ?? []).map((item) => item.category).filter(Boolean) as string[],
    );
    return [...names].sort();
  }, [data]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return (data ?? []).filter((item) => {
      if (category && item.category !== category) return false;
      if (!needle) return true;
      return [item.name, item.brand, item.category, item.routine_role]
        .filter(Boolean)
        .some((value) => (value as string).toLowerCase().includes(needle));
    });
  }, [data, query, category]);

  async function add(productId: string) {
    setBusy(productId);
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
      setBusy("");
    }
  }

  const catalogEmpty = data !== null && data.length === 0;
  const noMatch = data !== null && data.length > 0 && filtered.length === 0;

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("nav.products")}</p>
      <h1>{t("products.title")}</h1>
      <p className="lede">{t("products.lede")}</p>

      <section className="section">
        <div className="grid grid-3">
          <div className="field">
            <label htmlFor="search">{t("products.searchLabel")}</label>
            <input
              id="search"
              type="search"
              value={query}
              placeholder={t("products.searchPlaceholder")}
              onChange={(event) => setQuery(event.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="category">{t("products.category")}</label>
            <select
              id="category"
              value={category}
              onChange={(event) => setCategory(event.target.value)}
            >
              <option value="">{t("products.allCategories")}</option>
              {categories.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </div>
        </div>
      </section>

      {message && (
        <p role="status" className="notice notice-ok">
          {message}
        </p>
      )}

      <section className="section">
        {loading && <Loading label={t("common.loading")} cards={3} />}
        {error !== null && (
          <ErrorState
            error={error}
            onRetry={refresh}
            title={t("products.loadFailed")}
          />
        )}
        {catalogEmpty && (
          <EmptyState title={t("products.emptyTitle")} body={t("products.emptyBody")} />
        )}
        {noMatch && (
          <EmptyState
            title={t("products.noMatchTitle")}
            body={t("products.noMatchBody")}
            action={
              <button
                className="secondary"
                onClick={() => {
                  setQuery("");
                  setCategory("");
                }}
              >
                {t("products.clearFilters")}
              </button>
            }
          />
        )}
        {filtered.length > 0 && (
          <div className="grid grid-3">
            {filtered.map((product) => (
              <Card key={product.id} interactive className="stack-tight">
                <div className="row-between">
                  <Badge>{product.routine_role ?? t("products.category")}</Badge>
                  {product.verified && (
                    <Badge tone="ok">{t("products.verified")}</Badge>
                  )}
                </div>
                <h2>
                  <a href={`/products/${product.id}`}>{product.name}</a>
                </h2>
                <p className="muted">
                  {product.brand ?? t("products.independent")}
                  {product.category ? ` · ${product.category}` : ""}
                </p>
                <p className="lede">
                  {product.price === null
                    ? t("products.priceUnavailable")
                    : taka(product.price)}
                </p>
                <div className="row">
                  <button
                    className="primary btn-small"
                    onClick={() => add(product.id)}
                    disabled={busy === product.id}
                  >
                    {busy === product.id
                      ? t("products.adding")
                      : t("products.addToCart")}
                  </button>
                  <button
                    className="ghost btn-small"
                    aria-pressed={wishlist.has(product.id)}
                    onClick={() => wishlist.toggle(product.id)}
                  >
                    {wishlist.has(product.id)
                      ? t("products.saved")
                      : t("products.save")}
                  </button>
                  <a className="ghost btn-small" href={`/products/${product.id}`}>
                    {t("products.viewDetail")}
                  </a>
                </div>
              </Card>
            ))}
          </div>
        )}
      </section>
    </main>
  );
}
