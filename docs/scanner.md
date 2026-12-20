# The product scanner: OCR adapters, the INCI parser, and the ingredient knowledge base

> M3.6. Read this before changing `backend/app/scanner/`.

Three pieces, and the seams between them are the design:

```
photo ──▶ ocr_service.read_text ──▶ ingredients.parse_ingredient_text ──▶ knowledge.lookup
          (which reader, and why)    (candidate names, no guessing)       (facts, or "unknown")
```

## 1. The OCR adapter boundary

`ocr_base.BaseOcrAdapter` is one interface with three implementations:
`PaddleOcrAdapter`, `TesseractOcrAdapter` and `MockOcrAdapter`.

`available()` and `read()` are **separate methods on purpose**. The code this
replaced was a two-level `try/except Exception` chain — try PaddleOCR, catch,
try pytesseract, catch, return `("", "OCR_UNAVAILABLE")`. That chain made two
unrelated failures indistinguishable:

| Actual problem | Old symptom |
|---|---|
| PaddleOCR is not installed | empty text, `OCR_UNAVAILABLE` |
| PaddleOCR is installed and its model file is missing | empty text, `OCR_UNAVAILABLE` |

An operator debugging "the scanner returns nothing" could not tell which. The
resolver now reports four terminal states:

| Status | Meaning |
|---|---|
| `OCR_OK` | a real reader produced this text |
| `OCR_MOCK` | no reader is installed and this is a development stand-in; **no text** |
| `OCR_UNAVAILABLE` | no reader is installed; the reason says which to install |
| `OCR_FAILED` | a reader is installed and this read did not work; `error` says how |

**A failed real reader does not fall through to the next one.** If PaddleOCR is
installed and its read raises, the resolver stops. Falling through would report
`tesseract` — or, in development, `mock` — for a read that a present-but-broken
PaddleOCR was supposed to make, and the logs would blame the wrong reader.

**The mock returns no text.** A mock that produced plausible ingredient names
would let unreviewed ingredient text travel into the parser, into the knowledge
base lookup, and into a suitability verdict about a product the user owns. Its
only job is to keep the pipeline reachable without an OCR install.

**`is_mock` is derived from `status`, not stored.** As a stored field it could
disagree — `status=OCR_MOCK` with `is_mock=False` — and the two halves of a mock
label are exactly what must never come apart. Deriving it makes the disagreement
unrepresentable rather than merely rejected wherever someone remembered to
check.

**The mock is development-only.** Outside development there is no mock and the
answer is `OCR_UNAVAILABLE`.

## 2. The INCI parser

`ingredients.parse_ingredient_text(text, aliases)` produces **candidate
ingredient names and nothing else**. It does not decide what an ingredient does
or whether it suits anybody — that is M3.7, which answers from the knowledge base
with a source and a confidence.

**An unrecognised token is kept, not dropped and not corrected.** Dropping it
silently shortens a product's ingredient list, and a shortened list is a
different product — every "free from" claim a consumer makes is about what is
absent. Correcting it invents an ingredient. So it is reported with
`matched=False`, and `ParsedLabel.complete` is False with a note saying why.

**Nothing is inferred.** No fuzzy matching, no edit distance, no "probably meant
`Niacinamide`". `N1acinamide` is a common OCR slip and is reported as unmatched,
because guessing wrong on an ingredient name produces a verdict about the wrong
substance.

**"May contain" is not the ingredient list.** It is a contamination statement.
Parsing it into the list would put a possible trace into a formulation, so it is
returned separately in `may_contain`, as raw text.

**Parentheses are not edge noise.** `Retinol (0.3%)` and `Niacinamide (3%)` are
how labels print a concentration. An earlier version stripped brackets from both
ends, turning `Niacinamide (3%)` into `Niacinamide (3%` — which matched no alias
and was reported as an unmatched ingredient, an incomplete list caused by the
parser rather than by the label. `_clean_token` now removes only an unbalanced
bracket.

Normalisation is limited to things that are genuinely the same string written
differently: case, whitespace, accents (NFKD, which removes combining marks and
adds no letters), trailing separator punctuation, and a closed table of INCI
equivalents (`Aqua`→`Water`, `Parfum`→`Fragrance`).

## 3. The ingredient knowledge base

Migration `0008_ingredient_knowledge` adds, to `ingredients`:

| Column | Why |
|---|---|
| `function` | cosmetic function, not a medical one |
| `irritancy`, `comedogenicity` | closed vocabularies including `UNKNOWN` |
| `pregnancy_flag`, `sensitivity_flag` | `NO_KNOWN_CONCERN` / `CAUTION` / `AVOID` / `UNKNOWN` |
| `source` | where the fact came from |
| `confidence` | `LOW` / `MEDIUM` / `HIGH` / `UNKNOWN` |
| `reviewed_at`, `reviewed_by` | a real user reference, or nothing |

and `source`/`confidence` to `ingredient_aliases` and `ingredient_rules`.

**The rule this exists to enforce: an ingredient with no reviewed facts is not an
ingredient with no risk.** `knowledge.lookup` returns an entry for every name
asked about, including the ones it does not know, with `known=False` and every
flag at `UNKNOWN`. A `None` return would invite `if facts is None: return
"fine"`, and that line is the bug.

`UNKNOWN` is in every vocabulary on purpose. "We have not reviewed this" and "we
reviewed it and found nothing to flag" are different claims, and a boolean cannot
hold both. The column default is `UNKNOWN`, so an ingredient inserted without
review is honestly unreviewed rather than silently safe.

**`reviewed` requires both a source and a stated confidence.** A source with no
confidence is a citation that does not say how much weight it carries; a
confidence with no source is an assertion about nothing.

**An alias resolves a name, not the facts.** An alias with `HIGH` confidence
pointing at an unreviewed ingredient resolves the spelling and leaves
`reviewed=False`.

`conflict_rules_for` returns a rule only when **both** its ingredients are in the
set asked about — a rule about something outside the set is not a conflict in it.
An unsourced rule has `reviewed=False`: a conflict rule is the row that tells a
user two products should not be layered, and an unsourced one is a rumour with a
database row.

## 4. The endpoint

`POST /api/v1/scanner/inspect` answers three questions and deliberately not a
fourth.

- **It does not give a suitability verdict.** A verdict decided from an OCR read
  compounds two failure modes: a misread name and a claim about the wrong
  substance. The response schema has no verdict field and `extra="forbid"`.
- **It does not persist anything.** No row, no image, no audit entry. The parsed
  ingredient list is data about what the user owns, and no retention rule exists
  for it yet.
- **A mock read is labelled.** `ocr_status` is `OCR_MOCK`, `is_mock` is true, and
  the mock produces no text, so a development server cannot hand a user an
  ingredient list no reader produced.

The three no-text states get three different sentences. "No text was found" for
all three would send an operator to the wrong place.

`scanner_inspect` was declared in `ratelimit.LIMITS` and never passed to
`rate_limit_check` — the limit looked enforced in the configuration and was not.
It is called now, keyed by account rather than by address, because the endpoint
is authenticated and IP keying is unsafe behind Bangladeshi carrier NAT.

## Status

| Piece | State |
|---|---|
| OCR adapter boundary, mock + real | Built, tested. **Real readers are Mock-only in practice**: neither PaddleOCR nor pytesseract is in `requirements-app.txt`, so the API image resolves to `OCR_UNAVAILABLE`. |
| INCI parser | Built, tested |
| Ingredient knowledge base | Schema and lookup built, tested. **No reviewed content is loaded**: the tables ship empty, so every lookup returns `known=False` until an owner supplies sourced facts. |
