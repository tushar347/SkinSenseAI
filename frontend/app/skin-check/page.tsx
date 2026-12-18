"use client";

import { useState } from "react";

export default function SkinCheckPage() {
  const [message, setMessage] = useState("");
  async function submit(form: FormData) {
    const image = form.get("image");
    if (!(image instanceof File) || image.size === 0) {
      setMessage("Choose a JPEG, PNG, or WebP image first.");
      return;
    }
    const response = await fetch(
      `${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/api/v1/skin/scan`,
      { method: "POST", body: form },
    );
    const body = await response.json();
    setMessage(
      body.message ?? body.error?.message ?? "The scan could not be completed.",
    );
  }
  return (
    <main className="check shell">
      <a href="/">Back to SkinSense</a>
      <h1>Guided skin check</h1>
      <p>
        Use a clear, well-lit image. This development flow may return a mock
        result until an evaluated model is configured.
      </p>
      <form action={submit}>
        <label htmlFor="image">Skin image</label>
        <input
          id="image"
          name="image"
          type="file"
          accept="image/jpeg,image/png,image/webp"
          required
        />
        <button className="primary" type="submit">
          Review image
        </button>
      </form>
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
    </main>
  );
}
