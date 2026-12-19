"use client";

/**
 * The shared building blocks every customer page is made of.
 *
 * The point of having them here rather than inline in each page is the states,
 * not the markup. A page that hand-rolls its loading branch will forget the
 * `aria-live` region or the reduced-motion-safe skeleton one time out of ten;
 * a component cannot forget. Every data-driven page in M2 renders exactly three
 * states — loading, error, empty — and all three come from this file.
 *
 * Nothing here fetches anything. These are presentational; the page owns its
 * data, which keeps the error handling in one place per page instead of spread
 * across the component tree.
 */

import type { ReactNode } from "react";
import { ApiError, redirectToLogin } from "../lib/api";
import { useT } from "../lib/i18n";

/* --- Skeletons -------------------------------------------------------------- */

export function Skeleton({ className = "" }: { className?: string }) {
  return <span className={`skeleton ${className}`.trim()} aria-hidden="true" />;
}

/** A card-shaped placeholder, for lists whose real content is cards. */
export function SkeletonCard() {
  return <Skeleton className="skeleton-card" />;
}

/**
 * The loading state. `role="status"` plus an off-screen sentence is what tells a
 * screen reader the page is working; the shimmer alone says nothing to anybody
 * who is not looking at it.
 */
export function Loading({ label, cards = 0 }: { label: string; cards?: number }) {
  return (
    <div className="stack-tight" role="status" aria-live="polite">
      <span className="visually-hidden">{label}</span>
      {cards > 0 ? (
        Array.from({ length: cards }, (_, index) => (
          <SkeletonCard key={index} />
        ))
      ) : (
        <>
          <Skeleton className="skeleton-title" />
          <Skeleton className="skeleton-line" />
          <Skeleton className="skeleton-line" />
          <Skeleton className="skeleton-line short" />
        </>
      )}
    </div>
  );
}

/* --- Empty and error -------------------------------------------------------- */

export function EmptyState({
  title,
  body,
  action,
}: {
  title: string;
  body: string;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <h2>{title}</h2>
      <p>{body}</p>
      {action}
    </div>
  );
}

/**
 * The error state.
 *
 * A 401 is not an error the user can act on — their session is simply gone — so
 * it sends them to sign in instead of showing a red panel about a problem they
 * cannot fix. Everything else is shown, because an error the user cannot see is
 * an error they will report as "the page is blank".
 */
export function ErrorState({
  error,
  onRetry,
  title,
}: {
  error: unknown;
  onRetry?: () => void;
  /** Defaults to the translated `common.errorTitle`; pages override it. */
  title?: string;
}) {
  const t = useT();
  if (error instanceof ApiError && error.status === 401) {
    redirectToLogin();
    return null;
  }
  const message =
    error instanceof Error ? error.message : t("common.errorBody");
  return (
    <div className="error-state" role="alert">
      <h2>{title ?? t("common.errorTitle")}</h2>
      <p>{message}</p>
      {onRetry && (
        <button type="button" className="secondary btn-small" onClick={onRetry}>
          {t("common.tryAgain")}
        </button>
      )}
    </div>
  );
}

/* --- The medical notice ----------------------------------------------------- */

/**
 * "Not a medical diagnosis."
 *
 * This is the one piece of copy that appears on every skin result, and the
 * product rule is that it is never optional. Putting it in a component rather
 * than a paragraph in each page means a new result page cannot ship without it,
 * because the page that shows a result calls this.
 */
export function MedicalNotice({ children }: { children?: ReactNode }) {
  const t = useT();
  return (
    <p className="notice notice-medical">
      <span aria-hidden="true">&#9888;&#65039;</span>
      <span>
        <strong>{t("medical.title")}</strong>{" "}
        {children ?? t("medical.body")}
      </span>
    </p>
  );
}

/* --- Small pieces ----------------------------------------------------------- */

export function Badge({
  tone = "default",
  children,
}: {
  tone?: "default" | "ok" | "warn" | "danger" | "mock";
  children: ReactNode;
}) {
  const suffix = tone === "default" ? "" : ` badge-${tone}`;
  return <span className={`badge${suffix}`}>{children}</span>;
}

/** The badge that marks a value produced by a mock adapter. */
export function MockBadge() {
  const t = useT();
  return <Badge tone="mock">{t("common.sampleData")}</Badge>;
}

export function Card({
  children,
  tone = "plain",
  interactive = false,
  className = "",
}: {
  children: ReactNode;
  tone?: "plain" | "blush" | "lavender" | "quiet";
  interactive?: boolean;
  className?: string;
}) {
  const classes = ["card"];
  if (tone === "blush") classes.push("card-blush");
  if (tone === "lavender") classes.push("card-lavender");
  if (tone === "quiet") classes.push("card-quiet");
  if (interactive) classes.push("card-interactive");
  if (className) classes.push(className);
  return <div className={classes.join(" ")}>{children}</div>;
}

/** A labelled value, used all over the result and order pages. */
export function Field({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <div className="field">
      <span className="faint">{label}</span>
      <span>{children}</span>
    </div>
  );
}

/**
 * A horizontal confidence bar.
 *
 * The number is in the label rather than only in the bar, because a bar alone
 * cannot be read by a screen reader and is hard to read for anybody when the
 * difference that matters is between 0.48 and 0.52.
 */
export function Meter({ label, value }: { label: string; value: number }) {
  const percent = Math.round(Math.min(1, Math.max(0, value)) * 100);
  return (
    <div className="stack-tight">
      <div className="row-between">
        <span>{label}</span>
        <span className="faint">{percent}%</span>
      </div>
      <div
        className="meter"
        role="meter"
        aria-valuenow={percent}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={label}
      >
        <span style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}

/** The assistant placeholder. Abstract on purpose — see the CSS. */
export function Mascot({ small = false }: { small?: boolean }) {
  return (
    <span
      className={small ? "mascot mascot-small" : "mascot"}
      aria-hidden="true"
    />
  );
}

/** A mascot with a line of text beside it, for tips and empty states. */
export function MascotTip({ children }: { children: ReactNode }) {
  return (
    <div className="mascot-row">
      <Mascot small />
      <p className="muted">{children}</p>
    </div>
  );
}

/** A multi-step progress strip, used by onboarding and checkout. */
export function Steps({
  items,
  current,
}: {
  items: string[];
  current: number;
}) {
  return (
    <ol className="steps">
      {items.map((item, index) => (
        <li key={item} aria-current={index === current ? "step" : undefined}>
          {item}
        </li>
      ))}
    </ol>
  );
}
