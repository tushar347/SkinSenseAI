"use client";

import { useMemo, useState } from "react";
import { ApiError, apiRequest } from "../../lib/api";
import { useT } from "../../lib/i18n";
import { useResource } from "../../lib/useResource";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import {
  Card,
  EmptyState,
  ErrorState,
  Loading,
  Steps,
} from "../../components/ui";

type CartItem = { id: string; product_id: string; quantity: number };
type Product = { id: string; name: string; price: number | null };
type CheckoutResult = {
  order_id: string;
  status: string;
  total: number;
  payment_provider: string;
  payment_reference: string;
};

function taka(value: number): string {
  return `BDT ${value.toLocaleString("en-BD")}`;
}

/** Pull the vanished product ids out of checkout's 409, or nothing if it has none. */
function vanishedProductIds(reason: ApiError): string[] {
  const ids = reason.details.product_ids;
  return Array.isArray(ids) ? ids.map(String) : [];
}

/**
 * Checkout, against the mock payment provider.
 *
 * There is no address form, because the order has no address columns: `Order` is
 * `user_id`, `status` and `total`. Collecting an address and dropping it on the
 * floor would be worse than not asking for it — the user would believe it was
 * saved. An address, a delivery zone and a courier are M4-3 and M4-5.
 *
 * The page is explicit that no money moves. A mock payment that looks like a
 * real one is how somebody ends up believing they have bought something.
 *
 * A cart item whose product is gone makes the server refuse with 409 instead of
 * dropping the item, so the order total here is always the total that was charged.
 */
export default function CheckoutPage() {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [vanished, setVanished] = useState<string[]>([]);
  const [done, setDone] = useState<CheckoutResult | null>(null);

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

  async function placeOrder() {
    setBusy(true);
    setMessage("");
    setVanished([]);
    try {
      setDone(await apiRequest<CheckoutResult>("/api/v1/marketplace/checkout", {
        method: "POST",
      }));
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) return;
      if (reason instanceof ApiError && reason.status === 409) {
        const ids = vanishedProductIds(reason);
        // The server refuses rather than dropping the item, because dropping it
        // would charge for a basket different from the one reviewed here. Its own
        // message is English, so the page shows the translated one instead and
        // sends the caller to the cart, where the remove button is.
        if (ids.length > 0) {
          setVanished(ids);
          return;
        }
        // A 409 that names no items is not this case, so fall through and show what
        // the server said rather than swallowing the refusal.
      }
      setMessage(reason instanceof Error ? reason.message : t("checkout.failed"));
    } finally {
      setBusy(false);
    }
  }

  const step = done ? 2 : data && data.length > 0 ? 1 : 0;

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("checkout.title")}</p>
      <h1>{t("checkout.title")}</h1>
      <p className="lede">{t("checkout.lede")}</p>

      <Steps
        items={[
          t("checkout.stepReview"),
          t("checkout.stepPay"),
          t("checkout.stepDone"),
        ]}
        current={step}
      />

      <section className="section">
        {loading && <Loading label={t("common.loading")} cards={2} />}
        {error !== null && <ErrorState error={error} onRetry={refresh} />}

        {data && data.length === 0 && !done && (
          <EmptyState
            title={t("cart.emptyTitle")}
            body={t("checkout.emptyCart")}
            action={
              <a className="primary" href="/products">
                {t("cart.continueShopping")}
              </a>
            }
          />
        )}

        {data && data.length > 0 && !done && (
          <div className="stack">
            <Card>
              <h2>{t("checkout.orderSummary")}</h2>
              <ul className="list">
                {data.map((item) => (
                  <li className="list-item" key={item.id}>
                    <span>
                      {item.product?.name ?? t("common.notAvailable")} ×{" "}
                      {item.quantity}
                    </span>
                    <span>
                      {item.product
                        ? taka((item.product.price ?? 0) * item.quantity)
                        : "—"}
                    </span>
                  </li>
                ))}
              </ul>
              <div className="row-between section">
                <span>{t("cart.total")}</span>
                <strong>{taka(total)}</strong>
              </div>
            </Card>

            <Card tone="lavender">
              <p>{t("checkout.mockWarning")}</p>
              <button className="primary" onClick={placeOrder} disabled={busy}>
                {busy ? t("checkout.paying") : t("checkout.payButton")}
              </button>
            </Card>

            {vanished.length > 0 && (
              <div role="alert" className="notice notice-error">
                <p>{t("checkout.itemsGone", { count: vanished.length })}</p>
                <p className="muted">{t("checkout.itemsGoneHelp")}</p>
                <div className="actions">
                  <a className="primary" href="/cart">
                    {t("checkout.backToCart")}
                  </a>
                </div>
              </div>
            )}
          </div>
        )}

        {message && (
          <p role="alert" className="notice notice-error">
            {message}
          </p>
        )}

        {done && (
          <Card tone="blush">
            <h2>{t("checkout.successTitle")}</h2>
            <p>
              {t("checkout.successBody", { reference: done.payment_reference })}
            </p>
            <p className="muted">
              {t("orders.status")}: {done.status} · {t("cart.total")}:{" "}
              {taka(done.total)}
            </p>
            <div className="actions">
              <a className="primary" href="/orders">
                {t("checkout.viewOrders")}
              </a>
              <a className="secondary" href="/products">
                {t("cart.continueShopping")}
              </a>
            </div>
          </Card>
        )}
      </section>
    </main>
  );
}
