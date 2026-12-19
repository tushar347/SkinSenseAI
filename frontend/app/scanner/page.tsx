"use client";

import { FormEvent, useState } from "react";
import { ApiError, apiUpload, redirectToLogin } from "../../lib/api";

type InspectResult = { ocr_status?: string; text?: string };

export default function ScannerPage() {
  const [result, setResult] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    try {
      const body = await apiUpload<InspectResult>(
        "/api/v1/scanner/inspect",
        form,
      );
      setResult(
        body.ocr_status === "OCR_UNAVAILABLE"
          ? "Local OCR is unavailable. You can still add a product manually."
          : body.text || "No text was found.",
      );
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        redirectToLogin();
        return;
      }
      setResult(
        reason instanceof Error ? reason.message : "The label could not be read.",
      );
    }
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
