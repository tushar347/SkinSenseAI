"use client";

import { useEffect, useState } from "react";
import { ApiError, apiRequest, redirectToLogin } from "../lib/api";
import { LanguageToggle, useT, type TranslationKey } from "../lib/i18n";
import { isAdmin, isResearcher, isSeller } from "../lib/roles";
import { Mascot } from "./ui";

type Me = { email: string; roles: string[] };

type NavLink = {
  href: string;
  labelKey: TranslationKey;
  show: (roles: string[]) => boolean;
};

/**
 * The customer links, in the order a person uses them. Every one of these is
 * reachable by any signed-in account; the workspace links below are the ones
 * that depend on a role.
 */
const CUSTOMER_LINKS: NavLink[] = [
  { href: "/dashboard", labelKey: "nav.dashboard", show: () => true },
  { href: "/skin-check", labelKey: "nav.newCheck", show: () => true },
  { href: "/routine", labelKey: "nav.routine", show: () => true },
  { href: "/products", labelKey: "nav.products", show: () => true },
  { href: "/orders", labelKey: "nav.orders", show: () => true },
  { href: "/community", labelKey: "nav.community", show: () => true },
  { href: "/profile", labelKey: "nav.profile", show: () => true },
];

/**
 * The links that only some roles can follow. A customer sees none of them; a
 * seller sees the seller workspace; an admin sees all of them, because
 * `SELLER_ROLES` and `RESEARCH_ROLES` both include ADMIN.
 */
const WORKSPACE_LINKS: NavLink[] = [
  { href: "/seller", labelKey: "nav.seller", show: isSeller },
  { href: "/admin", labelKey: "nav.admin", show: isAdmin },
  { href: "/research", labelKey: "nav.research", show: isResearcher },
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
 *
 * The list is wrapped in a `<details>` rather than a hamburger button. It is
 * keyboard-operable and screen-reader-legible with no JavaScript and no ARIA
 * bookkeeping, which a hand-rolled menu is not; the cost is that it cannot
 * animate shut, and an accessible menu that works beats a pretty one that does
 * not.
 */
export function WorkspaceNav() {
  const t = useT();
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [open, setOpen] = useState(false);
  const [wide, setWide] = useState(false);

  // `[]` and not `[t]`: `t` changes identity whenever the language changes, and
  // depending on it would re-fetch `/auth/me` on every language switch. The
  // fallback string is resolved at render time instead, where it belongs.
  useEffect(() => {
    apiRequest<Me>("/api/v1/auth/me")
      .then(setMe)
      .catch((reason: unknown) => {
        if (reason instanceof ApiError && reason.status === 401) {
          redirectToLogin();
          return;
        }
        setError(reason);
      });
  }, []);

  // Above 980px the stylesheet hides the <summary>, so a collapsed <details>
  // would hide the links with no way to reopen them. Tracking the breakpoint
  // here keeps the list open whenever the summary is not there to reopen it.
  // `matchMedia` rather than a resize listener: it fires only when the answer
  // changes, which is the only moment this state matters.
  useEffect(() => {
    const query = window.matchMedia("(min-width: 980px)");
    const sync = () => setWide(query.matches);
    sync();
    query.addEventListener("change", sync);
    return () => query.removeEventListener("change", sync);
  }, []);

  const visible = (links: NavLink[]) =>
    me ? links.filter((link) => link.show(me.roles)) : [];

  return (
    <nav className="nav">
      <a className="brand" href="/dashboard">
        <Mascot small />
        <strong>{t("nav.brand")}</strong>
      </a>

      {me ? (
        <>
          <details
            className="nav-menu"
            open={wide || open}
            onToggle={(event) => setOpen(event.currentTarget.open)}
          >
            <summary>{t("nav.menu")}</summary>
            <span className="nav-links">
              {visible(CUSTOMER_LINKS).map((link) => (
                <a key={link.href} href={link.href}>
                  {t(link.labelKey)}
                </a>
              ))}
              {visible(WORKSPACE_LINKS).map((link) => (
                <a key={link.href} href={link.href}>
                  {t(link.labelKey)}
                </a>
              ))}
            </span>
          </details>
          <span className="nav-end">
            <LanguageToggle />
          </span>
        </>
      ) : (
        <span role="status">
          {error instanceof Error ? error.message : t("common.loading")}
        </span>
      )}
    </nav>
  );
}
