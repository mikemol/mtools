# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""An off-round stack is admitted and files one retro card naming each card's cause (W3314)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import round_retro, round_wire
from mikemol.hooks.tick_release import WRITER_ENV

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

_UNEXPLAINED = "the queue does not say why"


def _card(
    symbol: str,
    status: str,
    *,
    enables: tuple[str, ...] = (),
    blocked_on: tuple[str, ...] = (),
    title: str = "",
) -> dict[str, object]:
    card: dict[str, object] = {
        "symbol": symbol,
        "status": status,
        "enables": list(enables),
        "blocked_on": list(blocked_on),
        "title": title,
    }
    return card


def _checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *cards: dict[str, object]
) -> tuple[Path, Path]:
    """Build a checkout whose round holds W1 alone, with a writer that records its arguments.

    Returns:
        the checkout and the file the stand-in writer appends its arguments to.

    """
    checkout = tmp_path / "mtools"
    (checkout / ".claude").mkdir(parents=True)
    queue = checkout / ".claude" / "paths-forward.json"
    doc: dict[str, object] = {"waypoints": list(cards)}
    queue.write_text(json.dumps(doc), encoding="utf-8")
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    row = '{"repo": "mtools", "symbol": "W1", "rank": "1", "salience": "1"}'
    round_file = tmp_path / "round.json"
    round_file.write_text(f'{{"as_of": "{stamp}"}}\n{row}\n', encoding="utf-8")
    monkeypatch.setenv(round_wire.ENV, str(round_file))
    log = tmp_path / "argv"
    writer = tmp_path / "writer"
    writer.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" >> {log}\necho W9 added\n', encoding="utf-8")
    writer.chmod(0o755)
    monkeypatch.setenv(WRITER_ENV, str(writer))
    return checkout, log


def test_an_off_round_stack_files_a_card_with_causes_and_the_cards_passed_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The retro names the blocked enabler that keeps W7 unranked, and W1 as passed over."""
    checkout, log = _checkout(
        tmp_path,
        monkeypatch,
        _card("W1", "ready"),
        _card("W7", "working"),
        _card("W8", "blocked", enables=("W7",)),
    )
    note = str(round_retro.retro(checkout, frozenset({"W7"})))
    Having(note).contains("off-round stack admitted")
    Having(note).contains("W7: an umbrella")
    Having(note).contains("W8 (blocked)")
    Having(note).contains("Round cards passed over: W1.")
    Having(note).contains("retro card filed: W9 added")
    argv = log.read_text(encoding="utf-8").splitlines()
    That(argv[:2]).equals(["--state", str(checkout / ".claude" / "paths-forward.json")])
    That(argv[2:4]).equals(["--add", "Retro: off-round stack W7 left the published round"])
    That(argv[4]).equals("--next")
    Having(argv[5]).contains("W8 (blocked)")
    Having(argv[5]).contains("the stack may not have landed")
    That(argv[6:]).equals(["--caused-by", "W7"])


def test_a_ready_parent_over_a_blocked_leaf_alone_is_named_on_the_retro_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The edge the writer admits: W7 enables nothing and its only open child is blocked."""
    checkout, log = _checkout(
        tmp_path,
        monkeypatch,
        _card("W1", "ready"),
        _card("W7", "ready"),
        _card("W8", "blocked", enables=("W7",)),
    )
    said = "W7: an umbrella, which is not ranked, with open work directly under it: W8 (blocked)"
    Having(str(round_retro.retro(checkout, frozenset({"W7"})))).contains(said)
    Having(log.read_text(encoding="utf-8").splitlines()[5]).contains(said)


def test_an_on_round_stack_files_nothing_and_says_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The control: a stack inside the round leaves no card and no note."""
    checkout, log = _checkout(tmp_path, monkeypatch, _card("W1", "ready"))
    round_retro.admit(checkout, frozenset({"W1"}))
    holds(not capsys.readouterr().err)
    holds(not log.exists())


def test_admit_writes_the_note_on_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The submit shows the note, prefixed with the tool's name."""
    checkout, _log = _checkout(tmp_path, monkeypatch, _card("W1", "ready"), _card("W7", "ready"))
    round_retro.admit(checkout, frozenset({"W7"}))
    needed(capsys.readouterr().err.startswith("mikemol-commit: off-round stack admitted"))


def test_an_open_retro_card_is_not_minted_again_and_a_done_one_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A resubmitted stack files once; the same departure after its retro closed files again."""
    title = "Retro: off-round stack W7 left the published round"
    held = _card("W9", "ready", title=title)
    checkout, log = _checkout(
        tmp_path, monkeypatch, _card("W1", "ready"), _card("W7", "ready"), held
    )
    Having(str(round_retro.retro(checkout, frozenset({"W7"})))).contains("already open")
    holds(not log.exists())
    queue = checkout / ".claude" / "paths-forward.json"
    held["status"] = "done"
    cards = [_card("W1", "ready"), _card("W7", "ready"), held]
    doc: dict[str, object] = {"waypoints": cards}
    queue.write_text(json.dumps(doc), encoding="utf-8")
    Having(str(round_retro.retro(checkout, frozenset({"W7"})))).contains("retro card filed")
    needed(log.exists())


def test_the_co_lander_is_not_called_outside(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2219 riding beside another card is not an outside card of the retro."""
    checkout, _log = _checkout(tmp_path, monkeypatch, _card("W1", "ready"), _card("W7", "ready"))
    note = str(round_retro.retro(checkout, frozenset({"W7", round_wire.CO_LANDER})))
    Having(note).lacks(round_wire.CO_LANDER)
    alone = str(round_retro.retro(checkout, frozenset({round_wire.CO_LANDER})))
    Having(alone).contains(f"{round_wire.CO_LANDER}: not a card of this queue")


