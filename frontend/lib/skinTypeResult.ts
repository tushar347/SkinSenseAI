/**
 * What a skin-type answer is allowed to show, and what it must never show.
 *
 * Two branches, and both of them exist because the plausible version is wrong:
 *
 * **1. `mock: false` is not "a model answered".** This is the lesson the scan
 * report already paid for: a photo rejected by the capture gate, and an answer
 * produced while no approved model could serve, both involve no mock — so a page
 * branching on a mock flag prints "Approved model result." for an answer nothing
 * produced. The server sends `result_source`, and the branch lives here rather
 * than in a page because this repository has no component test runner;
 * `scripts/test-api.mjs` imports plain modules under Node and a page's JSX is
 * unreachable from it.
 *
 * **2. An abstention must not render a class.** The server withholds
 * `predicted_class` whenever it abstains, and this module refuses one anyway.
 * That is not redundancy for its own sake: `SkinTypeResponse.predicted_class` is
 * a closed `Literal` on the server, but a page reading `?? "Oily"` — a single
 * nullish coalesce, the most natural way to write a fallback — would render the
 * top score's label for an abstention. The abstention message tells the reader to
 * answer the questionnaire; a label beside it would say the opposite.
 *
 * **3. `SENSITIVE` is refused here too.** Sensitivity is a history of reactions
 * and a photograph shows none of it. The server cannot emit the code at all, and
 * an unrecognised code falls through to "no class" rather than being printed —
 * so a future server change cannot put the word on screen through this path.
 *
 * The unknown-source fallback is the honest line, never the real-result line: a
 * new source added on the server must not be presented as an approved-model
 * result by default.
 */

export type SkinTypeResultSource = "model" | "mock" | "none";

export type SkinTypeLineKey =
  | "skinType.mockResult"
  | "skinType.realResult"
  | "skinType.noModelRan";

/** The dictionary key for the model card's line. */
export function skinTypeLineKey(source: SkinTypeResultSource | string): SkinTypeLineKey {
  if (source === "mock") return "skinType.mockResult";
  if (source === "model") return "skinType.realResult";
  return "skinType.noModelRan";
}

/** Whether the "no model produced this" badge belongs on the answer. */
export function showsNoModelBadge(source: SkinTypeResultSource | string): boolean {
  return skinTypeLineKey(source) === "skinType.noModelRan";
}

/**
 * The four codes a photograph may answer. Written out rather than imported,
 * because there is nothing to import it from on the client, and a test that read
 * the set it was checking could not notice an entry that was wrongly added.
 *
 * A `Set` rather than a plain object: `has` cannot reach `Object.prototype`, so
 * `"constructor"` and `"toString"` are unrecognised codes rather than inherited
 * functions.
 */
const ANSWERABLE = new Set(["OILY", "DRY", "COMBINATION", "NORMAL"]);

/**
 * The class a page may render, or `null` when it may render none.
 *
 * Only a `SUCCESS` carries a class. `UNCERTAIN`, `MODEL_UNAVAILABLE`,
 * `PROCESSING_ERROR` and `QUALITY_REJECTED` all return `null` even if a class
 * somehow arrived beside them, and so does any code that is not one of the four
 * a photograph can answer.
 */
export function renderableSkinType(
  status: string,
  predictedClass: string | null | undefined,
): string | null {
  if (status !== "SUCCESS") return null;
  if (typeof predictedClass !== "string") return null;
  if (!ANSWERABLE.has(predictedClass)) return null;
  return predictedClass;
}
