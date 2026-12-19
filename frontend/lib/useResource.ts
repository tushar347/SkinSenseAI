"use client";

/**
 * One hook for the load-once pattern that every data page here repeats.
 *
 * The pages it replaces each wrote their own `useEffect` + `useState` trio and
 * each got a slightly different set of details right: one forgot the cleanup
 * flag and would set state on an unmounted component, one showed the error and
 * the loading text at the same time, one left a 401 as a red banner. Routing it
 * through one place means the details are right once.
 *
 * `refresh` exists because several pages need to re-read after a mutation —
 * deleting a scan, approving a seller — and re-running the effect by hand is
 * how the stale-list bugs appear.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, redirectToLogin } from "./api";

export type Resource<T> = {
  data: T | null;
  error: unknown;
  loading: boolean;
  /** Re-run the loader. Stable, so it is safe in a dependency array. */
  refresh: () => void;
};

export function useResource<T>(
  load: () => Promise<T>,
  deps: readonly unknown[] = [],
): Resource<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [nonce, setNonce] = useState(0);

  // The loader is usually an inline arrow, so it changes identity on every
  // render and cannot be a dependency. Holding it in a ref keeps the effect
  // driven by `deps` alone, which is what the caller actually meant.
  const loadRef = useRef(load);
  loadRef.current = load;

  useEffect(() => {
    let live = true;
    setLoading(true);
    setError(null);
    loadRef
      .current()
      .then((result) => {
        if (live) setData(result);
      })
      .catch((reason: unknown) => {
        if (!live) return;
        // A 401 is not an error the user can act on — the session is simply
        // gone — so it redirects instead of rendering a red panel.
        if (reason instanceof ApiError && reason.status === 401) {
          redirectToLogin();
          return;
        }
        setError(reason);
      })
      .finally(() => {
        if (live) setLoading(false);
      });
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, nonce]);

  const refresh = useCallback(() => setNonce((value) => value + 1), []);

  return { data, error, loading, refresh };
}
