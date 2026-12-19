"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { ApiError, apiRequest, redirectToLogin } from "../../lib/api";
import { WorkspaceNav } from "../../components/WorkspaceNav";

type Seller = {
  id?: string;
  business_name?: string;
  status?: string;
};

/**
 * The seller landing page: application status, and the form to apply.
 *
 * This is the *entry* to the seller role, not the seller portal. The portal —
 * product CRUD, fulfilment, payouts, analytics — is M5. What is here is what
 * exists on the backend today: an application, its status, and the listings an
 * approved seller already has.
 */
export default function SellerPage() {
  const [seller, setSeller] = useState<Seller | null>(null);
  const [listings, setListings] = useState<unknown[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    apiRequest<Seller>("/api/v1/seller/profile")
      .then(async (profile) => {
        setSeller(profile);
        // Listings are role-gated, so a customer who has applied but is not yet
        // approved gets a 403 here. That is the server refusing, not a bug, and
        // it must not be reported as an error on the page.
        if (profile.status === "APPROVED") {
          setListings(await apiRequest<unknown[]>("/api/v1/seller/products"));
        }
      })
      .catch((reason) => {
        if (reason instanceof ApiError && reason.status === 401) {
          redirectToLogin();
          return;
        }
        setError(
          reason instanceof Error
            ? reason.message
            : "Unable to load seller details",
        );
      })
      .finally(() => setLoading(false));
  }, []);

  useEffect(load, [load]);

  async function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    const data = new FormData(event.currentTarget);
    try {
      await apiRequest("/api/v1/seller/apply", {
        method: "POST",
        body: JSON.stringify({
          business_name: String(data.get("business_name") ?? ""),
        }),
      });
      setMessage("Application sent. An administrator has to approve it.");
      load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">Seller</p>
      <h1>Sell on SkinSense</h1>
      {loading && <p>Loading...</p>}
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}

      {!loading && !seller?.id && (
        <section>
          <h2>Apply for a seller account</h2>
          <p>
            An administrator reviews every application. Until it is approved you
            can browse and buy like any customer, but you cannot list products.
          </p>
          <form onSubmit={apply}>
            <label htmlFor="business_name">Business name</label>
            <input
              id="business_name"
              name="business_name"
              minLength={2}
              maxLength={180}
              required
            />
            <button className="primary" type="submit" disabled={busy}>
              Send application
            </button>
          </form>
        </section>
      )}

      {seller?.id && (
        <section>
          <h2>{seller.business_name}</h2>
          <p className="notice">Status: {seller.status}</p>
          {seller.status === "APPROVED" ? (
            <p>
              {listings.length} listing(s). The tools to manage them arrive with
              the seller portal; this page is the entry point, not the workspace.
            </p>
          ) : (
            <p>
              Your application is waiting for review. Listing products is refused
              until an administrator approves it.
            </p>
          )}
        </section>
      )}
    </main>
  );
}
