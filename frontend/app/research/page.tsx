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

type Dataset = {
  id: string;
  name: string;
  version: string;
  sample_count: number;
  license?: string;
  research_allowed: boolean;
  commercial_training_allowed: boolean;
  notes?: string;
};

type Model = {
  id: string;
  name: string;
  version: string;
  architecture: string;
  dataset: string;
  status: string;
  metrics: Record<string, unknown>;
};

export default function ResearchPage() {
  const t = useT();
  const { data, error, loading, refresh } = useResource(async () => {
    const [datasets, models] = await Promise.all([
      apiRequest<Dataset[]>("/api/v1/research/datasets"),
      apiRequest<Model[]>("/api/v1/research/models"),
    ]);
    return { datasets, models };
  }, []);

  return (
    <main className="shell">
      <WorkspaceNav />
      <p className="eyebrow">{t("research.eyebrow")}</p>
      <h1>{t("research.title")}</h1>
      <p className="lede">{t("research.lede")}</p>

      {loading && <Loading label={t("common.loading")} cards={2} />}
      {error !== null && (
        <ErrorState
          error={error}
          onRetry={refresh}
          title={t("research.loadFailed")}
        />
      )}

      {data && (
        <>
          <section className="section">
            <h2>{t("research.datasets")}</h2>
            {data.datasets.length === 0 ? (
              <EmptyState
                title={t("research.datasets")}
                body={t("research.emptyDatasets")}
              />
            ) : (
              <div className="grid grid-3">
                {data.datasets.map((dataset) => (
                  <Card key={dataset.id} className="stack-tight">
                    <div className="row-between">
                      <Badge>{dataset.version}</Badge>
                      <span className="faint">
                        {dataset.sample_count} {t("research.samples")}
                      </span>
                    </div>
                    <h3>{dataset.name}</h3>
                    <p className="muted">
                      {dataset.license || t("research.licenseUnknown")}
                    </p>
                    <p className="faint">
                      {t("research.researchAllowed")}:{" "}
                      {dataset.research_allowed
                        ? t("research.allowed")
                        : t("research.restricted")}
                    </p>
                    <p className="faint">
                      {t("research.commercialAllowed")}:{" "}
                      {dataset.commercial_training_allowed
                        ? t("research.allowed")
                        : t("research.notAllowed")}
                    </p>
                  </Card>
                ))}
              </div>
            )}
          </section>

          <section className="section">
            <h2>{t("research.models")}</h2>
            {data.models.length === 0 ? (
              <EmptyState
                title={t("research.models")}
                body={t("research.emptyModels")}
              />
            ) : (
              <div className="grid grid-3">
                {data.models.map((model) => (
                  <Card key={model.id} className="stack-tight">
                    <div className="row-between">
                      <Badge tone={model.status === "ACTIVE" ? "ok" : "default"}>
                        {model.status}
                      </Badge>
                      <span className="faint">{model.version}</span>
                    </div>
                    <h3>{model.name}</h3>
                    <p className="muted">{model.architecture}</p>
                    <p className="muted">
                      {Object.keys(model.metrics).length
                        ? JSON.stringify(model.metrics)
                        : t("research.noMetrics")}
                    </p>
                  </Card>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      <div className="section">
        <MascotTip>{t("research.registryNote")}</MascotTip>
      </div>
    </main>
  );
}
