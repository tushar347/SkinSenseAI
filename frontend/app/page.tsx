export default function HomePage() {
  return (
    <main className="shell">
      <nav className="nav">
        <strong>SkinSense</strong>
        <span>Research-aware skin care</span>
      </nav>
      <section className="hero">
        <p className="eyebrow">Skin awareness, grounded in evidence</p>
        <h1>A calmer way to understand what your skin is showing.</h1>
        <p className="lede">
          Upload a guided photo, review image quality, and receive an
          uncertainty-aware screening result. SkinSense is not a medical
          diagnosis.
        </p>
        <div className="actions">
          <a className="primary" href="/skin-check">
            Start a skin check
          </a>
          <a className="secondary" href="/about">
            Learn about the research
          </a>
        </div>
      </section>
      <section className="feature-grid" aria-label="SkinSense principles">
        <article>
          <span>01</span>
          <h2>Quality first</h2>
          <p>
            Images are checked for focus, lighting, and usable resolution before
            screening.
          </p>
        </article>
        <article>
          <span>02</span>
          <h2>Honest uncertainty</h2>
          <p>
            Low-confidence results can abstain instead of presenting a
            definitive diagnosis.
          </p>
        </article>
        <article>
          <span>03</span>
          <h2>Local by design</h2>
          <p>
            The development workflow can run without Ollama, weather, or payment
            APIs.
          </p>
        </article>
      </section>
    </main>
  );
}
