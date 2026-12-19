"use client";

/**
 * The signed-in account, fetched at most once per page load.
 *
 * Before this, every page that rendered `WorkspaceNav` fetched `/api/v1/auth/me`,
 * and the two pages that also needed the account fetched it a second time — so a
 * single page could ask the same question three times. Three requests means three
 * chances to be mid-flight when the access cookie expires, and three separate
 * answers that could disagree if the roles changed between them.
 *
 * **It is lazy on purpose.** A provider that fetched on mount would fetch on every
 * route in the app, including `/login`, `/register`, `/about`, `/forgot-password`,
 * `/reset-password`, `/marketplace` and the home page — seven pages where a
 * signed-out visitor is not a failure but the expected case. Each of those would
 * have paid for a request that can only answer 401, and the redirect that follows
 * would have bounced a visitor off the sign-up page to the sign-in page. So nothing
 * is requested until something asks for the account, which is `WorkspaceNav` and
 * the pages that need it — the same set that fetched before, and no more.
 *
 * **This is a cache of a server fact, not a source of truth.** It is never used to
 * decide what a caller may do; every route checks the role itself. It exists so
 * that navigation and a greeting do not each pay for the same round trip.
 *
 * It is deliberately a plain context and not a store: the only state is one object
 * with a lifecycle, and a store would add indirection without adding capability.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { ApiError, apiRequest, redirectToLogin } from "./api";

/** What `GET /api/v1/auth/me` returns. */
export type Me = {
  id: string;
  email: string;
  roles: string[];
  is_active: boolean;
};

type UserState = {
  /** `null` until the first answer arrives. */
  me: Me | null;
  /** True until the first answer arrives, and during a re-read. */
  loading: boolean;
  /** A non-401 failure. A 401 redirects instead of being stored here. */
  error: unknown;
  /** Ask for the account, if nobody has. Safe to call on every render. */
  ensure: () => void;
  /** Force a re-read. Used after a mutation that can change roles. */
  refresh: () => void;
};

const UserContext = createContext<UserState | null>(null);

export function UserProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  // Nothing is requested until something asks, which is what keeps the seven
  // public pages from each paying for a request that can only answer 401.
  const [started, setStarted] = useState(false);
  const [nonce, setNonce] = useState(0);
  const live = useRef(true);

  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);

  useEffect(() => {
    if (!started) return;
    setLoading(true);
    setError(null);
    apiRequest<Me>("/api/v1/auth/me")
      .then((result) => {
        if (live.current) setMe(result);
      })
      .catch((reason: unknown) => {
        if (!live.current) return;
        // A 401 here has already been through the refresh interceptor, so the
        // session really is gone. Redirecting rather than storing the error keeps
        // a signed-out visitor from seeing a red panel about a page they cannot
        // open anyway.
        if (reason instanceof ApiError && reason.status === 401) {
          redirectToLogin();
          return;
        }
        setError(reason);
      })
      .finally(() => {
        if (live.current) setLoading(false);
      });
  }, [started, nonce]);

  // Setting an already-true value is a no-op in React, so several components can
  // each call this on mount and only the first one starts a request.
  const ensure = useCallback(() => setStarted(true), []);
  const refresh = useCallback(() => setNonce((value) => value + 1), []);

  const value = useMemo<UserState>(
    () => ({ me, loading, error, ensure, refresh }),
    [me, loading, error, ensure, refresh],
  );

  return <UserContext.Provider value={value}>{children}</UserContext.Provider>;
}

/**
 * The signed-in account.
 *
 * Throws outside a provider rather than returning a signed-out shape. A page
 * rendered outside `UserProvider` is a wiring mistake, and silently behaving as
 * though nobody is signed in would turn that mistake into a missing navigation bar
 * that nobody connects to the cause.
 *
 * **This triggers the fetch.** Calling it is the statement "this component needs
 * the account", which is why the provider can stay lazy without any page having to
 * opt in a second time.
 */
export function useUser(): UserState {
  const value = useContext(UserContext);
  if (value === null) {
    throw new Error("useUser() was called outside <UserProvider>.");
  }
  const { ensure } = value;
  useEffect(() => {
    ensure();
  }, [ensure]);
  return value;
}
