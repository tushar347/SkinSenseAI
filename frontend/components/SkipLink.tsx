"use client";

import { useT } from "../lib/i18n";

/**
 * The skip link.
 *
 * It is a client component for one reason: the label is translated, and the root
 * layout is a server component with no access to the i18n context. Splitting it
 * out means the very first thing a keyboard user reaches is in their language
 * rather than always in English.
 */
export function SkipLink() {
  const t = useT();
  return (
    <a className="skip-link" href="#main">
      {t("common.skipToContent")}
    </a>
  );
}
