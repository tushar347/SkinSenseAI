/**
 * Role vocabulary, mirrored from `backend/app/api/rbac.py`.
 *
 * This exists so a page can decide what to *show*, never what to *allow*. The
 * server checks the role on every privileged route, so hiding a link here is
 * tidiness, not security: a user who forges a request still gets a 403.
 */
export const ADMIN_ROLES = ["ADMIN", "OWNER"] as const;
export const SELLER_ROLES = ["SELLER", "ADMIN", "OWNER"] as const;
export const RESEARCH_ROLES = ["RESEARCHER", "ADMIN", "OWNER"] as const;
export const MODERATOR_ROLES = ["MODERATOR", "ADMIN", "OWNER"] as const;

export function hasAnyRole(roles: string[], allowed: readonly string[]): boolean {
  return roles.some((role) => allowed.includes(role));
}

export function isAdmin(roles: string[]): boolean {
  return hasAnyRole(roles, ADMIN_ROLES);
}

export function isSeller(roles: string[]): boolean {
  return hasAnyRole(roles, SELLER_ROLES);
}

export function isResearcher(roles: string[]): boolean {
  return hasAnyRole(roles, RESEARCH_ROLES);
}
