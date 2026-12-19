"use client";

import { useEffect, useState } from "react";
import { ApiError, apiRequest, redirectToLogin } from "../../lib/api";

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
    Promise.all([
      apiRequest<User>("/api/v1/auth/me"),
      apiRequest<Scan[]>("/api/v1/skin/scans"),
    ])
      .then(([profile, history]) => {
        setUser(profile);
        setScans(history);
      })
      .catch((reason) => {
        if (reason instanceof ApiError && reason.status === 401) {
          redirectToLogin();
          return;
        }
        setError(
          reason instanceof Error ? reason.message : "Unable to load dashboard",
        );
      });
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
          <span>SECURITY</span>
          <h2>Signed-in devices</h2>
          <p>
            <a href="/sessions">Review and sign out devices</a>
          </p>
          <p>
            <a href="/security">Two-factor authentication</a>
          </p>
          <p>
            <a href="/verification">Verify your email and phone</a>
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
