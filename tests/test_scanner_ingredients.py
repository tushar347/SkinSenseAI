"""Raw OCR text → candidate ingredients, and what the parser refuses to invent.

The properties that matter here are all about what the parser does **not** do:

**An unrecognised token is kept, not dropped and not corrected.** Dropping it
silently shortens a product's ingredient list, and a shortened list is a
different product — every "free from" claim a consumer makes is about what is
absent. Correcting it invents an ingredient. So it is reported with
`matched=False` and the caller is told the list is incomplete.

**Nothing is inferred from context.** No fuzzy matching, no edit distance, no
"probably meant Niacinamide". A one-character OCR slip is common and this parser
reports it as unmatched instead, because guessing wrong on an ingredient name
produces a suitability verdict about the wrong substance.

**"May contain" is not the ingredient list.** It is a contamination statement.
Parsing it into the list would put a possible trace into a formulation.

**Malformed text does not raise.** OCR output is malformed by nature, and a
parser that raised would turn a bad read into a 500 rather than an empty list
the caller can report.
"""

from __future__ import annotations

from backend.app.scanner.ingredients import (
    ParsedLabel,
    parse_ingredient_text,
)


ALIASES = {
    "aqua": "Water",
    "water": "Water",
    "glycerin": "Glycerin",
    "glycerol": "Glycerin",
    "niacinamide": "Niacinamide",
    "retinol": "Retinol",
    "parfum": "Fragrance",
    "fragrance": "Fragrance",
}


# --- the basic read ----------------------------------------------------------


def test_a_header_and_a_comma_separated_list_are_parsed() -> None:
    parsed = parse_ingredient_text("Ingredients: Aqua, Glycerin, Niacinamide", ALIASES)
    assert parsed.names == ("Water", "Glycerin", "Niacinamide")
    assert parsed.unmatched_count == 0
    assert parsed.complete is True


def test_label_order_is_preserved() -> None:
    """INCI lists are ordered by descending concentration; reordering them
    destroys that information."""
    parsed = parse_ingredient_text("Ingredients: Retinol, Aqua, Glycerin", ALIASES)
    assert parsed.names == ("Retinol", "Water", "Glycerin")


def test_a_header_on_its_own_line_does_not_become_an_ingredient() -> None:
    parsed = parse_ingredient_text("INGREDIENTS\nAqua\nGlycerin", ALIASES)
    assert parsed.names == ("Water", "Glycerin")
    assert "INGREDIENTS" not in {item.name for item in parsed.ingredients}


def test_abbreviated_headers_are_recognised() -> None:
    for header in ("INGR.", "Ingr:", "Composition", "Ingredients"):
        parsed = parse_ingredient_text(f"{header}: Aqua, Glycerin", ALIASES)
        assert parsed.names == ("Water", "Glycerin"), header


def test_text_with_no_header_is_read_as_the_whole_list() -> None:
    """A cropped label photo is the common case; requiring a header would make
    it return nothing."""
    parsed = parse_ingredient_text("Aqua, Glycerin, Niacinamide", ALIASES)
    assert parsed.names == ("Water", "Glycerin", "Niacinamide")
    assert any("No ingredients header" in note for note in parsed.notes)


def test_case_and_whitespace_do_not_decide_whether_an_ingredient_is_known() -> None:
    parsed = parse_ingredient_text("INGREDIENTS:  AQUA ,   glycerin ,NIACINAMIDE", ALIASES)
    assert parsed.names == ("Water", "Glycerin", "Niacinamide")


def test_accents_do_not_decide_whether_an_ingredient_is_known() -> None:
    """NFKD folding makes an alias table usable across labels printed in
    different encodings. It removes combining marks and adds no letters, so it
    cannot turn one ingredient name into another.

    The unaccented spelling of the same name must resolve identically, and so
    must the accented one — that is what makes the folding worth having.
    """
    accented = parse_ingredient_text("Ingredients: Avène", {"avene": "Avene"})
    assert accented.names == ("Avene",)

    plain = parse_ingredient_text("Ingredients: Avene", {"avene": "Avene"})
    assert plain.names == ("Avene",)

    assert accented.names == plain.names


# --- aliases and INCI equivalents -------------------------------------------


def test_an_alias_resolves_to_the_canonical_name() -> None:
    parsed = parse_ingredient_text("Ingredients: Glycerol", ALIASES)
    assert parsed.names == ("Glycerin",)


def test_inci_equivalents_resolve_without_an_alias_entry() -> None:
    """`Aqua` and `Water` are the same INCI name, and so are `Parfum` and
    `Fragrance`. This is a closed table, not a translation layer."""
    parsed = parse_ingredient_text("Ingredients: Aqua, Parfum", {})
    assert parsed.names == ("Water", "Fragrance")


def test_an_alias_entry_wins_over_the_builtin_equivalent() -> None:
    parsed = parse_ingredient_text("Ingredients: Aqua", {"aqua": "Aqua (purified)"})
    assert parsed.names == ("Aqua (purified)",)


# --- what the parser refuses to do ------------------------------------------


def test_an_unknown_token_is_kept_and_marked_unmatched() -> None:
    parsed = parse_ingredient_text("Ingredients: Aqua, Unobtainium", ALIASES)
    assert parsed.unmatched_count == 1
    assert parsed.complete is False
    unmatched = [item for item in parsed.ingredients if not item.matched]
    assert len(unmatched) == 1
    assert unmatched[0].name == "Unobtainium"
    assert unmatched[0].matched_name is None


def test_an_unknown_token_is_not_dropped_from_the_response() -> None:
    """A shortened list is a different product."""
    parsed = parse_ingredient_text("Ingredients: Aqua, Unobtainium, Glycerin", ALIASES)
    assert len(parsed.ingredients) == 3


