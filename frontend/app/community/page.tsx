"use client";

import { useEffect, useState } from "react";
import { apiRequest } from "../../lib/api";

type Post = { id: string; title: string; body: string; category: string };
export default function CommunityPage() {
  const [posts, setPosts] = useState<Post[]>([]);
  useEffect(() => {
    apiRequest<Post[]>("/api/v1/community/posts")
      .then(setPosts)
      .catch(() => undefined);
  }, []);
  return (
    <main className="shell">
      <a href="/dashboard">Back to dashboard</a>
      <p className="eyebrow">Community</p>
      <h1>Learn together, carefully.</h1>
      <p className="lede">
        Community posts are user-generated and are not professional medical
        advice.
      </p>
      <section className="feature-grid">
        {posts.map((post) => (
          <article key={post.id}>
            <span>{post.category}</span>
            <h2>{post.title}</h2>
            <p>{post.body}</p>
            <small>
              Report unsafe or misleading advice through the moderation flow.
            </small>
          </article>
        ))}
      </section>
      {posts.length === 0 && <p className="notice">No community posts yet.</p>}
    </main>
  );
}
