"use client";

import { FormEvent, useEffect, useState } from "react";
import { ApiError, apiRequest, redirectToLogin } from "../../lib/api";

export default function ProfilePage() {
  const [message, setMessage] = useState("");
  const [profile, setProfile] = useState({
    skin_type_self_reported: "",
    primary_concerns: [] as string[],
    sensitivity_self_reported: "",
    routine_preference: "",
    budget_range: "",
    notes: "",
  });
  useEffect(() => {
    apiRequest<typeof profile>("/api/v1/skin/profile")
      .then(setProfile)
      .catch((reason) => {
        if (reason instanceof ApiError && reason.status === 401) {
          redirectToLogin();
          return;
        }
        setMessage("Sign in to edit your profile.");
      });
  }, []);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    try {
      const result = await apiRequest<typeof profile>("/api/v1/skin/profile", {
        method: "PUT",
        body: JSON.stringify({
          ...profile,
          skin_type_self_reported: data.get("skin_type"),
          primary_concerns: String(data.get("concerns") ?? "")
            .split(",")
            .map((item) => item.trim())
            .filter(Boolean),
          sensitivity_self_reported: data.get("sensitivity"),
          routine_preference: data.get("preference"),
          budget_range: data.get("budget"),
          notes: data.get("notes"),
        }),
      });
      setProfile(result);
      setMessage("Profile saved.");
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Profile could not be saved.",
      );
    }
  }
  return (
    <main className="check shell">
      <a href="/dashboard">Back to dashboard</a>
      <h1>Your skin profile</h1>
      <p>
        These are self-reported preferences and observations, not clinical
        findings.
      </p>
      <form onSubmit={submit}>
        <label htmlFor="skin_type">Skin type</label>
        <input
          id="skin_type"
          name="skin_type"
          defaultValue={profile.skin_type_self_reported}
        />
        <label htmlFor="concerns">Concerns, separated by commas</label>
        <input
          id="concerns"
          name="concerns"
          defaultValue={profile.primary_concerns.join(", ")}
        />
        <label htmlFor="sensitivity">Sensitivity</label>
        <input
          id="sensitivity"
          name="sensitivity"
          defaultValue={profile.sensitivity_self_reported}
        />
        <label htmlFor="preference">Routine preference</label>
        <input
          id="preference"
          name="preference"
          defaultValue={profile.routine_preference}
        />
        <label htmlFor="budget">Budget range</label>
        <input id="budget" name="budget" defaultValue={profile.budget_range} />
        <label htmlFor="notes">Notes</label>
        <input id="notes" name="notes" defaultValue={profile.notes} />
        <button className="primary" type="submit">
          Save profile
        </button>
      </form>
      {message && <p className="notice">{message}</p>}
    </main>
  );
}
