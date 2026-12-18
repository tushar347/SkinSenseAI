"use client";

import { useEffect, useState } from "react";
import { apiRequest } from "../../lib/api";

type User = { email: string; roles: string[] };
type Scan = {
  scan_id: string;
  status: string;
  message: string;
  created_at: string;
};

export default function DashboardPage() {
  const [user, setUser] = useState<User>();
  const [scans, setScans] = useState<Scan[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    const stored = localStorage.getItem("skinsense_tokens");
    if (!stored) {
      window.location.href = "/login";
      return;
    }
    const token = JSON.parse(stored).access_token;
    Promise.all([
      apiRequest<User>("/api/v1/auth/me", {}, token),
      apiRequest<Scan[]>("/api/v1/skin/scans", {}, token),
    ])
      .then(([profile, history]) => {
        setUser(profile);
        setScans(history);
      })
      .catch((reason) =>
        setError(
          reason instanceof Error ? reason.message : "Unable to load dashboard",
        ),
      );
  }, []);
  return (
    <main className="shell">
      <nav className="nav">
        <strong>SkinSense</strong>
        <a href="/skin-check">New check</a>
      </nav>
      <section className="hero">
        <p className="eyebrow">Private workspace</p>
        <h1>{user ? `Hello, ${user.email}` : "Loading your workspace"}</h1>
        <p className="lede">
          Your screening history is for awareness and reflection, not a medical
          diagnosis.
        </p>
        <div className="actions">
          <a className="primary" href="/skin-check">
            Start a skin check
          </a>
          <a className="secondary" href="/routine">
            View routine
          </a>
        </div>
      </section>
      <section className="feature-grid">
        <article>
          <span>RECENT SCANS</span>
          <h2>{scans.length}</h2>
          <p>{scans[0]?.message ?? "No scans saved yet."}</p>
        </article>
        <article>
          <span>PROFILE</span>
          <h2>Skin profile</h2>
          <p>
            <a href="/profile">Complete your self-reported profile</a>
          </p>
        </article>
        <article>
          <span>STATUS</span>
          <h2>Local first</h2>
          <p>
            {error || "Your account data is loaded from the local backend."}
          </p>
        </article>
      </section>
    </main>
  );
}
