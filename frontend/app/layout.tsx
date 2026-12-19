import type { Metadata } from "next";
import { I18nProvider } from "../lib/i18n";
import { UserProvider } from "../lib/user";
import { SkipLink } from "../components/SkipLink";
import "./styles.css";

export const metadata: Metadata = {
  title: "SkinSense AI",
  description: "An uncertainty-aware skin awareness workspace.",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    // `lang` starts as "en" and is corrected by `I18nProvider` once the stored
    // preference is known. It cannot be right on the first paint without a
    // cookie and a middleware, and a wrong value for one frame is better than a
    // hydration mismatch. `suppressHydrationWarning` covers the case where the
    // stored language is Bangla and the client updates this attribute before
    // React has finished hydrating.
    <html lang="en" suppressHydrationWarning>
      <body>
        <I18nProvider>
          {/* One `/auth/me` per page load, shared by the nav and by any page that
              needs the account. It is a cache, not a gate: every route still
              checks the role server-side. */}
          <UserProvider>
            <SkipLink />
            <div id="main" tabIndex={-1}>
              {children}
            </div>
          </UserProvider>
        </I18nProvider>
      </body>
    </html>
  );
}
