# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A round that skips a ready published card while working an outside one is refused (W1942)."""

from __future__ import annotations

import json

from mikemol.expect import Having, That, needed

from mikemol.hooks import round_check


def _row(repo: str, symbol: str, rank: str) -> str:
    row: dict[str, str] = {
        "repo": repo,
        "symbol": symbol,
        "rank": rank,
        "size": "2",
        "salience": "1",
        "n_source": "x",
    }
    return json.dumps(row)


_FILE = (
    '{"as_of": "2026-10-25T03:00:00Z", "rows": [\n'
    + _row("mtools", "W9", "2")
    + ",\n"
    + _row("nemik", "W5", "1")
    + ",\n"
    + _row("mtools", "W7", "1")
    + "\n]}\n"
)
_ROUND = ["W7", "W9"]


def test_a_repositorys_round_is_read_by_lines_in_rank_order() -> None:
    """Only this repository's rows, best rank first; the stamp and closing lines are not rows."""
    That(round_check.round_symbols(_FILE, "mtools")).equals(_ROUND)
    That(round_check.round_symbols(_FILE, "nemik")).equals(["W5"])
    That(round_check.round_symbols("", "mtools")).equals([])
    That(round_check.round_symbols("not a round\n{bad\n", "mtools")).equals([])


def test_the_one_line_document_luthens_egress_gate_writes_and_the_lines_form_read_alike() -> None:
    """A filtered file is rewritten as ONE line; nemik's writer is a head and row lines."""
    rows = [_row("mtools", "W9", "2"), _row("mtools", "W7", "1"), _row("nemik", "W5", "1")]
    one_line = f'{{"as_of": "2026-10-25T08:00:00Z", "rows": [{",".join(rows)}]}}'
    Having(one_line).lacks("\n")
    That(round_check.round_symbols(one_line, "mtools")).equals(_ROUND)
    That(round_check.round_symbols(one_line, "nemik")).equals(["W5"])
    head = '{"as_of": "2026-10-25T08:00:00Z"}\n'
    lines = head + rows[0] + "\n" + rows[1] + "\n"
    That(round_check.round_symbols(lines, "mtools")).equals(_ROUND)


def test_the_recorded_round_file_of_nemiks_contract_test_reads_as_its_writer_meant() -> None:
    """A byte-for-byte copy of nemik's fixture (nemik:W1033, fae9d5c); a format change fails."""
    recorded = (
        '{"as_of": "2026-10-25T09:00:00Z"}\n'
        '{"repo": "alpha", "symbol": "W5", "rank": "1", "salience": "9"}\n'
        '{"repo": "alpha", "symbol": "W2", "rank": "2", "salience": "4.5"}\n'
        '{"repo": "beta", "symbol": "W1", "rank": "1", "salience": "0.4424"}\n'
    )
    That(round_check.round_symbols(recorded, "alpha")).equals(["W5", "W2"])
    That(round_check.round_symbols(recorded, "beta")).equals(["W1"])
    That(round_check.round_symbols(recorded, "mtools")).equals([])


def test_a_fresh_card_worked_while_an_aged_round_card_is_passed_over_is_refused() -> None:
    """The depth-first pattern: W20 is worked, ready round cards W7 and W9 are skipped."""
    refused = round_check.composition(_ROUND, ready={"W7", "W9", "W20"}, working={"W20"})
    That(len(refused)).equals(1)
    Having(refused[0]).contains("W7, W9 are in this repository's round and ready")
    That(refused[0].count("W20, which is not")).equals(1)
    Having(refused[0]).contains("--update W7 --status working; then W9, each the same way")


def test_one_skipped_card_is_refused_in_the_singular_without_a_then_clause() -> None:
    """With a single skipped card the sentence reads as before and carries no follow-up."""
    refused = round_check.composition(_ROUND, ready={"W7", "W20"}, working={"W7", "W20"})
    That(refused).equals([])
    refused = round_check.composition(_ROUND, ready={"W9", "W20"}, working={"W20"})
    That(len(refused)).equals(1)
    needed(refused[0].startswith("W9 is in this repository's round and ready"))
    Having(refused[0]).lacks("then")


