# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Land a gated stack: move HEAD to its tip, refresh the real index, let the repo push (W1163).

The commits are built by `stackland.build` and the tip is judged once by `stackgate.gate_tip`; this
is the step that makes them real, and it is the only one that touches a ref.

⚑ `update-ref HEAD <tip> <start>` CARRIES THE OLD VALUE. If a peer or the host flush moved HEAD
while the gate ran, git refuses the update and nothing moves: that is RACED, with the stack
unreachable and harmless. A plain `update-ref` or a `reset` would overwrite the peer's commit.

⚑ THE PUSH IS THE REPOSITORY'S OWN: `update-ref` runs no post-commit hook, so the hook is run by
name (`git hook run --ignore-missing post-commit`), which gives the push, the divergence advice and
the abandoned-push wording exactly as a single commit does. The caller then asks `published()` of
each sha, so a failed push reads LOCAL and not PUSHED.

See `.claude/design/stack-land.md`. CONSUMED BY: the stack mode of `mikemol-commit` (W1162).
"""

import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from mikemol.hooks.isolated import Done, EnvRunner, refresh_index, refresh_tree, stale_tree

_LITERAL = {"GIT_LITERAL_PATHSPECS": "1"}


@dataclass(frozen=True)
class Landing:
    """What landing did: whether HEAD moved, why not if it did not, and the notes to print."""

    moved: bool
    reason: str
    notes: tuple[str, ...]


def land(
    root: Path, commits: Sequence[str], start: str, paths: Sequence[str], run: EnvRunner
) -> Landing:
    """Move HEAD from `start` to the last of `commits`, refresh the index, let the hook push.

    Returns:
        the landing: not moved (with git's reason) when HEAD was no longer `start`, else the
        index refresh line and the post-commit hook's output.

    """
    tip = commits[-1]
    moved = run(["update-ref", "-m", "mikemol-commit stack", "HEAD", tip, start], {}, root)
    if moved.returncode != 0:
        why = moved.stderr.strip() or "HEAD is no longer where this run started"
        return Landing(moved=False, reason=why, notes=())
    # ⚑ W3013: THE REFRESH ACTS ON THE FILES THE STACK COMMITTED, NOT ON THE PATHS IT WAS ASKED
    # FOR. A requested path may be a directory, and `git reset -- d` unstages a peer's file staged
    # under it after the build; a glob character in a name matches other files unless git is told
    # to read pathspecs literally.
    files, why_not = committed_files(root, start, tip, run)
    if why_not:
        note = _unlisted(root, start, tip, why_not)
        return Landing(moved=True, reason="", notes=(note, *_hook(root, run)))
    literal = _literal(run)
    nothing = f"no committed file to refresh (the stack named {', '.join(paths)})"
    refreshed = refresh_index(root, files, literal) if files else nothing
    # ⚑ W2193: A STACK FROZEN FROM ANOTHER DIRECTORY LEAVES THE MAIN TREE'S COPIES AT THE OLD
    # BYTES; they are brought to HEAD when nobody edited them, and named when someone did.
    tree = refresh_tree(root, files, start, literal)
    shown = _hook(root, run)
    # ⚑ W2226: THE HOOK'S WINDOW IS WHEN A SECOND WRITER PUTS THE OLD BYTES BACK, so the copies
    # are judged again after it.
    late = stale_tree(root, files, start, literal)
    said = [line for line in (tree, *shown, late) if line]
    return Landing(moved=True, reason="", notes=(refreshed, *said))


def committed_files(root: Path, start: str, tip: str, run: EnvRunner) -> tuple[list[str], str]:
    """List the files the stack changed between `start` and `tip`, each named exactly.

    ⚑ A NAME THAT IS NOT UTF-8 CANNOT BE READ BACK: the runner decodes git's output as UTF-8, so a
    committed file with such a name raised inside the runner, after HEAD had moved. That is the
    reason this returns, not a crash.

    Returns:
        the changed paths (deletions included, renames not paired) and an empty reason; or an
        empty list and the reason git or the decoding gave when the files could not be listed.

    """
    argv = ["diff-tree", "-r", "-z", "--name-only", "--no-renames", start, tip]
    try:
        done = run(argv, _LITERAL, root)
    except UnicodeDecodeError:
        return [], "a committed file name is not valid UTF-8"
    if done.returncode != 0:
        return [], done.stderr.strip() or "git diff-tree failed"
    return [path for path in done.stdout.split("\0") if path], ""


def _unlisted(root: Path, start: str, tip: str, why: str) -> str:
    """Say what the landing did not do when it could not list the committed files.

    ⚑ THE COMMAND IS THE COMMIT'S OWN LIST, NOT THE PATHS THE STACK WAS ASKED FOR: a requested path
    may be a directory or hold a glob character, and a reset of it is the defect this guards. Both
    the index and the working copies were skipped, so a stack frozen from another directory may
    have left the main tree's files at the old bytes.

    ⚑ `xargs -r`, AND `git -C <root>` ON BOTH CALLS (github:R1354). GNU xargs runs its command once
    on EMPTY input, and `git reset -q --` with no path resets the whole index: the listing is empty
    when diff-tree fails again, when the command runs in the wrong repository, or when the stack
    changed nothing. `-r` runs nothing then, and naming the root removes the wrong repository.

    Returns:
        the one-line note, with a command that reads each name literally.

    """
    where = shlex.quote(str(root))
    listing = f"git -C {where} diff-tree -r -z --name-only --no-renames {start} {tip}"
    return (
        f"real index NOT refreshed and working copies NOT checked ({why}); "
        f"run: {listing} | GIT_LITERAL_PATHSPECS=1 xargs -0 -r git -C {where} reset -q --; "
        "then compare the working copies with git diff HEAD, which a stack frozen from "
        "another directory may have left at the old bytes"
    )


def _literal(run: EnvRunner) -> EnvRunner:
    """Wrap `run` so every git call reads its pathspecs literally.

    Returns:
        a runner that adds `GIT_LITERAL_PATHSPECS` to each call's environment.

    """

    def literal(argv: Sequence[str], extra: Mapping[str, str], cwd: Path) -> Done:
        return run(argv, {**extra, **_LITERAL}, cwd)

    return literal


def _hook(root: Path, run: EnvRunner) -> tuple[str, ...]:
    """Run the repository's post-commit hook.

    Returns:
        what it printed as one line, or nothing when it printed nothing.

    """
    pushed = run(["hook", "run", "--ignore-missing", "post-commit"], {}, root)
    shown = (pushed.stdout + pushed.stderr).strip()
    return (shown,) if shown else ()
