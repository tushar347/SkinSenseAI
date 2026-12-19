"use client";

import { useMemo, useState } from "react";
import { ApiError, apiRequest } from "../../lib/api";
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

/** What `GET /api/v1/marketplace/cart` returns: ids and quantities, no names. */
type CartItem = { id: string; product_id: string; quantity: number };
type Product = {
  id: string;
  name: string;
  price: number | null;
  brand: string | null;
};

function taka(value: number): string {
  return `BDT ${value.toLocaleString("en-BD")}`;
}

/**
 * The cart.
 *
 * The cart endpoint returns product **ids**, not product objects, so this page
 * resolves them against the public catalog. That is a deliberate choice about
 * where the join happens: the server would have to load a product row per item
 * to return names, and the page already has the catalog from `/api/v1/products`.
 *
 * A product deleted from the catalog leaves a cart row that checkout will refuse
 * with a 409 rather than silently dropping — dropping it would charge for a basket
 * different from the one reviewed here. So this page shows such an item as
 * unavailable, with its remove button, and that is the fix the caller is expected
 * to make before going to checkout.
 */
export default function CartPage() {
  const t = useT();
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");

  const { data, error, loading, refresh } = useResource(async () => {
    const [items, products] = await Promise.all([
      apiRequest<CartItem[]>("/api/v1/marketplace/cart"),
      apiRequest<Product[]>("/api/v1/products"),
    ]);
    const catalog = new Map(products.map((product) => [product.id, product]));
    return items.map((item) => ({
      ...item,
      product: catalog.get(item.product_id) ?? null,
    }));
  }, []);

  const total = useMemo(
    () =>
      (data ?? []).reduce(
        (sum, item) => sum + (item.product?.price ?? 0) * item.quantity,
        0,
      ),
    [data],
  );

  const unavailable = (data ?? []).filter((item) => item.product === null).length;

  async function remove(itemId: string) {
    setBusy(itemId);
    setMessage("");
    try {
      await apiRequest(`/api/v1/marketplace/cart/items/${itemId}`, {
        method: "DELETE",
      });
      refresh();
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) return;
      setMessage(reason instanceof Error ? reason.message : t("errors.generic"));
    } finally {
      setBusy("");
    }
  }

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("nav.cart")}</p>
      <h1>{t("cart.title")}</h1>
      <p className="lede">{t("cart.lede")}</p>

      {loading && <Loading label={t("common.loading")} cards={2} />}
      {error !== null && (
        <ErrorState
          error={error}
          onRetry={refresh}
          title={t("cart.loadFailed")}
        />
      )}
      {message && (
        <p role="alert" className="notice notice-error">
          {message}
        </p>
      )}

      {data && data.length === 0 && (
        <div className="section">
          <EmptyState
            title={t("cart.emptyTitle")}
            body={t("cart.emptyBody")}
            action={
              <a className="primary" href="/products">
                {t("cart.continueShopping")}
              </a>
            }
          />
        </div>
      )}

      {data && data.length > 0 && (
        <section className="section stack">
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("cart.item")}</th>
                  <th>{t("cart.quantity")}</th>
                  <th>{t("cart.subtotal")}</th>
                  <th aria-label={t("cart.remove")} />
                </tr>
              </thead>
              <tbody>
                {data.map((item) => (
                  <tr key={item.id}>
                    <td>
                      {item.product ? (
                        <>
                          <a href={`/products/${item.product_id}`}>
                            {item.product.name}
                          </a>
                          <div className="faint">
                            {item.product.brand ?? t("products.independent")}
                          </div>
                        </>
                      ) : (
                        <>
                          <span className="muted">
                            {t("common.notAvailable")}
                          </span>
                          <div className="faint">{item.product_id}</div>
                        </>
                      )}
                    </td>
                    <td>{item.quantity}</td>
                    <td>
                      {item.product
                        ? taka((item.product.price ?? 0) * item.quantity)
                        : "—"}
                    </td>
                    <td>
                      <button
                        className="ghost btn-small"
                        onClick={() => remove(item.id)}
                        disabled={busy === item.id}
                      >
                        {busy === item.id
                          ? t("cart.removing")
                          : t("cart.remove")}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <Card tone="blush">
            <div className="row-between">
              <span>{t("cart.total")}</span>
              <strong>{taka(total)}</strong>
            </div>
            {unavailable > 0 && (
              <p className="muted">
                {unavailable} × {t("common.notAvailable")}
              </p>
            )}
            <div className="actions">
              <a className="primary" href="/checkout">
                {t("cart.checkout")}
              </a>
              <a className="secondary" href="/products">
                {t("cart.continueShopping")}
              </a>
            </div>
          </Card>

          <p>
            <Badge tone="mock">{t("common.sampleData")}</Badge>{" "}
            <span className="muted">{t("checkout.mockWarning")}</span>
          </p>
        </section>
      )}
    </main>
  );
}
