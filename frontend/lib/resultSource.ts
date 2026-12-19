/**
 * Which line a scan's model card may show.
 *
 * M3's rule is that nothing may present mock output as a real result. The subtle
 * version of that rule is the one this module exists for: **`mock: false` does
 * not mean a real model answered.** A scan rejected by the quality gate, or one
 * answered while no approved model could serve, carries `mock: false` because no
 * mock was involved — nothing ran at all. A page that branches on the flag alone
 * therefore prints "Approved model result." for a scan no model produced.
 *
 * That actually happened: the report page read `scan.mock` and showed the
 * real-result line for every `MODEL_UNAVAILABLE` and `QUALITY_REJECTED` scan,
 * which in a production configuration is **every** scan, because
 * `Settings.validate_runtime()` refuses to start with `DEV_MOCK_AI=true` outside
 * development.
 *
 * The server sends `result_source` so this cannot be derived wrongly in the
 * browser. It lives in its own module rather than inline in a page because it is
 * the branch the M3 guarantee rests on, and a page's JSX cannot be exercised by
 * anything this repository runs — `scripts/test-api.mjs` imports plain modules
 * under Node. Two pages need the same answer, so it is one function rather than
 * two copies.
 */

export type ScanResultSource = "model" | "mock" | "none";

export type ResultLineKey =
  | "report.mockResult"
  | "report.realResult"
  | "report.noModelRan";

/**
 * The dictionary key for a scan's model-card line.
 *
 * An unrecognised value falls through to `noModelRan` rather than to the
 * real-result line: a new source added on the server must never be presented as
 * an approved-model result by default.
 */
export function resultLineKey(source: ScanResultSource | string): ResultLineKey {
  if (source === "mock") return "report.mockResult";
  if (source === "model") return "report.realResult";
  return "report.noModelRan";
}

/** Whether the "no model produced this" badge belongs on the scan. */
export function showsNoModelBadge(source: ScanResultSource | string): boolean {
  return resultLineKey(source) === "report.noModelRan";
}
