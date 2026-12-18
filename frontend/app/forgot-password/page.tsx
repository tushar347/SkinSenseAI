"use client";

import { FormEvent, useState } from "react";
import { apiRequest } from "../../lib/api";

export default function ForgotPasswordPage() {
  const [message, setMessage] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const result = await apiRequest<{ message: string; reset_token?: string }>(
      "/api/v1/auth/forgot-password",
      { method: "POST", body: JSON.stringify({ email: data.get("email") }) },
    );
    setMessage(
      result.reset_token
        ? `${result.message} Token: ${result.reset_token}`
        : result.message,
    );
  }
  return (
    <main className="check shell">
      <a href="/login">Back to login</a>
      <h1>Reset your password</h1>
      <p>
        Local development returns a reset token. Production should use an email
        adapter.
      </p>
      <form onSubmit={submit}>
        <label htmlFor="email">Email</label>
        <input id="email" name="email" type="email" required />
        <button className="primary" type="submit">
          Request reset
        </button>
      </form>
      {message && <p className="notice">{message}</p>}
    </main>
  );
}
