# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Nesting, anchoring, and the refusals — the failures that are invisible in output.

⚑⚑⚑ THE NESTING CASE IS THE ONE A LINE-REGEX FAILS SILENTLY. A `##` containing a `###` must
extend PAST the child; ending at the next header of any level produces a correct-looking SHORT
section, and nothing in the output says it is short. A reader cannot see the defect, which is why
it needs a case rather than review.

⚑⚑ THE BACKTICK CASE HAS A MEASURED COST. A heading carrying inline markup renders without it, so
raw-line anchoring never matched — and because the scan is a forward cursor, that heading and
EVERY SECTION AFTER IT vanished. Measured on one governed document: 3 of 9 headings carried
backticks, so a third of the file was unreachable while the header listing showed it fine.

⚑ AND AMBIGUITY MUST REFUSE, because the caller is usually about to write. Picking the earlier of
two matching sections is the silent-wrong-target class, and a rewrite is not recoverable by
re-running.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.mdstruct import spans

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.needs_pandoc

_FIXTURE = """# Top

intro line

## Parent

parent body

### Child

child body

## Sibling

```sh
# not a heading
```

## Using `make -j` here

backticked body
"""

# `## Parent` starts at line 5 and must extend PAST `### Child` to `## Sibling` at line 13.
_PARENT_START, _PARENT_END = 5, 13

# The five headings the document declares, by level, in order.
_LEVELS = [1, 2, 3, 2, 2]


# ⚑ CALLED, NOT BARE: the overloaded decorator's bare form collapses this fixture to `Any`.
@pytest.fixture()
def document(doc: Path) -> Path:
    """Write the fixture document.

    Returns:
        The path that was written, so every arm reads the SAME file the fixture created.
        ⚑ Returning it rather than letting each test rebuild the path is what keeps the
        two in step: a reconstructed path is a second spelling of one location, and the
        arm then measures whichever of the two it happened to name.

    """
    doc.write_text(_FIXTURE, encoding="utf-8")
    return doc


def test_a_parent_span_contains_its_child(document: Path) -> None:
    """A section ends at the next SAME-OR-SHALLOWER header, not the next header.

    ⚑ THE SILENT FAILURE. Ending at `### Child` would report a two-line `## Parent` that looks
    entirely plausible, and every consumer — read, replace, append — would act on the wrong
    range.
    """
    parent = next(s for s in spans.spans(document) if s.text == "Parent")
    That((parent.start, parent.end)).equals((_PARENT_START, _PARENT_END))


def test_the_parent_span_would_be_shorter_under_the_naive_rule(document: Path) -> None:
    """A POSITIVE CONTROL: the naive rule gives a DIFFERENT answer here.

    ⚑ A CASE THAT CANNOT FAIL IS NOT A CASE. If the fixture had no nested heading, the case
    above would pass under both the correct and the naive rule, and the regression fence would
    be decorative. This asserts the child's own start is strictly inside the parent — so the two
    rules genuinely disagree on this document.
    """
    found = spans.spans(document)
    parent = next(s for s in found if s.text == "Parent")
    child = next(s for s in found if s.text == "Child")
    holds(parent.start < child.start < parent.end)


def test_every_heading_is_anchored(document: Path) -> None:
    """No heading is dropped — including the backticked one and everything after it.

    ⚑ THE FORWARD CURSOR MAKES ONE MISS CASCADE. A heading that fails to anchor does not merely
    go missing; the scan never advances past it, so every later section is lost too.
    """
    That([s.level for s in spans.spans(document)]).equals(_LEVELS)


def test_a_backticked_heading_resolves(document: Path) -> None:
    """The heading carrying inline markup is present by name.

    ⚑ NAMED EXPLICITLY, not merely counted. A level list can match while the wrong heading
    occupies a slot; asserting the text is what ties this case to the recorded defect.
    """
    needed(any("make -j" in s.text for s in spans.spans(document)))


def test_a_fenced_hash_opens_no_section(document: Path) -> None:
    """A `#` inside a fence does not become a span boundary."""
    holds(not any("not a heading" in s.text for s in spans.spans(document)))


def test_an_ambiguous_needle_refuses_and_names_both(document: Path) -> None:
    """A substring matching two headings raises, naming the candidates.

    ⚑ THE MESSAGE IS PART OF THE CONTRACT. A refusal that does not say WHICH sections collided
    leaves the caller to re-derive the ambiguity that the tool already computed.
    """
    with pytest.raises(LookupError) as caught:
        spans.find_section(document, "i")
    message = str(caught.value)
    needed("Parent" in message or "Sibling" in message)
    Having(message).contains("REFUSING")


