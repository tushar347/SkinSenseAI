"use client";

import { useEffect, useState } from "react";
import { apiRequest } from "../../lib/api";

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
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [models, setModels] = useState<Model[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    const raw = localStorage.getItem("skinsense_tokens");
    if (!raw) {
      window.location.href = "/login";
      return;
    }
    const token = JSON.parse(raw).access_token;
    Promise.all([
      apiRequest<Dataset[]>("/api/v1/research/datasets", {}, token),
      apiRequest<Model[]>("/api/v1/research/models", {}, token),
    ])
      .then(([datasetResult, modelResult]) => {
        setDatasets(datasetResult);
        setModels(modelResult);
      })
      .catch((reason) =>
        setError(
          reason instanceof Error
            ? reason.message
            : "Research access is unavailable",
        ),
      );
  }, []);
  return (
    <main className="shell">
      <a href="/dashboard">Back to dashboard</a>
      <p className="eyebrow">Research workspace</p>
      <h1>Evidence before certainty.</h1>
      <p className="lede">
        Registry metadata is visible here; private user scan images are not
        exposed.
      </p>
      {error && <p className="notice">{error}</p>}
      <section className="feature-grid">
        {datasets.map((dataset) => (
          <article key={dataset.id}>
            <span>DATASET</span>
            <h2>{dataset.name}</h2>
            <p>
              {dataset.sample_count} registered samples · {dataset.version}
            </p>
            <p>{dataset.license || "License not specified"}</p>
            <small>
              Research: {dataset.research_allowed ? "allowed" : "restricted"} ·
              Commercial training:{" "}
              {dataset.commercial_training_allowed ? "allowed" : "not allowed"}
            </small>
          </article>
        ))}
      </section>
      <h2>Model registry</h2>
      <section className="feature-grid">
        {models.map((model) => (
          <article key={model.id}>
            <span>{model.status}</span>
            <h2>{model.name}</h2>
            <p>
              {model.architecture} · {model.version}
            </p>
            <p>
              {Object.keys(model.metrics).length
                ? JSON.stringify(model.metrics)
                : "Model has not yet been evaluated."}
            </p>
          </article>
        ))}
      </section>
    </main>
  );
}
