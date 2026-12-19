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

type RoutineItem = {
  product_id: string | null;
  product_name: string;
  role: string;
  action: string;
  reason_code: string;
  explanation: string;
};

type Routine = {
  morning: RoutineItem[];
  evening: RoutineItem[];
  optional: RoutineItem[];
};

function RoutineSection({
  title,
  items,
  emptyLabel,
}: {
  title: string;
  items: RoutineItem[];
  emptyLabel: string;
}) {
  return (
    <section className="section">
      <h2>{title}</h2>
      {items.length === 0 ? (
        <p className="muted">{emptyLabel}</p>
      ) : (
        <div className="history-list">
          {items.map((item, index) => (
            <Card key={`${item.role}-${item.product_name}-${index}`}>
              <div className="row-between">
                <Badge>{item.role}</Badge>
                <span className="faint">{item.action}</span>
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

export default function RoutinePage() {
  const t = useT();
  const { data, error, loading, refresh } = useResource(
    () => apiRequest<Routine>("/api/v1/routine"),
    [],
  );

  const isEmpty =
    data !== null &&
    data.morning.length === 0 &&
    data.evening.length === 0 &&
    data.optional.length === 0;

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

      {isEmpty && (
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

      {data && !isEmpty && (
        <>
          <RoutineSection
            title={t("routine.morning")}
            items={data.morning}
            emptyLabel={t("routine.nothingHere")}
          />
          <RoutineSection
            title={t("routine.evening")}
            items={data.evening}
            emptyLabel={t("routine.nothingHere")}
          />
          <RoutineSection
            title={t("routine.optionalSteps")}
            items={data.optional}
            emptyLabel={t("routine.nothingHere")}
          />
        </>
      )}

      <div className="section">
        <MascotTip>{t("routine.lede")}</MascotTip>
      </div>
    </main>
  );
}