def test_several_outside_cards_are_named_once_and_skipped_cards_keep_rank_order() -> None:
    """Outside cards are listed once, sorted; skipped ones follow the round's rank."""
    refused = round_check.composition(
        ["W9", "W7"], ready={"W7", "W9", "W20", "W3"}, working={"W20", "W3"}
    )
    That(len(refused)).equals(1)
    needed(refused[0].startswith("W9, W7 are in this repository's round and ready"))
    That(refused[0].count("includes W20, W3, which is not")).equals(1)
    Having(refused[0]).contains("take W9 first")


def test_the_round_worked_in_full_or_wholly_inside_is_admitted() -> None:
    """No card outside the round, or the whole ready round in the set: nothing is refused."""
    That(round_check.composition(_ROUND, {"W7", "W9"}, {"W7"})).equals([])
    That(round_check.composition(_ROUND, {"W7", "W9", "W20"}, {"W7", "W9", "W20"})).equals([])


def test_a_round_card_no_longer_ready_is_not_skipped_and_no_round_refuses_nothing() -> None:
    """A round card blocked or done since publication does not count; an empty round is silent."""
    That(round_check.composition(_ROUND, ready={"W9"}, working={"W9", "W20"})).equals([])
    That(round_check.composition([], ready={"W7"}, working={"W20"})).equals([])


def test_an_outside_umbrella_is_said_to_be_one_with_up_to_five_of_its_children() -> None:
    """W3131 (nemik:W2462): the sentence names the leaves and tells the session to mark one."""
    kids = ["W21", "W22", "W23", "W24", "W25", "W26"]
    refused = round_check.composition(
        _ROUND, ready={"W7", "W9"}, working={"W20"}, umbrellas={"W20": kids}
    )
    That(len(refused)).equals(1)
    needed(
        refused[0].endswith(
            "W20 is an umbrella (open work under it: W21, W22, W23, W24, W25): "
            "mark the leaf you are landing, not the umbrella."
        )
    )
    Having(refused[0]).lacks("W26")


def test_a_submit_names_the_stack_as_the_remedy_and_never_a_mark() -> None:
    """W3176: a submit judges the stack's cards, so `--status working` would change nothing."""
    refused = round_check.composition(_ROUND, ready={"W7", "W9"}, working={"W20"}, submit=True)
    That(len(refused)).equals(1)
    Having(refused[0]).contains("but the stack includes W20, which is not")
    Having(refused[0]).contains("take W7 first by putting it in the stack")
    Having(refused[0]).contains("then W9, each the same way")
    Having(refused[0]).lacks("--update")
    Having(refused[0]).lacks("--status working")


def test_a_submit_with_one_skipped_card_has_no_then_clause() -> None:
    """The singular reads as the mark form does: no follow-up for a single skipped card."""
    refused = round_check.composition(_ROUND, ready={"W9"}, working={"W20"}, submit=True)
    That(len(refused)).equals(1)
    needed(refused[0].startswith("W9 is in this repository's round and ready"))
    Having(refused[0]).lacks("then")


def test_the_marks_remedy_is_the_default_and_a_submit_admits_what_it_admitted() -> None:
    """The Stop hook still gets `--update ... --status working`; admission does not change."""
    marks = round_check.composition(_ROUND, ready={"W7", "W9"}, working={"W20"})
    That(marks).equals(
        round_check.composition(_ROUND, ready={"W7", "W9"}, working={"W20"}, submit=False)
    )
    Having(marks[0]).contains("--update W7 --status working")
    That(round_check.composition(_ROUND, {"W7", "W9"}, {"W7"}, submit=True)).equals([])
    That(round_check.composition([], ready={"W7"}, working={"W20"}, submit=True)).equals([])


def test_only_an_outside_card_that_is_an_umbrella_gets_the_sentence() -> None:
    """A leaf, an umbrella inside the round, and no map at all add nothing to the refusal."""
    plain = round_check.composition(_ROUND, ready={"W7", "W9"}, working={"W20"})
    That(round_check.composition(_ROUND, {"W7", "W9"}, {"W20"}, umbrellas={})).equals(plain)
    held = {"W7": ["W30"], "W9": ["W31"], "W20": []}
    That(round_check.composition(_ROUND, {"W7", "W9"}, {"W20"}, held)).equals(plain)
    Having(plain[0]).lacks("umbrella")