def test_a_missing_needle_refuses(document: Path) -> None:
    """A needle matching nothing raises rather than returning empty."""
    with pytest.raises(LookupError):
        spans.find_section(document, "no-such-heading")


def test_an_unambiguous_needle_resolves(document: Path) -> None:
    """A POSITIVE CONTROL for the two refusals above.

    ⚑ WITHOUT THIS, A FINDER THAT REFUSED EVERYTHING would pass both refusal cases. This is the
    arm that proves the refusals are discriminating rather than total.
    """
    That(spans.find_section(document, "Child").text).equals("Child")


# ⚑⚑⚑ A CONTAINMENT CASE, WHICH THE FIXTURE ABOVE DOES NOT HAVE. `Parent`/`Child`/`Sibling` are
# pairwise distinct, so no substring of one is a substring of another and the arms below would
# measure nothing against it. The shape that matters is a heading WHOLLY CONTAINED in a longer one.
_CONTAINED = """# Ⓝ31 residue — what the pass left behind

long-heading body

## Residue

short-heading body
"""


# ⚑ CALLED, NOT BARE: same reason as `document` above.
@pytest.fixture()
def contained(doc: Path) -> Path:
    """Write a document whose second heading is wholly inside the first.

    Returns:
        The path to that document. ⚑ THE CONTAINMENT IS THE SUBJECT: `Residue` is a substring of
        `Ⓝ31 residue — what the pass left behind`, so every substring of the short heading also
        appears in the long one and the substring finder can never separate them.

    """
    doc.write_text(_CONTAINED, encoding="utf-8")
    return doc


def test_a_contained_heading_is_unreachable_by_every_substring(contained: Path) -> None:
    """⚑⚑⚑ THE AMBIGUITY REFUSAL IS A DEAD END FOR A CONTAINED HEADING, NOT A PROMPT.

    `find_section`'s refusal tells a caller to be more specific, and for a heading wholly inside
    another there IS no more specific substring — every one of them matches the container too.
    ⚑⚑ MEASURED EXHAUSTIVELY rather than by trying three: all 27 substrings of `Residue` fail,
    each either matching both headings or neither. Reported by `linux-sources-94` from substrate's
    `md_spans`, which carries an `exact` keyword for exactly this; the claim was checked here
    before the API was changed, because a peer's claim is a claim and not a datum.

    ⚑ AND `find_section` IS A WRITE TARGET — `replace_section` and `append_to_section` both pass
    `needle` straight through — so a refusal the caller cannot escape means hand-editing the
    document, which is what the structural editor exists to replace.
    """
    short = "Residue"
    subs = {short[i:j] for i in range(len(short)) for j in range(i + 1, len(short) + 1)}
    # ⚑ POSITIVE CONTROL: an empty substring set would make the loop below vacuous.
    subs = needed(subs, "no substrings generated — this arm would pass having tried nothing")

    reached: list[str] = []
    for needle in subs:
        try:
            hit = spans.find_section(contained, needle)
        except LookupError:
            continue
        if hit.text == short:
            reached.append(needle)
    holds(
        not reached,
        (
            f"{len(reached)} substring(s) reached the contained heading, so the substring finder "
            f"can separate them after all and `exact=` is not needed: {sorted(reached)}"
        ),
    )


def test_exact_reaches_the_contained_heading_the_substring_finder_cannot(contained: Path) -> None:
    """⚑⚑ THE ESCAPE, AND IT IS THE ARM THE PREVIOUS ONE EXISTS TO MOTIVATE.

    With `exact=True` the needle must EQUAL the heading, so a contained heading is namable by its
    own full text — the one thing no substring can do. Operator ruling 2026-09-12: take substrate's
    spelling, so a migrating caller changes its import and nothing else.
    """
    That(spans.find_section(contained, "Residue", exact=True).text).equals("Residue")


def test_exact_still_refuses_a_needle_that_is_no_headings_full_text(contained: Path) -> None:
    """⚑ THE F-ARM FOR `exact`, WITHOUT WHICH IT COULD BE A FINDER THAT ACCEPTS ANYTHING.

    `residu` is a substring of a heading and the full text of none, so the substring finder would
    resolve it and the exact finder must not. An `exact` that fell back to substring matching on a
    miss would pass the arm above while changing nothing.
    """
    with pytest.raises(LookupError):
        spans.find_section(contained, "residu", exact=True)


