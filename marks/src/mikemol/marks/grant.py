# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Grant a slot word: take the guards, build the Word from them, write it (W4385, github:W454).

⚑⚑ THE ONLY PATH THAT BUILDS A WORD TAKES NO GUARD TEXT. A `Draft` carries what the host decided
(the card, the ref, the tree, the holder, the base, the entries and the runs) and `grant` reads the
five guards itself (`guards.take`), so a word's readings are what the host showed at that moment and
never what the requester wrote. A guard that is not clear writes nothing, and the answer says which
and why.

⚑ HONEST LIMIT: `writer.write` refuses a word the reader would not read back as itself (the guard
readings included), but accepts any well-formed `Word`, because the writer is the record's own
module and every caller is the same user. This closes the path a requester would take, not the
store: the lease check at submit (W4562) and the guards read again then (W4564) bind.

CONSUMED BY: the host's grant of a word (W4564's slot-word tool).
"""

from dataclasses import dataclass
from pathlib import Path

from mikemol.marks import guards
from mikemol.marks.records import Entry, Word
from mikemol.marks.writer import NotWritten, Run, Written, default_run, write


@dataclass(frozen=True)
class Draft:
    """What the host decided to grant, without any guard reading.

    Attributes:
        repo: the repository the word is granted to, by directory name.
        card: the card the stack lands.
        ref: the ref the stack's tip is read from.
        tree: the tip's tree, in full.
        holder: who holds the slot.
        base: the origin main the word is granted over, in full.
        entries: the commits the word covers, oldest first; the last is the tip.
        runs: the runs the word admits, in order.

    """

    repo: str
    card: str
    ref: str
    tree: str
    holder: str
    base: str
    entries: tuple[Entry, ...]
    runs: tuple[str, ...]


def grant(
    root: Path, draft: Draft, tools: guards.Tools, run: Run = default_run
) -> Written | NotWritten | guards.Held:
    """Take the guards and, only when every one is clear, write the word.

    Returns:
        the written mark, `NotWritten` when the record or the write is refused, or the `Held`
        guard with its reason when the host is not clear.

    """
    if not draft.entries:
        return NotWritten("entries is empty; a word covers at least one commit")
    want = guards.Want(draft.repo, draft.base, draft.ref, draft.entries[-1].sha)
    taken = guards.take(root, want, tools, run)
    if isinstance(taken, guards.Held):
        return taken
    word = Word(
        repo=draft.repo,
        card=draft.card,
        ref=draft.ref,
        tree=draft.tree,
        holder=draft.holder,
        base=draft.base,
        entries=draft.entries,
        runs=draft.runs,
        guards=taken.guards,
    )
    return write(root, word, run)
