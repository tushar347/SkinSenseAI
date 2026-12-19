import { redirect } from "next/navigation";

/**
 * `/marketplace` used to be the catalog page. It is not any more.
 *
 * The file is kept rather than deleted — an existing route is an existing link,
 * and somebody has `/marketplace` in a bookmark or an old message. Deleting it
 * would turn that link into a 404; leaving the old page would leave two catalog
 * pages that drift apart, and the old one was the weaker of the two: it had no
 * search, no category filter, no wishlist, no i18n and no loading or error
 * state.
 *
 * So it redirects. The route still answers, and the person lands on the page
 * that actually works.
 *
 * TODO(M4): remove this file once the marketplace module has its own landing
 * page distinct from the catalog, or leave it redirecting permanently — the
 * answer depends on whether `/marketplace` ever becomes a real destination.
 */
export default function MarketplaceRedirectPage() {
  redirect("/products");
}
