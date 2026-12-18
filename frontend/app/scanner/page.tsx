"use client";

import { FormEvent, useState } from "react";
import { API_URL } from "../../lib/api";

export default function ScannerPage() {
  const [result, setResult] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const raw = localStorage.getItem("skinsense_tokens");
    if (!raw) {
      window.location.href = "/login";
      return;
    }
    const form = new FormData(event.currentTarget);
    const response = await fetch(`${API_URL}/api/v1/scanner/inspect`, {
      method: "POST",
      headers: { Authorization: `Bearer ${JSON.parse(raw).access_token}` },
      body: form,
    });
    const body = await response.json();
    setResult(
      body.ocr_status === "OCR_UNAVAILABLE"
        ? "Local OCR is unavailable. You can still add a product manually."
        : body.text || "No text was found.",
    );
  }
  return (
    <main className="check shell">
      <a href="/dashboard">Back to dashboard</a>
      <h1>Product scanner</h1>
      <p>
        Try a clear product label image. Recognition remains local and optional.
      </p>
      <form onSubmit={submit}>
        <label htmlFor="image">Product image</label>
        <input
          id="image"
          name="image"
          type="file"
          accept="image/jpeg,image/png,image/webp"
          required
        />
        <button className="primary" type="submit">
          Inspect label
        </button>
      </form>
      {result && <p className="notice">{result}</p>}
    </main>
  );
}
