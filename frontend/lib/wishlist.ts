"use client";

/**
 * Saved products, kept in this browser.
 *
 * Deliberately not a server feature yet: there is no wishlist table and no
 * endpoint, and inventing one for M2 would mean a migration and an API that M4
 * would have to reshape once the catalog grows variants and stock. A device-local
 * list is honest about what it is, needs no schema, and the page says so.
 *
 * It is *not* a place for anything sensitive. It holds product ids from the
 * public catalog, which is why `localStorage` is acceptable here when it was not
 * acceptable for tokens.
 */

import { useCallback, useEffect, useState } from "react";

const STORAGE_KEY = "skinsense.wishlist";

function read(): string[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((item): item is string => typeof item === "string");
  } catch {
    // A corrupt or unreadable value must not break the page. An empty list is
    // the correct answer to "we cannot read the saved list".
    return [];
  }
}

function write(ids: string[]): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(ids));
  } catch {
    // Quota or private mode. The in-memory state still works for this visit.
  }
}

/** Notifies other components in the same tab, which `storage` events do not. */
const listeners = new Set<() => void>();

export function useWishlist() {
  const [ids, setIds] = useState<string[]>([]);

  // After mount, not during render: the server cannot know what is in this
  // browser's storage, and rendering the saved list on the server would
  // disagree with the client's first render.
  useEffect(() => {
    const sync = () => setIds(read());
    sync();
    listeners.add(sync);
    // `storage` fires in *other* tabs; `listeners` covers this one.
    window.addEventListener("storage", sync);
    return () => {
      listeners.delete(sync);
      window.removeEventListener("storage", sync);
    };
  }, []);

  const toggle = useCallback((id: string) => {
    const current = read();
    const next = current.includes(id)
      ? current.filter((item) => item !== id)
      : [...current, id];
    write(next);
    setIds(next);
    for (const listener of listeners) listener();
  }, []);

  const has = useCallback((id: string) => ids.includes(id), [ids]);

  return { ids, has, toggle };
}
