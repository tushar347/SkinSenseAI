"use client";

import { FormEvent, useState } from "react";
import { apiRequest } from "../../lib/api";

export default function ResetPasswordPage() {
  const [message, setMessage] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const result = await apiRequest<{ success: boolean }>(
      "/api/v1/auth/reset-password",
      {
        method: "POST",
        body: JSON.stringify({
          token: data.get("token"),
          password: data.get("password"),
        }),
      },
    );
    setMessage(
      result.success
        ? "Password changed. You can sign in now."
        : "Password reset failed.",
    );
  }
  return (
    <main className="check shell">
      <a href="/login">Back to login</a>
      <h1>Choose a new password</h1>
      <form onSubmit={submit}>
        <label htmlFor="token">Reset token</label>
        <input id="token" name="token" required />
        <label htmlFor="password">New password</label>
        <input
          id="password"
          name="password"
          type="password"
          minLength={8}
          required
        />
        <button className="primary" type="submit">
          Change password
        </button>
      </form>
      {message && <p className="notice">{message}</p>}
    </main>
  );
}