def test_an_unknown_token_is_not_corrected_to_the_nearest_known_name() -> None:
    """`N1acinamide` is a plausible OCR slip. Guessing would produce a verdict
    about the wrong substance."""
    parsed = parse_ingredient_text("Ingredients: N1acinamide", ALIASES)
    assert parsed.names == ()
    assert parsed.unmatched_count == 1
    assert parsed.ingredients[0].matched is False


def test_a_partial_match_is_still_a_miss() -> None:
    parsed = parse_ingredient_text("Ingredients: Niacinamide Complex", ALIASES)
    assert parsed.names == ()
    assert parsed.unmatched_count == 1


def test_an_incomplete_list_is_announced() -> None:
    parsed = parse_ingredient_text("Ingredients: Aqua, Unobtainium", ALIASES)
    assert any("incomplete" in note for note in parsed.notes)


# --- "may contain" -----------------------------------------------------------


def test_a_may_contain_line_is_not_parsed_into_the_ingredients() -> None:
    """A contamination statement is not a formulation statement."""
    parsed = parse_ingredient_text(
        "Ingredients: Aqua, Glycerin\nMay contain: Nuts, Soy", ALIASES
    )
    assert parsed.names == ("Water", "Glycerin")
    assert parsed.may_contain == ("Nuts, Soy",)


def test_a_may_contain_line_on_the_same_row_is_still_separated() -> None:
    parsed = parse_ingredient_text("Ingredients: Aqua, Glycerin. May contain: Nuts", ALIASES)
    assert "Nuts" not in parsed.names


def test_traces_of_is_treated_as_a_contamination_statement() -> None:
    parsed = parse_ingredient_text("Ingredients: Aqua\nContains traces of: Nickel", ALIASES)
    assert parsed.may_contain == ("Nickel",)


def test_may_contain_text_is_kept_verbatim_rather_than_parsed() -> None:
    parsed = parse_ingredient_text("Ingredients: Aqua\nMay contain: Nuts, Soy", ALIASES)
    assert parsed.may_contain == ("Nuts, Soy",)
    assert all("Nuts" not in item.name for item in parsed.ingredients)


# --- junk, quantities and OCR noise -----------------------------------------


def test_quantities_are_not_ingredients() -> None:
    parsed = parse_ingredient_text("Ingredients: Aqua 30 ml, 2%, Glycerin", ALIASES)
    assert parsed.names == ("Glycerin",)


def test_single_character_tokens_are_ignored() -> None:
    parsed = parse_ingredient_text("Ingredients: Aqua, x, Glycerin", ALIASES)
    assert parsed.names == ("Water", "Glycerin")


def test_punctuation_only_tokens_are_ignored() -> None:
    parsed = parse_ingredient_text("Ingredients: Aqua, ..., Glycerin", ALIASES)
    assert parsed.names == ("Water", "Glycerin")


def test_trailing_punctuation_is_stripped_from_a_name() -> None:
    parsed = parse_ingredient_text("Ingredients: Aqua., Glycerin:", ALIASES)
    assert parsed.names == ("Water", "Glycerin")


def test_alternative_separators_are_handled() -> None:
    """A two-column panel read as one line produces pipes and bullets."""
    parsed = parse_ingredient_text("Ingredients: Aqua • Glycerin | Niacinamide", ALIASES)
    assert parsed.names == ("Water", "Glycerin", "Niacinamide")


def test_duplicates_collapse_to_the_first_occurrence() -> None:
    parsed = parse_ingredient_text("Ingredients: Aqua, Glycerin, Aqua", ALIASES)
    assert parsed.names == ("Water", "Glycerin")
    assert len(parsed.ingredients) == 3, "every token read is still reported"


# --- degenerate input --------------------------------------------------------


def test_empty_text_produces_an_empty_label_with_a_reason() -> None:
    parsed = parse_ingredient_text("", ALIASES)
    assert parsed.ingredients == ()
    assert parsed.names == ()
    assert any("No text" in note for note in parsed.notes)


def test_whitespace_only_text_produces_an_empty_label() -> None:
    parsed = parse_ingredient_text("   \n\t  ", ALIASES)
    assert parsed.ingredients == ()
    assert parsed.unmatched_count == 0
    assert parsed.complete is True


def test_malformed_text_does_not_raise() -> None:
    """OCR output is malformed by nature. A parser that raised would turn a bad
    read into a 500 instead of an empty list the caller can report."""
    for text in ("::::", "(((((", "\x00\x01", "Ingredients:", ",,,,,"):
        parse_ingredient_text(text, ALIASES)


def test_no_aliases_still_parses_the_builtin_equivalents() -> None:
    parsed = parse_ingredient_text("Ingredients: Aqua", None)
    assert parsed.names == ("Water",)


def test_the_serialised_form_carries_everything_a_caller_needs() -> None:
    parsed = parse_ingredient_text("Ingredients: Aqua, Unobtainium", ALIASES)
    payload = parsed.to_dict()
    assert payload["unmatched_count"] == 1
    assert payload["complete"] is False
    assert payload["names"] == ["Water"]
    assert len(payload["ingredients"]) == 2
    assert payload["ingredients"][1]["matched"] is False


def test_an_empty_label_is_complete_because_nothing_was_unmatched() -> None:
    """`complete` means 'every token read was matched', not 'the list is the
    product's full ingredient list'. An empty read is honestly empty; it is the
    caller's job to notice that nothing was read."""
    parsed = ParsedLabel()
    assert parsed.complete is True
    assert parsed.names == ()
