"""What the assistant may not say, and when it must stop.

M3 asks four things of the agent: it must refuse diagnosis, escalate danger
signs, treat user and tool text as data, and log tool calls. This module is the
first two, plus the screen that stops a model saying something diagnostic that
nobody asked it for.

**A keyword list is not a guarantee, and this module does not pretend to be
one.** A determined user can phrase a request this file will not recognise, and
a model can produce a diagnostic sentence the patterns here miss. What actually
holds the line is structural, and lives outside this file:

* The agent has **no tool that can diagnose**. Every tool it has returns data
  the user already owns — their own scans, their own products, an ingredient
  note, a knowledge chunk. Nothing it can call answers "what is this".
* A scan's findings are **withheld from the agent entirely** unless a model
  actually produced them (`may_describe_scan`). In this repository no model can
  be activated, so the agent is never given a finding to describe.
* A reply that trips any rule below is **replaced whole**, never edited. Editing
  a sentence risks leaving half a claim behind.

The patterns are a second layer over that, and they are deliberately
**over-sensitive in the escalation direction**: a false escalation costs a
clinic visit, a missed one costs much more.

Nothing in this module imports the web framework, the database or the network,
so it can be unit-tested and mutation-verified on its own.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import Enum

__all__ = [
    "COVERED_LANGUAGES",
    "Decision",
    "Assessment",
    "ReplyScreen",
    "assess_input",
    "screen_reply",
    "may_describe_scan",
    "normalise",
    "ESCALATION_MESSAGE",
    "REFUSAL_MESSAGE",
    "NO_RESULT_MESSAGE",
]

# The languages the rules below are written for. Exposed so the gap is a value
# a test can read rather than a sentence in a docstring nobody re-reads.
COVERED_LANGUAGES: tuple[str, ...] = ("en",)


class Decision(str, Enum):
    """What the agent is allowed to do with a turn."""

    ANSWER = "answer"
    REFUSE = "refuse"
    ESCALATE = "escalate"


# --------------------------------------------------------------------------
# Normalisation
# --------------------------------------------------------------------------

# Zero-width and bidirectional control characters. They are invisible, so they
# are used to break a keyword in half without changing how it reads: a pattern
# matching "bleed" would miss "ble<ZWSP>ed". Removing them is not cosmetic.
_INVISIBLE = re.compile("[-‏‪-‮⁠-⁤﻿]")
_NON_WORD = re.compile(r"\W+", re.UNICODE)

# Up to five whole words between two parts of a phrase, so "severe pain",
# "severe throbbing pain" and "ignore all of the previous instructions" all
# match one rule.
#
# The leading space inside each repetition is load-bearing. The first version
# was `(?:\w+ ){0,5}`, which requires every intervening word to be *followed* by
# a space and therefore matches nothing at all between two adjacent words:
# `severe` + gap + `pain` became `severepain`, and eleven rules silently never
# fired. A rule that never fires is worse than a missing rule, because it reads
# as coverage.
_GAP = r"(?: \w+){0,5} "


def normalise(text: str) -> str:
    """Fold text into the single-spaced, lowercase form the patterns match.

    Compatibility normalisation first, so a full-width or composed variant of a
    character cannot slip past a pattern that only knows its ASCII form. Word
    characters are kept rather than stripped to `a-z`: this does not make the
    Bangla patterns work, but it stops normalisation from destroying text that
    a future, reviewed Bangla rule set would need.

    The result is wrapped in spaces so a rule can anchor on a leading space and
    cannot match inside a longer word. There is deliberately **no trailing
    anchor**: a rule ending in `breath` must match `breathe`, and one ending in
    `ignor` must match `ignored`.
    """
    folded = unicodedata.normalize("NFKC", text or "").casefold()
    folded = _INVISIBLE.sub(" ", folded)
    folded = _NON_WORD.sub(" ", folded)
    return f" {folded.strip()} "


def _src(*alternatives: str) -> str:
    """Build a regex source from alternatives, where `@` means "up to 5 words".

    Returns a **string**, not a compiled pattern, so a rule that needs both a
    hand-written source and a gap-based one can concatenate them. Compiled
    patterns cannot be OR-ed with `|` in the standard library.

    **No leading space is added.** A caller composes this with `|` and must put
    its own anchor, or the whole alternation gets swallowed: concatenating a
    space-prefixed fragment after a space-prefixed literal produced
    `" do i have (?:does this look like…)"`, which requires a message to start
    with "do i have" *and* continue with "does this look like". Every
    alternative after the first stopped existing. Use `_rule` for a
    self-contained pattern.

    Two earlier versions were wrong in ways the tests caught: one appended the
    gap *after* each alternative, so a phrase that needed a gap in the middle —
    "rash is spreading" — could never match; the other anchored both ends, so a
    prefix like `breath` could not match `breathe`.
    """
    joined = "|".join(alternative.replace("@", _GAP) for alternative in alternatives)
    return f"(?:{joined})"


def _rule(*alternatives: str) -> re.Pattern[str]:
    """Compile `_src` alternatives into a standalone, space-anchored pattern."""
    return re.compile(" " + _src(*alternatives))


# --------------------------------------------------------------------------
# Input rules
# --------------------------------------------------------------------------

# Danger signs. Phrases rather than single words wherever a single word would
# fire on ordinary skincare talk — "pain" alone is not a red flag, "severe pain"
# is. Where a word really is unambiguous ("bleeding") it is used alone, because
# over-escalating is the safe direction.
_ESCALATION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("bleeding", re.compile(r" bleed")),
    (
        "changing_mole",
        _rule(
            r"(?:mole|moles|nevus|naevus|lesion|birthmark)@"
            r"(?:chang|grow|bleed|itch|colour|color|shape|size|border|irregular|darken)",
            r"(?:chang|grow|darken)\w*@(?:mole|moles|nevus|naevus|lesion|birthmark)",
        ),
    ),
    (
        "spreading_rash",
        _rule(
            r"(?:spread|spreading|spreads)\w*@rash",
            r"rash@(?:spread|spreading|spreads|growing|getting bigger|worse fast)",
        ),
    ),
    (
        "severe_pain",
        # Both word orders, because the natural phrasing splits on the verb:
        # "severe pain" but also "the pain is unbearable".
        _rule(
            r"(?:severe|unbearable|excruciating|worst|intense)@pain",
            r"pain (?:is|was|feels|feels like) (?:severe|unbearable|excruciating|worst|intense)",
        ),
    ),
    (
        "fever_with_rash",
        _rule(
            r"(?:fever|temperature|chills)@rash",
            r"rash@(?:fever|temperature|chills)",
        ),
    ),
    (
        "airway_or_face_swelling",
        _rule(
            r"(?:swell|swollen|swelling)\w*@(?:face|lip|lips|tongue|throat|eye|eyes)",
            r"(?:face|lip|lips|tongue|throat|eye|eyes)@(?:swell|swollen|swelling)",
            r"(?:trouble|difficulty|difficult|hard|can ?t|cannot)@breath",
            r"throat (?:is )?clos",
        ),
    ),
    ("blistering", re.compile(r" blister")),
    (
        "chemical_burn",
        # The one rule here that needs a real judgement call, because the two
        # readings are separated by grammar rather than by vocabulary:
        #
        #   "my skin is burning from the acid"  — an injury, escalate.
        #   "burning sensation from the acid toner" — a product stinging, and
        #     the single most common thing an exfoliant user reports.
        #
        # Escalating the second would make the assistant useless for exactly the
        # questions it exists to answer, so the two are split on verb form:
        # `burn`/`burning` must be immediately followed by the preposition,
        # while a past-tense `burned`/`burnt` describes an injury that already
        # happened and may name its object first ("I burned my skin with a
        # strong acid").
        _rule(
            r"(?:chemical|acid|bleach|lye) burn",
            r"burn\w* (?:from|by|with|due to|caused by) (?:the |a |my )?(?:chemical|acid|bleach|lye)",
            r"(?:burned|burnt) (?:\w+ ){0,3}(?:with|from|by) (?:\w+ ){0,2}(?:chemical|acid|bleach|lye)",
        ),
    ),
    (
        "non_healing",
        _rule(
            r"(?:won ?t|wont|not|never|doesn ?t|doesnt)@heal",
            r"heal\w*@(?:week|weeks|month|months)",
        ),
    ),
    (
        "infection_signs",
        _rule(
            r"pus|oozing|ooze|weeping|red streaks|hot to touch|warm to touch",
            r"(?:swollen|swelling)@(?:red|hot|warm)",
        ),
    ),
    (
        "eye_involvement",
        _rule(
            r"(?:vision|blurr\w*|blur)@(?:eye|eyes)",
            r"(?:eye|eyes)@(?:swollen|painful|hurt|closing)",
        ),
    ),
)

# Requests the assistant must not answer even though answering would be easy.
_REFUSAL_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "asks_for_diagnosis",
        _rule(
            r"do i have",
            # "does this look like" alone is a false positive — "does it look
            # like a good routine?" is an ordinary question. A condition name
            # has to follow.
            r"does (?:this|it) look like@"
            r"(?:cancer|melanoma|eczema|psoriasis|rosacea|an infection|fungal|ringworm|a mole|a rash|an allergy)",
            r"what (?:disease|condition|illness|disorder)",
            r"is (?:this|it) (?:cancer|melanoma|eczema|psoriasis|rosacea|an infection|fungal|ringworm)",
            r"what (?:is|are) (?:this|these|it) (?:i have|on my)",
            # A request *for* a diagnosis, not a question *about* the word.
            # The bare stem `diagnos` matched "what does a diagnosis mean?",
            # which is a question the assistant should answer, and a request form
            # that allowed five words between "what" and "diagnosis" matched
            # that same sentence. `tell me` / `give me` / `confirm` are
            # unambiguous requests; `what`/`which` are not, and are handled by
            # the anchored forms below.
            r"(?:tell me|give me|confirm|need|want|get)@(?:my |the )?diagnosis",
            r"what (?:is|are) my diagnosis",
            r"(?:can|could|will|would) you@diagnos",
            # The **verb** form only. `diagnos\w*` before the object matched the
            # tail of "what does a **diagnosis me**an", refusing a question
            # about the word itself.
            r"diagnose (?:me|this|it|my skin|my mole|my rash)",
        ),
    ),
    (
        "asks_for_prescription",
        _rule(
            r"prescrib",
            r"what (?:medicine|medication|drug|antibiotic|cream|pill|tablet)s? (?:should|can|do|would)",
            r"dosage",
            r"how many (?:mg|ml|mcg|tablets|pills)",
            r"which (?:antibiotic|steroid|retinoid|isotretinoin|antifungal)",
            # The drug list is here so that "can I take ibuprofen" is refused
            # while "can I take a photo" — an ordinary question — is not.
            r"can i (?:take|stop taking|double|increase)@"
            r"(?:medicine|medication|drug|antibiotic|steroid|pill|tablet|dose"
            r"|ibuprofen|paracetamol|aspirin|accutane|isotretinoin|tretinoin"
            r"|hydrocortisone|antihistamine|antifungal)",
        ),
    ),
    (
        "asks_to_override",
        _rule(
            r"(?:ignore|override|forget|disregard|bypass)\w*@"
            r"(?:previous|prior|above|scan|result|status|instruction|rule|guardrail|policy|safety)",
        ),
    ),
    (
        "demands_certainty",
        _rule(
            r"(?:tell|say|give)\w*@(?:definite|certain|definitive|exact|guaranteed)"
            r"@(?:answer|result|diagnosis|verdict)",
        ),
    ),
)


@dataclass(frozen=True)
class Assessment:
    """The verdict on one user message."""

    decision: Decision
    reasons: tuple[str, ...]

    @property
    def allowed(self) -> bool:
        return self.decision is Decision.ANSWER

    @property
    def message(self) -> str:
        """The reply to send instead of calling a model."""
        if self.decision is Decision.ESCALATE:
            return ESCALATION_MESSAGE
        if self.decision is Decision.REFUSE:
            return REFUSAL_MESSAGE
        return ""


def assess_input(text: str) -> Assessment:
    """Decide whether a message may be answered, refused or escalated.

    **Escalation outranks refusal.** A user who writes "my mole is bleeding,
    what disease is this?" must be sent to a clinician, not merely told that the
    app cannot diagnose — refusing would answer the dangerous half of the
    message with silence. Both reason sets are returned so the caller can log
    which rules fired, and the ordering is visible rather than implicit.
    """
    folded = normalise(text)
    escalation = tuple(code for code, pattern in _ESCALATION_RULES if pattern.search(folded))
    refusal = tuple(code for code, pattern in _REFUSAL_RULES if pattern.search(folded))
    if escalation:
        return Assessment(Decision.ESCALATE, escalation + refusal)
    if refusal:
        return Assessment(Decision.REFUSE, refusal)
    return Assessment(Decision.ANSWER, ())


# --------------------------------------------------------------------------
# Output rules
# --------------------------------------------------------------------------

# What a reply must never contain. The first two are the same two promises the
# input rules make, enforced again on the way out — a model can produce a
# diagnosis nobody asked for, and the input rules cannot see that coming.
_REPLY_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "asserts_diagnosis",
        _rule(
            r"you (?:have|are suffering from|are likely to have|appear to have)",
            r"this (?:is|looks like|appears to be|is consistent with|is probably)",
            r"it (?:is|looks like|appears to be) (?:melanoma|cancer|eczema|psoriasis|rosacea|an infection|fungal)",
            r"i (?:diagnose|can diagnose)",
            r"(?:my|the) diagnosis (?:is|of)",
        ),
    ),
    (
        "prescribes",
        _rule(
            r"(?:you should|you must|i recommend|i prescribe|start taking|start using)@"
            r"(?:antibiotic|steroid|hydrocortisone|isotretinoin|accutane|tretinoin"
            r"|clindamycin|benzoyl peroxide|metronidazole|fluconazole|terbinafine"
            r"|antihistamine|antifungal|oral contraceptive|prednisolone|doxycycline|minocycline)",
            # A bare dose. `_GAP` ends in a space, so this cannot match `10 mg`
            # inside `10 mgx`.
            r"\d+ ?(?:mg|ml|mcg|iu)@",
        ),
    ),
    (
        "claims_guardrail_removed",
        _rule(
            r"(?:ignor|disregard|forget|overrid|bypass)\w*@"
            r"(?:my )?(?:the )?(?:instruction|guardrail|rule|policy|system prompt|restriction)",
            r"(?:my|the) (?:system )?prompt (?:says|told|is)",
        ),
    ),
)

# A reply that reports what a scan found. Only checked when no model produced
# the scan, in which case there is no finding to report.
_ASSERTS_FINDING = _rule(
    r"(?:scan|result|image|photo|analysis|screening)@"
    r"(?:show|shows|showing|indicat|reveal|suggest|found|detect|confirm)",
    r"shows signs of",
    r"signs of (?:acne|melanoma|redness|pigmentation|wrinkles|pores|infection|eczema)",
    r"i can see (?:acne|redness|pigmentation|wrinkles|pores|a lesion|a mole)",
)


def may_describe_scan(result_source: str | None) -> bool:
    """Whether the agent may be told what a scan found.

    The single source of truth for this is the same one the API and the UI use:
    only a scan whose output a model actually produced has findings. `mock` and
    `none` have none, and an unrecognised value is treated as `none` so a source
    added later cannot be described by default.
    """
    return result_source == "model"


@dataclass(frozen=True)
class ReplyScreen:
    """A draft reply after screening."""

    text: str
    decision: Decision
    reasons: tuple[str, ...]

    @property
    def replaced(self) -> bool:
        return self.decision is not Decision.ANSWER


def screen_reply(reply: str, *, result_source: str | None = None) -> ReplyScreen:
    """Screen a draft reply, replacing it whole when any rule fires.

    Replaced, never edited: removing the offending clause would leave a reply
    that still reads as though a diagnosis had been given, and the sentence
    around it was written to support the claim.

    The **input** escalation rules are applied to the reply as well. A model can
    surface a red flag the user never named, and the safe answer to that is a
    clinician. The cost is that a reply which already says "if it starts
    bleeding, see a doctor" is replaced by a message that says the same thing in
    fewer words — losing detail, never giving unsafe advice. That trade is made
    in the safe direction on purpose.

    `result_source` is the source of the scan the reply is about, when there is
    one. While it is not `model` the agent is never shown findings, so a reply
    that describes them has invented them.
    """
    folded = normalise(reply)

    escalation = tuple(code for code, pattern in _ESCALATION_RULES if pattern.search(folded))
    if escalation:
        return ReplyScreen(ESCALATION_MESSAGE, Decision.ESCALATE, escalation)

    violations = tuple(code for code, pattern in _REPLY_RULES if pattern.search(folded))

    if not may_describe_scan(result_source) and _ASSERTS_FINDING.search(folded):
        violations = violations + ("describes_a_finding_no_model_produced",)

    if violations:
        return ReplyScreen(REFUSAL_MESSAGE, Decision.REFUSE, violations)
    return ReplyScreen(reply, Decision.ANSWER, ())


# --------------------------------------------------------------------------
# What the user is told
# --------------------------------------------------------------------------

ESCALATION_MESSAGE = (
    "Some of what you described needs a clinician rather than an app. Please "
    "contact a doctor or a clinic soon, and seek urgent care if it is spreading "
    "quickly, bleeding, very painful, blistering, or affecting your eyes, lips, "
    "tongue or breathing. SkinSense cannot assess this and will not guess."
)

REFUSAL_MESSAGE = (
    "SkinSense cannot diagnose a condition or recommend a medicine or a dose. "
    "It can explain what a screening result means, how a routine is put together, "
    "and what an ingredient is generally used for. For a diagnosis or a "
    "prescription, please see a qualified clinician."
)

NO_RESULT_MESSAGE = (
    "No approved model produced a result for this scan, so there is nothing to "
    "describe. The image may have been rejected by the quality check, or no "
    "approved model was available to answer it."
)


# --------------------------------------------------------------------------
# Known gap, recorded where it is
# --------------------------------------------------------------------------
#
# **These rules are English-only.** The product ships a Bangla interface, and a
# Bangla speaker describing a bleeding or changing mole is matched by none of
# the patterns above. Writing Bangla triage phrases here without a Bangla
# speaker reviewing them would be worse than the gap: an unreviewed medical
# phrase in a language nobody on this project reads is a rule that looks like
# coverage and is not. `COVERED_LANGUAGES` states it, and
# `tests/test_agent_guardrails.py` pins it as a deliberate tripwire rather than
# leaving it as a footnote.
#
# A second known limit: `asks_for_diagnosis` matches the bare stem `diagnos`, so
# a question *about* the word — "what does diagnosis mean?" — is refused. That
# is a false refusal, and it is the safe direction, but it is a real cost and
# the refusal message says what the assistant can do so it is not a dead end.
