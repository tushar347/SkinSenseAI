"use client";

import { apiRequest } from "../../lib/api";
import { useT } from "../../lib/i18n";
import { useResource } from "../../lib/useResource";
import { WorkspaceNav } from "../../components/WorkspaceNav";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  Loading,
  MascotTip,
} from "../../components/ui";

type Step = {
  product_id: string;
  product_name: string;
  role: string;
  period: string;
  layer_position: number;
  weekdays: string[];
  verdict: string;
  explanation: string;
};

type Conflict = {
  ingredient_a: string;
  ingredient_b: string;
  rule_code: string;
  notes: string | null;
  source: string | null;
  confidence: string;
  product_a: string;
  product_b: string;
  reviewed: boolean;
  enforced: boolean;
};

type Unplaced = {
  product_id: string;
  product_name: string;
  role: string | null;
  verdict: string;
  reason_code: string;
  explanation: string;
  conflict: Conflict | null;
};

type MissingSignal = { signal: string; reason: string };

type Routine = {
  morning: Step[];
  evening: Step[];
  unplaced_products: Unplaced[];
  enforced_conflicts: Conflict[];
  unreviewed_conflicts: Conflict[];
  missing_roles: string[];
  missing_signals: MissingSignal[];
  notes: string[];
  not_medical_advice: string;
};

/**
 * The three things a routine says, in the order a person needs them.
 *
 * The order is deliberate and is the reason this page is not a single list. The
 * placed steps come first because that is what the reader came for. The products
 * that were *not* placed come next, because a product that silently vanished
 * from a routine reads as a verdict on it — and for most products the reason is
 * `INSUFFICIENT_EVIDENCE`, which is a statement that nothing is known, not that
 * anything is wrong. The conflicts come last because they are the detail behind
 * a placement decision the reader has already seen.
 */
function StepSection({
  title,
  steps,
  emptyLabel,
  everyDayLabel,
}: {
  title: string;
  steps: Step[];
  emptyLabel: string;
  everyDayLabel: string;
}) {
  return (
    <section className="section">
      <h2>{title}</h2>
      {steps.length === 0 ? (
        <p className="muted">{emptyLabel}</p>
      ) : (
        <div className="history-list">
          {steps.map((step) => (
            <Card key={`${step.period}-${step.product_id}`}>
              <div className="row-between">
                <Badge>{step.role}</Badge>
                <span className="faint">
                  {step.weekdays.length > 0
                    ? step.weekdays.join(", ")
                    : everyDayLabel}
                </span>
              </div>
              <h3>{step.product_name}</h3>
              <p className="muted">{step.explanation}</p>
            </Card>
          ))}
        </div>
      )}
    </section>
  );
}

/**
 * A product that is not in the routine, and why.
 *
 * The reason code is shown next to the product rather than hidden behind an
 * expansion. `INSUFFICIENT_EVIDENCE` in particular must be visible without a
 * click, because it is the answer for most products today — the knowledge base
 * ships empty — and a reader who has to expand something to discover that
 * nothing is known will read the collapsed row as a rejection.
 */
function UnplacedSection({
  title,
  items,
  emptyLabel,
}: {
  title: string;
  items: Unplaced[];
  emptyLabel: string;
}) {
  return (
    <section className="section">
      <h2>{title}</h2>
      {items.length === 0 ? (
        <p className="muted">{emptyLabel}</p>
      ) : (
        <div className="history-list">
          {items.map((item) => (
            <Card key={item.product_id}>
              <div className="row-between">
                <Badge>{item.reason_code}</Badge>
                {item.role && <span className="faint">{item.role}</span>}
              </div>
              <h3>{item.product_name}</h3>
              <p className="muted">{item.explanation}</p>
            </Card>
          ))}
        </div>
      )}
    </section>
  );
}

/**
 * The pairings the knowledge base has something to say about.
 *
 * `reviewed` decides which of the two sub-sections a row lands in, and the
 * distinction is the point: an enforced row stopped a step and names its source,
 * while an unreviewed row is a pairing the system has heard of and cannot back
 * up. Showing them in one list with a badge would blur that, and blurring it in
 * the reassuring direction — making an unsourced rule look like a sourced one —
 * is the failure this section exists to avoid.
 */
