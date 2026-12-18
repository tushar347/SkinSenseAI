"use client";

import { useEffect, useState } from "react";
import { apiRequest } from "../../lib/api";

type Product = {
  id: string;
  name: string;
  routine_role?: string;
  price?: number;
  brand?: string;
};
export default function MarketplacePage() {
  const [products, setProducts] = useState<Product[]>([]);
  const [message, setMessage] = useState("");
  useEffect(() => {
    apiRequest<Product[]>("/api/v1/products")
      .then(setProducts)
      .catch(() => setMessage("Products are unavailable."));
  }, []);
  async function add(productId: string) {
    const raw = localStorage.getItem("skinsense_tokens");
    if (!raw) {
      window.location.href = "/login";
      return;
    }
    await apiRequest(
      "/api/v1/marketplace/cart/items",
      {
        method: "POST",
        body: JSON.stringify({ product_id: productId, quantity: 1 }),
      },
      JSON.parse(raw).access_token,
    );
    setMessage("Added to your local cart.");
  }
  return (
    <main className="shell">
      <nav className="nav">
        <strong>SkinSense shop</strong>
        <a href="/dashboard">Dashboard</a>
      </nav>
      <h1>Browse products</h1>
      <p>
        {message ||
          "Catalog products are separate from routine recommendations. Sponsored placement is not used here."}
      </p>
      <section className="feature-grid">
        {products.map((product) => (
          <article key={product.id}>
            <span>{product.routine_role || "PRODUCT"}</span>
            <h2>{product.name}</h2>
            <p>{product.brand || "Independent listing"}</p>
            <p>
              {product.price ? `BDT ${product.price}` : "Price unavailable"}
            </p>
            <button className="primary" onClick={() => add(product.id)}>
              Add to cart
            </button>
          </article>
        ))}
      </section>
    </main>
  );
}
