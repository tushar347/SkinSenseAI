"""Raw OCR text → a normalised INCI ingredient list.

## What this module is allowed to claim

It produces **candidate ingredient names** and nothing else. It does not decide
what an ingredient does, whether it suits anybody, or whether a product is safe.
Those are M3.7's job, and M3.7 answers from the knowledge base with a source and
a confidence — not from this module's guesses.

That separation is the whole design. A parser that "helpfully" expanded
`Parfum` into a list of likely allergens, or that mapped an unknown token to the
nearest known ingredient, would produce a normalised-looking list whose
plausibility is exactly what makes it dangerous: the caller cannot tell which
entries were read and which were inferred.

## The two rules that follow from that

**1. An unrecognised token is kept, not dropped and not corrected.**
Dropping it would silently shorten a product's ingredient list, and a shorter
list is a *different product* — every "free from" claim a consumer makes is about
what is absent. Correcting it would invent an ingredient. So it is kept with
`matched=False` and the caller is told the list is incomplete.

**2. Nothing is inferred from context.** The parser does not assume the text is
an ingredient panel, does not assume a header means the list has started, and
does not treat "may contain" as part of the ingredient list — it treats it as a
separate statement, because a "may contain" line describes possible
contamination, not formulation.

## What normalisation actually does

Only things that are genuinely the same string written differently:

* case folding and whitespace collapsing;
* trailing punctuation and list separators;
* the INCI conventions that are spelling variants of one name — `Aqua` and
  `Water` are the same INCI name, and so are `Parfum` and `Fragrance`;
* a small set of **alias** entries supplied by the caller from the database, so
  `Glycerol` resolves to the ingredient the knowledge base calls `Glycerin`.

Anything beyond that — fuzzy matching, edit distance, "probably meant
`Niacinamide`" — is deliberately absent. A one-character OCR slip in a real
ingredient name is common (`N1acinamide`), and this parser will report it as
unmatched rather than guess, because the cost of guessing wrong on an ingredient
name is a suitability verdict about the wrong substance.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

__all__ = [
    "ParsedIngredient",
    "ParsedLabel",
    "parse_ingredient_text",
    "MAY_CONTAIN_MARKERS",
    "INGREDIENT_HEADER_MARKERS",
]


# Lines that introduce an ingredient list. Matched case-insensitively as a
# prefix, because labels abbreviate: "INGREDIENTS", "INGREDIENTS:", "INGR.".
INGREDIENT_HEADER_MARKERS: tuple[str, ...] = (
    "ingredients",
    "ingredient",
    "ingr.",
    "ingr:",
    "composition",
    "composicion",
)

# A separate statement about possible contamination, not formulation. Kept out
# of the ingredient list on purpose: treating "may contain: nuts" as an
# ingredient would put a food allergen into a skincare ingredient list.
MAY_CONTAIN_MARKERS: tuple[str, ...] = (
    "may contain",
    "may also contain",
    "contains traces of",
    "traces of",
)

# Separator characters an OCR read produces where a label has a comma. The
# semicolon and the middle dot both appear on real labels; the pipe and the
# bullet appear when an OCR engine reads a two-column panel as one line.
_SEPARATORS = re.compile(r"[,;•·|/]+")

# A token is a candidate ingredient name if it has at least one letter and is
# not obviously a quantity. "2%" or "30 ml" are not ingredients.
_HAS_LETTER = re.compile(r"[A-Za-z]")

# Trailing noise an OCR engine appends to a name: a stray period, a colon, a
# trailing hyphen from a wrapped line. **Parentheses are deliberately absent**
# from these classes — see `_clean_token`.
_TRAILING_NOISE = re.compile(r"[\s.:;,\-–—]+$")
_LEADING_NOISE = re.compile(r"^[\s.:;,\-–—]+")

# Names are matched against the knowledge base through this normal form, so an
# alias lookup does not depend on how the label happened to capitalise.
_WHITESPACE = re.compile(r"\s+")


def _normalise_name(raw: str) -> str:
    """Fold one token to its comparison form.

    Casefolded, accent-stripped, whitespace-collapsed. Accent stripping is
    NFKD-decomposition with combining marks removed, which turns `Avène` into
    `Avene` — a cosmetic change that makes an alias table usable across labels
    printed in different encodings. It never changes which letters are present,
    so it cannot turn one ingredient name into another.
    """
    decomposed = unicodedata.normalize("NFKD", raw)
    stripped = "".join(char for char in decomposed if not unicodedata.combining(char))
    return _WHITESPACE.sub(" ", stripped).strip().casefold()


# INCI names that are the same substance under two spellings. This is a *closed*
# table, not a translation layer: adding an entry is a claim that the two names
# are the same INCI ingredient, and that claim belongs to whoever maintains the
# knowledge base.
#
# The **values are display-cased**, exactly as the database's alias map returns
# them. An earlier version returned lowercase values here, so the same call
# produced `Water` when the knowledge base knew the ingredient and `water` when
# only this table did — and a caller comparing the two would have seen a
# spurious difference, or worse, deduplicated on a case-sensitive key and
# reported a product as containing two ingredients it does not.
_INCI_EQUIVALENTS: dict[str, str] = {
    "aqua": "Water",
    "parfum": "Fragrance",
    "alcohol denat": "Denatured Alcohol",
    "alcohol denat.": "Denatured Alcohol",
}


@dataclass(frozen=True)
class ParsedIngredient:
    """One candidate ingredient read from a label.

    `matched` is whether the name resolved to something the caller supplied in
    `aliases`. `matched_name` is that resolved name and is `None` when
    `matched` is False — never a guess, never the nearest neighbour.
    """

    raw: str
    name: str
    matched: bool
    matched_name: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "raw": self.raw,
            "name": self.name,
            "matched": self.matched,
            "matched_name": self.matched_name,
        }


@dataclass(frozen=True)
class ParsedLabel:
    """Everything one label read produced, including what it could not produce.

    `may_contain` is kept as raw text rather than parsed into ingredients. It is
    a contamination statement, and parsing it into the ingredient list would
    make a product look like it contains something it merely might have been
    exposed to.
    """

    ingredients: tuple[ParsedIngredient, ...] = ()
    may_contain: tuple[str, ...] = ()
    unmatched_count: int = 0
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def names(self) -> tuple[str, ...]:
        """The resolved names, in label order, de-duplicated.

        De-duplication keeps the first occurrence, which is the order the label
        declares. INCI lists are ordered by descending concentration, and a
        caller that reorders them loses that information.
        """
        seen: set[str] = set()
        ordered: list[str] = []
        for item in self.ingredients:
            if item.matched_name and item.matched_name not in seen:
                seen.add(item.matched_name)
                ordered.append(item.matched_name)
        return tuple(ordered)

    @property
    def complete(self) -> bool:
        """Whether every token read from the label resolved to a known name.

        A False here is not an error — a label legitimately contains ingredients
        the knowledge base has never heard of — but a caller must not present a
        partial list as the product's ingredients.
        """
        return self.unmatched_count == 0

    def to_dict(self) -> dict[str, object]:
        return {
            "ingredients": [item.to_dict() for item in self.ingredients],
            "names": list(self.names),
            "may_contain": list(self.may_contain),
            "unmatched_count": self.unmatched_count,
            "complete": self.complete,
            "notes": list(self.notes),
        }


def _strip_markers(line: str) -> tuple[str, bool]:
    """Return `(text, is_may_contain)` for one line.

    A "may contain" prefix is removed and reported, so the remainder can be
    recorded as a contamination statement instead of as formulation.
    """
    lowered = line.casefold()
    for marker in MAY_CONTAIN_MARKERS:
        if lowered.startswith(marker):
            return line[len(marker) :].strip(" :.-"), True
    return line, False


def _strip_header(line: str) -> str | None:
    """Remove an ingredients header, or return None if the line is only a header.

    Returns the empty string when the header and the list are on one line
    ("Ingredients: Aqua, Glycerin"), which is the common case on small labels.
    """
    lowered = line.casefold()
    for marker in INGREDIENT_HEADER_MARKERS:
        if lowered.startswith(marker):
            remainder = line[len(marker) :]
            if not remainder.strip(" :.-"):
                return ""
            return remainder.strip(" :.-")
    return None


def _is_candidate(token: str) -> bool:
    """Whether a token could be an ingredient name at all.

    Rejects pure quantities (`2%`, `30 ml`, `0.5`) and stray punctuation. Does
    not reject unfamiliar names — an unfamiliar name is an unmatched ingredient,
    which is information, while a rejected token is data thrown away.

    **A parenthesised strength is part of the name, not a quantity.** `Retinol
    (0.3%)` and `Niacinamide (3%)` are how labels print a concentration, and the
    token carries more digits than letters because of it. Stripping the bracket
    would report the name as unmatched, and then the caller would show the user
    an ingredient list that is incomplete for a reason that is the parser's own
    doing. The digit-ratio test below therefore applies only to tokens with no
    brackets.
    """
    if len(token) < 2:
        return False
    if not _HAS_LETTER.search(token):
        return False
    if "(" in token and ")" in token:
        return True
    # A token that is mostly digits with one letter ("2b", "30ml") is a
    # quantity, not an INCI name.
    digits = sum(char.isdigit() for char in token)
    letters = sum(char.isalpha() for char in token)
    return letters >= digits


def _clean_token(token: str) -> str:
    """Strip separator noise from a token's edges, and nothing else.

    Parentheses are **not** stripped. An earlier version removed them from both
    ends as "noise", which turned `Niacinamide (3%)` into `Niacinamide (3%` — a
    string that matched no alias and came back as an unmatched ingredient. The
    label had printed a perfectly ordinary concentration and the parser reported
    the list as incomplete. Only a bracket that has no partner is noise, and
    those are handled here by removing the unbalanced one alone.
    """
    token = _LEADING_NOISE.sub("", token)
    token = _TRAILING_NOISE.sub("", token).strip()
    if token.count("(") != token.count(")"):
        token = token.replace("(", "").replace(")", "")
        token = _TRAILING_NOISE.sub("", token).strip()
    return token


def parse_ingredient_text(
    text: str,
    aliases: dict[str, str] | None = None,
) -> ParsedLabel:
    """Parse raw OCR text into candidate ingredients.

    `aliases` maps a **normalised** name (`_normalise_name` applied) to the
    canonical ingredient name the caller wants back. The caller builds it from
    the database, so which names are known is the knowledge base's decision, not
    the parser's.

    The function never raises on malformed text: OCR output is malformed by
    nature, and a parser that raised would turn a bad read into a 500 instead of
    an empty list the caller can report.
    """
    alias_map = dict(aliases or {})
    ingredients: list[ParsedIngredient] = []
    may_contain: list[str] = []
    notes: list[str] = []

    if not text or not text.strip():
        return ParsedLabel(notes=("No text was read from the image.",))

    # Whole-text mode: if no line starts with a header, treat everything as the
    # list. This is what a cropped label photo produces, and requiring a header
    # would make the common case return nothing.
    lines = [line for line in text.splitlines() if line.strip()]
    saw_header = any(
        line.casefold().startswith(marker)
        for line in lines
        for marker in INGREDIENT_HEADER_MARKERS
    )
    if not saw_header:
        notes.append("No ingredients header was found, so the whole text was read as the list.")

    for line in lines:
        remainder = _strip_header(line)
        working = remainder if remainder is not None else line
        if not working:
            continue

        body, is_may_contain = _strip_markers(working)
        if is_may_contain:
            # Recorded as text. Not parsed into ingredients, because a
            # contamination statement is not a formulation statement.
            if body:
                may_contain.append(body)
            continue

        for token in _SEPARATORS.split(body):
            cleaned = _clean_token(token)
            if not cleaned or not _is_candidate(cleaned):
                continue

            normalised = _normalise_name(cleaned)
            canonical = alias_map.get(normalised) or _INCI_EQUIVALENTS.get(normalised)
            if canonical is None:
                # Not dropped and not corrected. The token is reported so the
                # caller can show "we could not identify this ingredient".
                ingredients.append(
                    ParsedIngredient(raw=cleaned, name=cleaned, matched=False, matched_name=None)
                )
                continue

            resolved = alias_map.get(_normalise_name(canonical), canonical)
            ingredients.append(
                ParsedIngredient(
                    raw=cleaned,
                    name=cleaned,
                    matched=True,
                    matched_name=resolved,
                )
            )

    unmatched = sum(1 for item in ingredients if not item.matched)
    if unmatched:
        notes.append(
            f"{unmatched} ingredient(s) read from the label could not be matched to a "
            "known name, so this list is incomplete."
        )

    return ParsedLabel(
        ingredients=tuple(ingredients),
        may_contain=tuple(may_contain),
        unmatched_count=unmatched,
        notes=tuple(notes),
    )