def test_a_writer_that_fails_or_is_missing_is_said_and_nothing_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The note says the card was not filed, with the writer's exit and words."""
    checkout, _log = _checkout(tmp_path, monkeypatch, _card("W1", "ready"), _card("W7", "ready"))
    writer = tmp_path / "writer"
    writer.write_text("#!/bin/sh\necho no such flag >&2\nexit 3\n", encoding="utf-8")
    note = str(round_retro.retro(checkout, frozenset({"W7"})))
    Having(note).contains("NOT filed: the writer exited 3: no such flag")
    monkeypatch.setenv(WRITER_ENV, "")
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    note = str(round_retro.retro(checkout, frozenset({"W7"})))
    Having(note).contains("NOT filed: no mikemol-paths-forward was found")


def test_admit_hands_back_a_retro_that_was_not_filed_and_nothing_when_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4868: a missing or failing writer comes back as the refusal; a filed card as None."""
    checkout, _log = _checkout(tmp_path, monkeypatch, _card("W1", "ready"), _card("W7", "ready"))
    monkeypatch.setenv(WRITER_ENV, "")
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    refused = round_retro.admit(checkout, frozenset({"W7"}))
    Having(str(refused)).contains(f"{round_retro.NOT_FILED}: no mikemol-paths-forward was found")
    writer = tmp_path / "writer"
    writer.write_text("#!/bin/sh\necho no such flag >&2\nexit 3\n", encoding="utf-8")
    writer.chmod(0o755)
    monkeypatch.setenv(WRITER_ENV, str(writer))
    failed = round_retro.admit(checkout, frozenset({"W7"}))
    Having(str(failed)).contains(f"{round_retro.NOT_FILED}: the writer exited 3")


def test_inputs_gone_after_the_judgement_are_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A round file that cannot be read again leaves a note carrying the judgement."""
    monkeypatch.setenv(round_wire.ENV, str(tmp_path / "gone.json"))

    def judged(_directory: Path, _stack: frozenset[str]) -> str:
        return "the judgement"

    monkeypatch.setattr(round_retro, "now_reason", judged)
    note = str(round_retro.retro(tmp_path, frozenset({"W7"})))
    needed(note.endswith("inputs unreadable: the judgement"))


def test_a_stack_the_round_has_nothing_against_reads_no_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With nothing against the stack there is no note, even where no queue or round file is."""
    monkeypatch.setenv(round_wire.ENV, str(tmp_path / "gone.json"))

    def clear(_directory: Path, _stack: frozenset[str]) -> None:
        return None

    monkeypatch.setattr(round_retro, "now_reason", clear)
    That(round_retro.retro(tmp_path, frozenset({"W7"}))).is_same(None)


def test_each_cause_is_read_from_the_queue() -> None:
    """Absent, unranked status, a card waited for, a done feeder, and a card nothing explains."""
    queue: object = {
        "waypoints": [
            _card("W2", "blocked"),
            _card("W3", "ready", blocked_on=("mtools:W4", "operator: act")),
            _card("W4", "ready"),
            _card("W5", "working"),
            _card("W6", "done", enables=("W5",)),
            _card("W10", "blocked", enables=("mtools:W11",)),
            _card("W11", "ready"),
        ]
    }
    That(round_retro.cause(queue, "W1", "mtools")).equals("not a card of this queue")
    needed(round_retro.cause(queue, "W2", "mtools").startswith("stored blocked, and only ready"))
    needed(round_retro.cause(queue, "W3", "mtools").endswith("under it: W4 (ready)"))
    needed(round_retro.cause(queue, "W5", "mtools").startswith(_UNEXPLAINED))
    needed(round_retro.cause(queue, "W11", "mtools").endswith("under it: W10 (blocked)"))
    That(round_retro.cause({}, "W5", "mtools")).equals("not a card of this queue")


def test_a_writer_that_cannot_be_executed_or_speaks_no_utf8_does_not_raise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R912: neither ends the submit; each is said."""
    checkout, _log = _checkout(tmp_path, monkeypatch, _card("W1", "ready"), _card("W7", "ready"))
    writer = tmp_path / "writer"
    writer.write_bytes(b"not a program\n")
    Having(str(round_retro.retro(checkout, frozenset({"W7"})))).contains("could not be run")
    writer.write_bytes(b"#!/bin/sh\nprintf '\\377\\376'\n")
    Having(str(round_retro.retro(checkout, frozenset({"W7"})))).contains("could not be run")


def test_a_round_republished_to_hold_the_stack_between_the_reads_files_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R912, the interleaving forced: judged off-round, then read as holding every card."""
    checkout, log = _checkout(tmp_path, monkeypatch, _card("W1", "ready"))

    def judged(_directory: Path, _stack: frozenset[str]) -> str:
        return "the judgement of the older round"

    monkeypatch.setattr(round_retro, "now_reason", judged)
    That(round_retro.retro(checkout, frozenset({"W1"}))).is_same(None)
    holds(not log.exists())
