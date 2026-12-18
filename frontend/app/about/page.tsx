import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "About the research | SkinSense AI",
  description:
    "What SkinSense AI does, how it handles uncertainty, and what it is not.",
};

const PRINCIPLES = [
  {
    title: "Quality before screening",
    body: "Every image is checked for usable resolution, lighting and focus before a model sees it. A retake request is a valid outcome, not a failure.",
  },
  {
    title: "Uncertainty is reported, not hidden",
    body: "When the top scores are too close or too low, the system abstains and says so instead of presenting a confident answer.",
  },
  {
    title: "Not a medical diagnosis",
    body: "Results describe visible image characteristics. They do not replace a dermatologist, and no result on this site should be read as a clinical finding.",
  },
  {
    title: "Privacy by design",
    body: "Skin photos are sensitive. Analysis needs explicit consent, images are not kept unless you separately allow history, and there is no face recognition or identity matching.",
  },
];

export default function AboutPage() {
  return (
    <main className="check shell">
      <a href="/">Back to SkinSense</a>
      <p className="eyebrow">About the research</p>
      <h1>What this tool does, and what it does not.</h1>
      <p className="lede">
        SkinSense AI is a research-oriented skin awareness workspace. It pairs a
        guided photo check with an honest account of how much the model can
        actually tell from an image.
      </p>
      <section className="feature-grid">
        {PRINCIPLES.map((item) => (
          <article key={item.title}>
            <h2>{item.title}</h2>
            <p>{item.body}</p>
          </article>
        ))}
      </section>
      <p className="notice">
        This is not a medical device and does not provide a diagnosis. If you
        are worried about a skin concern, please see a qualified clinician.
      </p>
      <div className="actions">
        <a className="primary" href="/skin-check">
          Start a skin check
        </a>
        <a className="secondary" href="/dashboard">
          Go to dashboard
        </a>
      </div>
    </main>
  );
}
