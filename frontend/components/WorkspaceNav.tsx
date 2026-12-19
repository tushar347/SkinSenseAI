"use client";

import { useEffect, useState } from "react";
import { ApiError, apiRequest, redirectToLogin } from "../lib/api";
import { isAdmin, isResearcher, isSeller } from "../lib/roles";

type Me = { email: string; roles: string[] };

type NavLink = { href: string; label: string; show: (roles: string[]) => boolean };

/**
 * The links, each with the roles that should see it. A customer sees none of the
 * workspace links; a seller sees the seller workspace; an admin sees all of
 * them, because `SELLER_ROLES` and `RESEARCH_ROLES` both include ADMIN.
 */
const LINKS: NavLink[] = [
  { href: "/dashboard", label: "Dashboard", show: () => true },
  { href: "/skin-check", label: "New check", show: () => true },
  { href: "/seller", label: "Seller", show: isSeller },
  { href: "/admin", label: "Admin", show: isAdmin },
  { href: "/research", label: "Research", show: isResearcher },
];

/**
 * Role-aware navigation.
 *
 * The links appear only for the roles that can use them, which keeps a customer
 * from being shown doors that will only refuse them. It is presentation only:
 * the server checks the role on every one of these routes, so hiding a link buys
 * tidiness and nothing else.
 *
 * The roles are read from `/api/v1/auth/me`, which requires a live session. A
 * 401 sends the visitor to sign in rather than rendering an empty bar, because
 * an empty bar would look like a broken page rather than a signed-out one.
 */
export function WorkspaceNav() {
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    apiRequest<Me>("/api/v1/auth/me")
      .then(setMe)
      .catch((reason) => {
        if (reason instanceof ApiError && reason.status === 401) {
          redirectToLogin();
          return;
        }
        setError(reason instanceof Error ? reason.message : "Not signed in");
      });
  }, []);

  return (
    <nav className="nav">
      <strong>SkinSense</strong>
      {me ? (
        <span className="nav-links">
          {LINKS.filter((link) => link.show(me.roles)).map((link) => (
            <a key={link.href} href={link.href}>
              {link.label}
            </a>
          ))}
        </span>
      ) : (
        <span>{error || "Loading..."}</span>
      )}
    </nav>
  );
}
