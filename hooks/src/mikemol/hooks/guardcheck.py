# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""W4382: the submit's pace, shard, cards and build-files verdicts, read before a stack is sent.

`mikemol-commit REPO --stack FILE --freeze-ref REF --check-guards` freezes the stack as a submit
would, names that snapshot to the two guards the way the submit does (`SNAP_ENV`), and prints what
each says. ⚑ A TOUCH IS NOT A PAYDOWN, AND A GUARD READ WITHOUT THE SNAPSHOT CANNOT TELL (W4382):
`ratchet_pace.falls` keeps the touch it had for any ratchet the stack does not freeze, so a script
that called `refusal` with no snapshot read `hooks/pyproject.toml` as paid for a stack whose frozen
copy counts 7 against HEAD's 7, and a stack the submit would refuse read as clear. This mode is the
pre-submit check the submit itself would make, so there is no second reading to drift from it.

The freeze reads a commit (`--freeze-ref`) without writing to the repository; `--freeze-from DIR`
hashes DIR's files into the object store as a submit does. The snapshot file is written under a
temporary directory and removed.

CONSUMED BY: `commit_kata.check_guards_cmd`.
"""

import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from mikemol.hooks import ratchet_pace, shardgate, stackbuildfiles, stackcards, stacksnap
from mikemol.hooks.isolated import EnvRunner
from mikemol.hooks.stackfreeze import SNAP_ENV
from mikemol.hooks.stackrun import items_of

CHECK_FLAG = "--check-guards"
NONE = stackcards.NONE
"""What a guard that says nothing is printed as: it refused nothing it could read."""


@dataclass(frozen=True, slots=True)
class Verdicts:
    """The lines to print and whether every guard said nothing."""

    lines: tuple[str, ...]
    clear: bool


def verdicts(
    root: Path,
    stack_file: Path,
    source: stacksnap.Source,
    env: Mapping[str, str],
    run: EnvRunner,
) -> Verdicts:
    """Freeze a stack from `source` and ask the pace and the shard guard what a submit would.

    A third line, `cards:`, names each entry's card the live queue stores blocked or does not
    hold (W4899); a stack with one is not clear. The shard line says `no reading (...)` when the
    store gave the guard nothing to judge a touched grid by (W4962): said, never a refusal, so it
    does not make a stack unclear. A fourth line, `build:`, is the build-files refusal the submit
    raises for a frozen BUILD or .bzl file naming a source nothing carries (W4643): a stack the
    submit would refuse for it is not clear here either.

    Returns:
        the guards' words, pace first, then shard, cards and build; a stack file the entries reader
        rejects is one line saying so, and is not clear.

    """
    items = items_of(stack_file)
    if isinstance(items, str):
        return Verdicts((f"stack: {items}",), clear=False)
    entries = [stacksnap.freeze(source, item.paths, run) for item in items]
    with tempfile.TemporaryDirectory(prefix="guardcheck-") as scratch:
        snap = Path(scratch) / "stack.snap"
        stacksnap.dump(snap, entries)
        held = {**env, SNAP_ENV: str(snap)}
        pace = ratchet_pace.refusal(root, stack_file, held)
        shard = shardgate.judge(root, stack_file, held)
        build = stackbuildfiles.refusal(root, stack_file, str(snap), run)
    carried = [
        (place, stackcards.cards_of(item.waypoint, item.cards, item.subject))
        for place, item in enumerate(items, start=1)
    ]
    cards = stackcards.report(stackcards.read_queue(root), carried)
    said = shard.refusal or shard.gap or NONE
    lines = (
        f"pace: {pace or NONE}",
        f"shard: {said}",
        f"cards: {cards.text}",
        f"build: {build or NONE}",
    )
    clear = pace is None and not shard.refusal and cards.clear and build is None
    return Verdicts(lines, clear=clear)
