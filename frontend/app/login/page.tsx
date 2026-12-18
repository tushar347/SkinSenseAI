"use client";

import { FormEvent, useState } from "react";
import { apiRequest, Tokens } from "../../lib/api";

export default function LoginPage() {
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const data = new FormData(event.currentTarget);
    try {
      const tokens = await apiRequest<Tokens>("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({
          email: data.get("email"),
          password: data.get("password"),
        }),
      });
      localStorage.setItem("skinsense_tokens", JSON.stringify(tokens));
      window.location.href = "/dashboard";
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to sign in");
    }
  }
  return (
    <main className="check shell">
      <a href="/">Back to SkinSense</a>
      <h1>Welcome back</h1>
      <p>Sign in to view your private profile, scans, and routine.</p>
      <form onSubmit={submit}>
        <label htmlFor="email">Email</label>
        <input id="email" name="email" type="email" required />
        <label htmlFor="password">Password</label>
        <input id="password" name="password" type="password" required />
        <button className="primary" type="submit">
          Sign in
        </button>
      </form>
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      <p>
        <a href="/register">Create an account</a>
      </p>
    </main>
  );
}
