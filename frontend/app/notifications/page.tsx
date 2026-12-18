"use client";

import { useEffect, useState } from "react";
import { apiRequest } from "../../lib/api";

export default function NotificationsPage() {
  const [items, setItems] = useState<{ title: string; body: string }[]>([]);
  useEffect(() => {
    const raw = localStorage.getItem("skinsense_tokens");
    if (raw)
      apiRequest<typeof items>(
        "/api/v1/notifications",
        {},
        JSON.parse(raw).access_token,
      )
        .then(setItems)
        .catch(() => undefined);
  }, []);
  return (
    <main className="shell">
      <a href="/dashboard">Back to dashboard</a>
      <h1>Notifications</h1>
      {items.map((item, index) => (
        <article className="history-item" key={index}>
          <div>
            <h2>{item.title}</h2>
            <p>{item.body}</p>
          </div>
        </article>
      ))}
      {items.length === 0 && <p className="notice">No notifications yet.</p>}
    </main>
  );
}
