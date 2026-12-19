/**
 * What the user is told to do about each reason the capture gate refused a photo.
 *
 * M3.1 asks for "user-friendly fix hints". The report page used to print the
 * gate's issue codes straight into the card — `IMAGE_BLURRY, NOT_A_PHOTO` — which
 * is a machine's vocabulary, tells the reader nothing about what to do, and reads
 * as an error in the product rather than as an instruction.
 *
 * **A hint may only say what was measured.** The gate measures resolution,
 * sharpness, brightness, clipping and flatness. It does not measure what the
 * image depicts: there is no face detector and no skin-colour gate, both for
 * measured reasons recorded in `ai/inference/quality.py`. So no hint here may
 * claim the photo is or is not skin, or that a person is or is not present. The
 * `NOT_A_PHOTO` hint says the image *looks like* a screenshot or a graphic,
 * because flatness is what was measured and that is the honest reading of it.
 *
 * **An unrecognised code falls back to a generic retake, never to a specific
 * hint.** A code added on the server later must not be given a meaning this file
 * has not seen. The failure this avoids is a hint that sounds authoritative and
 * describes something nobody measured.
 *
 * It lives in its own module rather than inline in the page because a page's JSX
 * cannot be exercised by anything this repository runs — there is no component
 * test runner, and `scripts/test-api.mjs` imports plain modules under Node.
 */

import type { TranslationKey } from "./i18n";

/**
 * Every code `ai/inference/quality.py` can emit. The set is closed there, and
 * `tests/test_quality.py::test_every_issue_code_is_one_the_client_can_act_on`
 * pins it, so this union and that test go stale together rather than apart.
 */
export type CaptureIssue =
  | "IMAGE_TOO_SMALL"
  | "IMAGE_BLURRY"
  | "IMAGE_TOO_DARK"
  | "IMAGE_TOO_BRIGHT"
  | "IMAGE_CLIPPED"
  | "NOT_A_PHOTO";

/**
 * The dictionary key for a code's fix hint.
 *
 * **Derived from `en.json`, not written out.** These keys are reached through
 * `t(captureFixKey(issue))`, and the i18n guard only verifies literal `t` calls
 * with a string argument — it cannot see a key that arrives through a function.
 * So a hand-written union here would be checked by nothing: renaming a hint key
 * in the dictionary would still typecheck, the guard would still pass, and the
 * reader would see the raw key printed. Deriving it makes a rename a compile
 * error instead.
 *
 * The prefix is `report.fix` and nothing else in `report` may start with it —
 * `report.retakeAdvice` is deliberately named outside the prefix, because
 * `Extract` is structural and would otherwise admit a heading as a hint key.
 *
 * `import type` is erased, so this adds no runtime dependency and
 * `scripts/test-api.mjs` can still import this module under plain Node.
 */
export type CaptureFixKey = Extract<TranslationKey, `report.fix${string}`>;

/**
 * `Record` rather than a `Map` or an array of pairs, because it is the only one
 * of the three that makes a new `CaptureIssue` member without a hint a compile
 * error instead of a silently unmapped code.
 */
const FIX_KEYS: Record<CaptureIssue, CaptureFixKey> = {
  IMAGE_TOO_SMALL: "report.fixTooSmall",
  IMAGE_BLURRY: "report.fixBlurry",
  IMAGE_TOO_DARK: "report.fixTooDark",
  IMAGE_TOO_BRIGHT: "report.fixTooBright",
  IMAGE_CLIPPED: "report.fixClipped",
  NOT_A_PHOTO: "report.fixNotAPhoto",
};

/**
 * The dictionary key for one issue code.
 *
 * The argument is `string`, not `CaptureIssue`: it comes from the server and has
 * not been validated by anything this repository runs, so narrowing it here would
 * be a lie the type system tells. The `hasOwnProperty` check is what makes that
 * safe — an own-property lookup cannot reach `Object.prototype`, so a code that
 * happened to be `"constructor"` or `"toString"` takes the fallback like any
 * other unrecognised value rather than resolving to a function.
 */
export function captureFixKey(issue: string): CaptureFixKey {
  return Object.prototype.hasOwnProperty.call(FIX_KEYS, issue)
    ? FIX_KEYS[issue as CaptureIssue]
    : "report.fixUnknown";
}