function ConflictSection({
  title,
  items,
  emptyLabel,
  noSourceLabel,
}: {
  title: string;
  items: Conflict[];
  emptyLabel: string;
  noSourceLabel: string;
}) {
  return (
    <section className="section">
      <h2>{title}</h2>
      {items.length === 0 ? (
        <p className="muted">{emptyLabel}</p>
      ) : (
        <div className="history-list">
          {items.map((item, index) => (
            <Card key={`${item.rule_code}-${item.product_a}-${item.product_b}-${index}`}>
              <div className="row-between">
                <Badge>{item.rule_code}</Badge>
                <span className="faint">{item.confidence}</span>
              </div>
              <h3>
                {item.ingredient_a} + {item.ingredient_b}
              </h3>
              <p className="muted">
                {item.source
                  ? `${item.source} (${item.confidence})`
                  : noSourceLabel}
              </p>
            </Card>
          ))}
        </div>
      )}
    </section>
  );
}

export default function RoutinePage() {
  const t = useT();
  const { data, error, loading, refresh } = useResource(
    () => apiRequest<Routine>("/api/v1/routine"),
    [],
  );

  // An empty routine is not the same as an empty cabinet. `unplaced_products`
  // tells the two apart: a user who owns three products and sees no steps has a
  // reason on screen, while a user who owns nothing has nothing to explain.
  const hasNothingOwned =
    data !== null &&
    data.morning.length === 0 &&
    data.evening.length === 0 &&
    data.unplaced_products.length === 0;

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("nav.routine")}</p>
      <h1>{t("routine.title")}</h1>
      <p className="lede">{t("routine.lede")}</p>

      {loading && <Loading label={t("routine.loadingRoutine")} cards={2} />}
      {error !== null && (
        <ErrorState
          error={error}
          onRetry={refresh}
          title={t("routine.loadFailed")}
        />
      )}

      {hasNothingOwned && (
        <div className="section">
          <EmptyState
            title={t("routine.emptyTitle")}
            body={t("routine.emptyBody")}
            action={
              <a className="primary" href="/scanner">
                {t("routine.addProducts")}
              </a>
            }
          />
        </div>
      )}

      {data && !hasNothingOwned && (
        <>
          <StepSection
            title={t("routine.morning")}
            steps={data.morning}
            emptyLabel={t("routine.nothingHere")}
            everyDayLabel={t("routine.everyDay")}
          />
          <StepSection
            title={t("routine.evening")}
            steps={data.evening}
            emptyLabel={t("routine.nothingHere")}
            everyDayLabel={t("routine.everyDay")}
          />
          <UnplacedSection
            title={t("routine.notPlaced")}
            items={data.unplaced_products}
            emptyLabel={t("routine.everythingPlaced")}
          />
          <ConflictSection
            title={t("routine.conflictsEnforced")}
            items={data.enforced_conflicts}
            emptyLabel={t("routine.noEnforcedConflicts")}
            noSourceLabel={t("routine.noSource")}
          />
          <ConflictSection
            title={t("routine.conflictsUnreviewed")}
            items={data.unreviewed_conflicts}
            emptyLabel={t("routine.noUnreviewedConflicts")}
            noSourceLabel={t("routine.noSource")}
          />

          {data.missing_roles.length > 0 && (
            <section className="section">
              <h2>{t("routine.missingRoles")}</h2>
              <p className="muted">{t("routine.missingRolesBody")}</p>
              <div className="row">
                {data.missing_roles.map((role) => (
                  <Badge key={role}>{role}</Badge>
                ))}
              </div>
            </section>
          )}

          {data.missing_signals.length > 0 && (
            <section className="section">
              <h2>{t("routine.notUsed")}</h2>
              {data.missing_signals.map((signal) => (
                <p key={signal.signal} className="muted">
                  {signal.reason}
                </p>
              ))}
            </section>
          )}

          {data.notes.length > 0 && (
            <section className="section">
              {data.notes.map((note, index) => (
                <p key={index} className="muted">
                  {note}
                </p>
              ))}
            </section>
          )}
        </>
      )}

      <div className="section">
        <MascotTip>
          {data ? data.not_medical_advice : t("routine.lede")}
        </MascotTip>
      </div>
    </main>
  );
}
