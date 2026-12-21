# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The trees a repository's pycheck ratchet judges only grow (W3103, W4091).

⚑ THE TREES ONLY GROW, like the retired list, and there is no tombstone form: a tree is never
retired, so a list that leaves one out would let findings in it go unjudged while the count reads
lower. But a tree is LOST ONLY IF HEAD JUDGED IT AND THE STAGED TREE STILL HOLDS IT: what HEAD
judged is its effective list (the declared trees, or the default four when it declared none) cut to
the trees its own tree held as directories, since a tree that was not there judged nothing, and a
tree whose directory goes in the same stage took its code with it. Without that cut a repository
with no `checks/` or `tools/` could never declare a list, and one that deletes its `tools/` could
neither keep nor drop it. A listed parent still covers a tree under it, by path part. Adding a tree
is not refused here: it raises the count, and the rebaseline guard owns that.

CONSUMED BY: `cli` (`mikemol-ratchet trees`), which asks git which trees HEAD held.
"""

from collections.abc import Collection
from pathlib import PurePosixPath

from mikemol.ratchet.declaration import NAME, PYCHECK, TREES, Trees


def lost_trees(
    before: Trees, after: Trees, at_head: Collection[str], now: Collection[str]
) -> list[str]:
    """Name every tree HEAD judged that the staged declaration no longer judges.

    Args:
        before: HEAD's effective trees.
        after: the staged declaration's effective trees.
        at_head: the trees that were directories in HEAD's tree.
        now: the trees that are directories in the staged tree.

    Returns:
        one line per lost tree, in the order HEAD held them; empty when every one is still judged,
        was never there to judge, or went with its directory.

    """
    kept = [PurePosixPath(tree).parts for tree in after.listed]
    return [
        f"{NAME}: {PYCHECK}.{TREES} drops {tree}: the trees a ratchet judges only grow"
        for tree in before.listed
        if tree in at_head
        and tree in now
        and not any(PurePosixPath(tree).parts[: len(parts)] == parts for parts in kept)
    ]
