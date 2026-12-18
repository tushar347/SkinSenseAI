"use client";

import { FormEvent, useState } from "react";
import { apiRequest, Tokens } from "../../lib/api";

export default function RegisterPage() {
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const data = new FormData(event.currentTarget);
    try {
      const tokens = await apiRequest<Tokens>("/api/v1/auth/register", {
        method: "POST",
        body: JSON.stringify({
          email: data.get("email"),
          password: data.get("password"),
        }),
      });
      localStorage.setItem("skinsense_tokens", JSON.stringify(tokens));
      window.location.href = "/dashboard";
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to register");
    }
  }
  return (
    <main className="check shell">
      <a href="/">Back to SkinSense</a>
      <h1>Create your account</h1>
      <p>Your scan history and routine stay behind your account.</p>
      <form onSubmit={submit}>
        <label htmlFor="email">Email</label>
        <input id="email" name="email" type="email" required />
        <label htmlFor="password">Password</label>
        <input
          id="password"
          name="password"
          type="password"
          minLength={8}
          required
        />
        <button className="primary" type="submit">
          Create account
        </button>
      </form>
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      <p>
        <a href="/login">Already have an account?</a>
      </p>
    </main>
  );
}
