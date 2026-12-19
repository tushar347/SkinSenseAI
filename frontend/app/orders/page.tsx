"use client";

import { apiRequest } from "../../lib/api";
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

type Order = {
  id: string;
  status: string;
  total: number;
  created_at: string;
};

/** The statuses the M4 order state machine will define, mapped to a label. */
const STATUS_KEYS: Record<string, TranslationKey> = {
  PENDING_PAYMENT: "orders.statusPendingPayment",
  PAID: "orders.statusPaid",
  PACKED: "orders.statusPacked",
  SHIPPED: "orders.statusShipped",
  DELIVERED: "orders.statusDelivered",
  CANCELLED: "orders.statusCancelled",
  RETURNED: "orders.statusReturned",
  REFUNDED: "orders.statusRefunded",
};

function statusTone(status: string): "ok" | "warn" | "danger" | "default" {
  if (status === "DELIVERED" || status === "PAID") return "ok";
  if (status === "PENDING_PAYMENT" || status === "PACKED" || status === "SHIPPED")
    return "warn";
  if (status === "CANCELLED" || status === "RETURNED" || status === "REFUNDED")
    return "danger";
  return "default";
}

export default function OrdersPage() {
  const t = useT();
  const { data, error, loading, refresh } = useResource(
    () => apiRequest<Order[]>("/api/v1/marketplace/orders"),
    [],
  );

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("nav.orders")}</p>
      <h1>{t("orders.title")}</h1>
      <p className="lede">{t("orders.lede")}</p>

      <section className="section">
        {loading && <Loading label={t("common.loading")} cards={2} />}
        {error !== null && (
          <ErrorState
            error={error}
            onRetry={refresh}
            title={t("orders.loadFailed")}
          />
        )}
        {data && data.length === 0 && (
          <EmptyState
            title={t("orders.emptyTitle")}
            body={t("orders.emptyBody")}
            action={
              <a className="primary" href="/products">
                {t("cart.continueShopping")}
              </a>
            }
          />
        )}
        {data && data.length > 0 && (
          <div className="history-list">
            {data.map((order) => (
              <Card key={order.id}>
                <div className="row-between">
                  <div>
                    <span className="faint">
                      {t("orders.placed")}{" "}
                      {new Date(order.created_at).toLocaleString()}
                    </span>
                    <h2>{order.id.slice(0, 8)}</h2>
                  </div>
                  <Badge tone={statusTone(order.status)}>
                    {t(STATUS_KEYS[order.status] ?? "orders.status")}
                  </Badge>
                </div>
                <p className="lede">
                  {t("orders.total")}: BDT{" "}
                  {order.total.toLocaleString("en-BD")}
                </p>
                {/* There is no per-order endpoint and no line-item read: the
                 * order list returns id, status, total and created_at only, so
                 * "view order" would show the same four fields. The tracking
                 * note says plainly that no courier is integrated, rather than
                 * rendering an empty tracking panel that looks broken. */}
                <div className="section">
                  <h3>{t("orders.tracking")}</h3>
                  <MascotTip>{t("orders.trackingBody")}</MascotTip>
                </div>
              </Card>
            ))}
          </div>
        )}
      </section>
    </main>
  );
}
