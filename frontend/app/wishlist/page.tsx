"use client";

import { apiRequest } from "../../lib/api";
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
  price: number | null;
  brand: string | null;
  category: string | null;
};

export default function WishlistPage() {
  const t = useT();
  const wishlist = useWishlist();

  const { data, error, loading, refresh } = useResource(
    () => apiRequest<Product[]>("/api/v1/products"),
    [],
  );

  // A saved id whose product has left the catalog is dropped from the display
  // but left in storage: the product may come back, and silently forgetting the
  // user's choice would be worse than not showing a row.
  const saved = (data ?? []).filter((product) => wishlist.ids.includes(product.id));

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("nav.products")}</p>
      <h1>{t("wishlist.title")}</h1>
      <p className="lede">{t("wishlist.lede")}</p>
      <p className="notice notice-warn">{t("wishlist.deviceOnly")}</p>

      <section className="section">
        {loading && <Loading label={t("common.loading")} cards={2} />}
        {error !== null && <ErrorState error={error} onRetry={refresh} />}
        {!loading && error === null && saved.length === 0 && (
          <EmptyState
            title={t("wishlist.emptyTitle")}
            body={t("wishlist.emptyBody")}
            action={
              <a className="primary" href="/products">
                {t("cart.continueShopping")}
              </a>
            }
          />
        )}
        {saved.length > 0 && (
          <div className="grid grid-3">
            {saved.map((product) => (
              <Card key={product.id} className="stack-tight">
                <div className="row-between">
                  {product.category && <Badge>{product.category}</Badge>}
                  <button
                    className="ghost btn-small"
                    onClick={() => wishlist.toggle(product.id)}
                  >
                    {t("wishlist.remove")}
                  </button>
                </div>
                <h2>
                  <a href={`/products/${product.id}`}>{product.name}</a>
                </h2>
                <p className="muted">
                  {product.brand ?? t("products.independent")}
                </p>
                <p className="lede">
                  {product.price === null
                    ? t("products.priceUnavailable")
                    : `BDT ${product.price.toLocaleString("en-BD")}`}
                </p>
              </Card>
            ))}
          </div>
        )}
      </section>
    </main>
  );
}
