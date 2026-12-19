"use client";

import { useEffect, useState } from "react";
import { ApiError, apiRequest, redirectToLogin } from "../../lib/api";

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

const EMPTY: Routine = { morning: [], evening: [], optional: [] };

function RoutineSection({
  title,
  items,
}: {
  title: string;
  items: RoutineItem[];
}) {
  return (
    <section>
      <h2>{title}</h2>
      {items.length === 0 ? (
        <p>Nothing here yet.</p>
      ) : (
        <div className="history-list">
          {items.map((item) => (
            <article className="history-item" key={`${title}-${item.role}`}>
              <div>
                <span>{item.role}</span>
                <h2>{item.product_name}</h2>
                <p>{item.explanation}</p>
              </div>
              <div>
                <p>{item.action}</p>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}

export default function RoutinePage() {
  const [routine, setRoutine] = useState<Routine>(EMPTY);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    apiRequest<Routine>("/api/v1/routine")
      .then(setRoutine)
      .catch((reason) => {
        if (reason instanceof ApiError && reason.status === 401) {
          redirectToLogin();
          return;
        }
        setError(
          reason instanceof Error ? reason.message : "Unable to load routine",
        );
      })
      .finally(() => setLoading(false));
  }, []);

  const isEmpty =
    !loading &&
    routine.morning.length === 0 &&
    routine.evening.length === 0 &&
    routine.optional.length === 0;

  return (
    <main className="check shell">
      <a href="/dashboard">Back to dashboard</a>
      <h1>Your routine</h1>
      <p>
        Built only from products you already own and marked active. It is a
        cosmetic routine suggestion, not medical advice.
      </p>
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      {loading && <p>Loading routine...</p>}
      {isEmpty && (
        <p className="notice">
          No active products yet. Add products you own to build a routine.
        </p>
      )}
      <RoutineSection title="Morning" items={routine.morning} />
      <RoutineSection title="Evening" items={routine.evening} />
      <RoutineSection title="Optional" items={routine.optional} />
    </main>
  );
}
