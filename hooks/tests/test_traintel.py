# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A train is one span with its counts as fields, sent only when something was joined (W1676)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import traintel

if TYPE_CHECKING:
    from collections.abc import Sequence

_WINDOW = (1_000, 2_000)
_ENV = {"MIKEMOL_ENDPOINTS": "x", "MIKEMOL_OTLP_BIN": "/bin/otlp"}
_NO_STORE = {"MIKEMOL_OTLP_BIN": "/bin/otlp"}
_BAD = traintel.Stats(joined=3, gates=4, bisect_steps=2, rounds=2, landed=2, refused=1)
_GOOD = traintel.Stats(joined=3, gates=1, rounds=1, landed=3)


def test_the_argv_carries_the_service_window_status_and_every_count_as_a_field() -> None:
    """A refused stack makes the span an error; the counts are fields a panel can group by."""
    argv = traintel.argv_for("/bin/otlp", "mtools", _BAD, _WINDOW)
    That(argv[:2]).equals(["/bin/otlp", "trace"])
    That(argv[argv.index("--service") + 1]).equals("mikemol-train")
    That(argv[argv.index("--status") + 1]).equals("ERROR")
    That(argv[argv.index("--start-ns") + 1]).equals("1000")
    That(argv[argv.index("--end-ns") + 1]).equals("2000")
    fields = [argv[i + 1] for i, a in enumerate(argv) if a == "--field"]
    Having(fields).contains("gates=4")
    Having(fields).contains("bisect_steps=2")
    Having(fields).contains("joined=3")
    good = traintel.argv_for("/bin/otlp", "mtools", _GOOD, _WINDOW)
    That(good[good.index("--status") + 1]).equals("OK")


def test_emit_spawns_once_for_a_joined_train_and_never_for_a_train_of_one() -> None:
    """A leader that joined nobody is not a train and leaves no record."""
    spawned: list[Sequence[str]] = []
    needed(traintel.emit("mtools", _GOOD, _WINDOW, _ENV, spawned.append))
    That(len(spawned)).equals(1)
    alone = traintel.Stats(joined=1, gates=1, rounds=1, landed=1)
    holds(not traintel.emit("mtools", alone, _WINDOW, _ENV, spawned.append))
    That(len(spawned)).equals(1)


_SAMPLES = len((traintel.CONSIDERED, traintel.FOLLOWERS))


def test_the_considered_counter_is_a_metric_of_one_labelled_by_repo_alone() -> None:
    """W1732: name, value 1, namespace the repo, and no followers label to multiply series."""
    argv = traintel.considered_argv("/bin/otlp", "mtools")
    That(argv[:2]).equals(["/bin/otlp", "metric"])
    That(argv[argv.index("--name") + 1]).equals("mikemol.train.considered")
    That(argv[argv.index("--value") + 1]).equals("1")
    That(argv[argv.index("--namespace") + 1]).equals("mtools")
    holds(not any(part.startswith("followers=") for part in argv))


def test_the_followers_count_is_the_value_of_its_own_metric() -> None:
    """The control: the count a label used to carry is the sample value, labelled by repo alone."""
    argv = traintel.followers_argv("/bin/otlp", "mtools", 5)
    That(argv[argv.index("--name") + 1]).equals("mikemol.train.followers")
    That(argv[argv.index("--value") + 1]).equals("5")
    That([argv[i + 1] for i, a in enumerate(argv) if a == "--field"]).equals(["repo=mtools"])


def test_consider_ticks_even_when_nobody_was_found_and_is_silent_without_a_store() -> None:
    """Unlike the train span, both samples are sent for zero followers, so a quiet one is dark."""
    spawned: list[Sequence[str]] = []
    needed(traintel.consider("mtools", 0, _ENV, spawned.append))
    That(len(spawned)).equals(_SAMPLES)
    holds(not traintel.consider("mtools", 0, _NO_STORE, spawned.append))
    That(len(spawned)).equals(_SAMPLES)


def test_no_store_or_a_failed_spawn_sends_nothing_and_raises_nothing() -> None:
    """Fire and forget: a missing store or a spawn error never reaches the verdict."""
    spawned: list[Sequence[str]] = []
    holds(not traintel.emit("mtools", _GOOD, _WINDOW, _NO_STORE, spawned.append))

    def failing(_argv: Sequence[str]) -> None:
        raise OSError

    holds(not traintel.emit("mtools", _GOOD, _WINDOW, _ENV, failing))
    holds(not spawned)