def test_exact_is_case_folded_like_the_substring_finder(contained: Path) -> None:
    """⚑ ONE PREDICATE, TWO MODES — the casefold is not the thing `exact` changes.

    A caller typing a heading in the wrong case is making the same mistake in either mode, and
    having `exact` be case-SENSITIVE while the default is not would make the flag change two
    properties at once. This repository has measured that shape as its own defect class.
    """
    That(spans.find_section(contained, "residue", exact=True).text).equals("Residue")


def test_enclosing_is_a_chain_outermost_first(document: Path) -> None:
    """A line inside a subsection reports every container, outermost first.

    ⚑ THE EDITABLE UNIT IS THE INNERMOST and the readable address is the whole chain, so the
    caller must not have to guess which one the function meant.
    """
    chain = spans.enclosing(spans.spans(document), 10)
    That([s.text for s in chain]).equals(["Top", "Parent", "Child"])


# ⚑⚑ PUNCTUATION AS TYPED. With pandoc's `smart` extension on in the AST reader, `'` became
# U+2019, `--` an en dash and `...` an ellipsis in every heading, so a needle typed on a keyboard
# found nothing — a refusal blaming the caller's spelling. Operator ruling: show as typed.
_TYPED = """# Top

## The rule's scope

text

## A -- B ... C

more
"""


def test_a_typed_apostrophe_finds_its_heading(doc: Path) -> None:
    """A needle with a straight `'` finds the heading typed with one, and shows it as typed.

    ⚑ POSITIVE CONTROL in the same function: a needle no heading contains still refuses, so the
    find is discriminating rather than a finder that now accepts anything.
    """
    doc.write_text(_TYPED, encoding="utf-8")
    That(spans.find_section(doc, "rule's").text).equals("The rule's scope")
    with pytest.raises(LookupError):
        spans.find_section(doc, "rule's absent")


def test_a_typed_dash_and_ellipsis_find_their_heading(doc: Path) -> None:
    """`--` and `...` survive into heading text rather than becoming an en dash and an ellipsis."""
    doc.write_text(_TYPED, encoding="utf-8")
    That(spans.find_section(doc, "A -- B ... C", exact=True).text).equals("A -- B ... C")


# ⚑⚑ S1: A FENCED `#` LINE WITH THE SAME TEXT AS A REAL HEADING. Each candidate line used to be
# rendered ALONE, so the fenced `# Setup` rendered as a heading and the forward cursor bound the
# document's real `## Setup` to the line inside the fence. The fixture above has a fenced `#`
# too, but its text matches no heading, so it could never be mis-bound: this one can.
_FENCED_TWIN = """# Top

```sh
# Setup
echo hi
```

## Setup

body
"""

_UNFENCED_TWIN = """# Top

## Setup

body
"""

# 1-indexed line of the REAL `## Setup` in each document, derived from the text, not counted.
_FENCED_SETUP_LINE = _FENCED_TWIN.split("\n").index("## Setup") + 1
_UNFENCED_SETUP_LINE = _UNFENCED_TWIN.split("\n").index("## Setup") + 1
# 1-indexed line of the fenced `# Setup`, derived the same way.
_FENCED_TWIN_LINE = _FENCED_TWIN.split("\n").index("# Setup") + 1


def test_a_fenced_twin_does_not_anchor_the_real_heading(doc: Path, tmp_path: Path) -> None:
    """The real `## Setup` anchors at its own line, not at the `# Setup` inside the fence.

    ⚑ POSITIVE CONTROL in the same function: without the fence, `## Setup` anchors at its own
    line — so the arm measures the fence, not a finder that anchors nothing.
    """
    doc.write_text(_FENCED_TWIN, encoding="utf-8")
    That(spans.find_section(doc, "Setup", exact=True).start).equals(_FENCED_SETUP_LINE)
    control = tmp_path / "unfenced.md"
    control.write_text(_UNFENCED_TWIN, encoding="utf-8")
    That(spans.find_section(control, "Setup", exact=True).start).equals(_UNFENCED_SETUP_LINE)


def test_a_fenced_twin_is_contained_by_the_section_before_it_only(doc: Path) -> None:
    """The fenced line's container chain is `Top` alone — Top's body, not Setup's heading.

    ⚑ THIS IS WHAT `grep` PRINTS AS A MATCH'S ADDRESS, so a mis-anchor labels every hit in the
    fence as belonging to a section that has not started yet.
    """
    doc.write_text(_FENCED_TWIN, encoding="utf-8")
    chain = spans.enclosing(spans.spans(doc), _FENCED_TWIN_LINE)
    That([s.text for s in chain]).equals(["Top"])
