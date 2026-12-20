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

import os
import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path

from mikemol.hooks.isolated import Done, EnvRunner, refresh_index, refresh_tree, stale_tree

_LITERAL = {"GIT_LITERAL_PATHSPECS": "1"}
_GITFILE = "gitdir:"


class Outcome(Enum):
    """The three things landing can come to; a Landing is exactly one of them."""

    MOVED = "moved"
    RACED = "raced"
    REFUSED = "refused"


@dataclass(frozen=True)
class Landing:
    """What landing did: its outcome, why not if HEAD did not move, and the notes to print.

    ⚑ THE OUTCOME IS ONE FIELD WITH NO DEFAULT (github:R1357), so only the three real states can be
    built and every constructor names which. Two bools would allow `moved` and `refused` together,
    which every reader would take as landed, and a default would make a constructor that forgot
    the keyword a race. `moved` and `refused` are read-only views of it.

    ⚑ `REFUSED` SEPARATES TWO KINDS OF NOT MOVED. A race (HEAD was no longer `start`) is over once
    the caller gates again; a refusal (no git directory to pin) is a condition that stays, so a
    caller that retried it would meet it again. A caller says RACED for the first and NOT COMMITTED
    for the second (github:R1356).
    """

    outcome: Outcome
    reason: str
    notes: tuple[str, ...]

    @property
    def moved(self) -> bool:
        """Say whether HEAD moved."""
        return self.outcome is Outcome.MOVED

    @property
    def refused(self) -> bool:
        """Say whether landing was refused for want of a git directory to pin."""
        return self.outcome is Outcome.REFUSED


def land(
    root: Path, commits: Sequence[str], start: str, paths: Sequence[str], run: EnvRunner
) -> Landing:
    """Move HEAD from `start` to the last of `commits`, refresh the index, let the hook push.

    ⚑ W3015: EVERY GIT CALL IS PINNED TO THE REPOSITORY AT `root`. The runner merges the process's
    environment, so an exported `GIT_INDEX_FILE` or `GIT_DIR` would redirect the reset (or the
    `update-ref`) to another index or repository while the note still said refreshed. Each of the
    three pinned variables the process exports with another value is named in the first note.

    ⚑ A WORKING TREE WHOSE GIT DIRECTORY CANNOT BE FOUND IS REFUSED BEFORE ANYTHING MOVES: landing
    unpinned would run under whatever the caller exported, the hazard itself. Nothing is changed
    and the reason names the root and the cause.

    Returns:
        the landing: refused (not moved, with the reason) when the git directory cannot be found;
        not moved (with git's reason) when HEAD was no longer `start`; else the index refresh line
        and the post-commit hook's output.

    """
    pin, unfound = _pin(root)
    if unfound:
        why = f"the git directory of {root} cannot be found: {unfound}"
        return Landing(Outcome.REFUSED, reason=why, notes=())
    landing = _land(root, commits, start, paths, _pinned(run, pin))
    return replace(landing, notes=(*_overridden(pin, os.environ), *landing.notes))


def _land(
    root: Path, commits: Sequence[str], start: str, paths: Sequence[str], run: EnvRunner
) -> Landing:
    # The landing itself, on a runner that already names the repository.
    tip = commits[-1]
    moved = run(["update-ref", "-m", "mikemol-commit stack", "HEAD", tip, start], {}, root)
    if moved.returncode != 0:
        why = moved.stderr.strip() or "HEAD is no longer where this run started"
        return Landing(Outcome.RACED, reason=why, notes=())
    # ⚑ W3013: THE REFRESH ACTS ON THE FILES THE STACK COMMITTED, NOT ON THE PATHS IT WAS ASKED
    # FOR. A requested path may be a directory, and `git reset -- d` unstages a peer's file staged
    # under it after the build; a glob character in a name matches other files unless git is told
    # to read pathspecs literally.
    files, why_not = committed_files(root, start, tip, run)
    if why_not:
        note = _unlisted(root, start, tip, why_not)
        return Landing(Outcome.MOVED, reason="", notes=(note, *_hook(root, run)))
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
    return Landing(Outcome.MOVED, reason="", notes=(refreshed, *said))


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


def _git_dir(root: Path) -> tuple[Path, str]:
    """Find the git directory a working tree names, without asking git.

    ⚑ GIT ANSWERS FROM THE ENVIRONMENT FIRST: with `GIT_DIR` exported, `rev-parse --git-dir` names
    that one, so the directory has to be read from the working tree's own `.git`. The path a `.git`
    file names is joined to `root` and normalised as TEXT: no link is followed to find it.

    Returns:
        the directory and an empty reason: `<root>/.git` when it is a directory, else the path a
        `.git` file names after `gitdir:` (read from `root` when relative). When neither can be
        found, `<root>/.git` and why not.

    """
    dot = root / ".git"
    if dot.is_dir():
        return dot, ""
    try:
        lines = dot.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as caught:
        return dot, f"{dot} cannot be read as a gitdir file ({type(caught).__name__})"
    if not lines or not lines[0].startswith(_GITFILE):
        return dot, f"{dot} is a file whose first line does not start with {_GITFILE}"
    named = Path(os.path.normpath(root / lines[0].removeprefix(_GITFILE).strip()))
    if not named.is_dir():
        return dot, f"{dot} names {named}, which is not a directory"
    return named, ""


def _pin(root: Path) -> tuple[dict[str, str], str]:
    """Name the repository, its own index and its working tree, so no exported value redirects git.

    Returns:
        `GIT_DIR`, `GIT_INDEX_FILE` and `GIT_WORK_TREE` for the repository at `root` and an empty
        reason; or an empty dict and why the git directory could not be found.

    """
    git_dir, why = _git_dir(root)
    if why:
        return {}, why
    pin = {
        "GIT_DIR": str(git_dir),
        "GIT_INDEX_FILE": str(git_dir / "index"),
        "GIT_WORK_TREE": str(root),
    }
    return pin, ""


def _overridden(pin: Mapping[str, str], environ: Mapping[str, str]) -> tuple[str, ...]:
    """Say which of the pinned variables the caller exported with another value.

    Returns:
        one line naming each such variable and the value it had, or nothing when none differed.

    """
    named = [
        f"{name}={shlex.quote(environ[name])}"
        for name, value in pin.items()
        if name in environ and environ[name] != value
    ]
    if not named:
        return ()
    return (f"git variables exported by the caller were overridden here: {', '.join(named)}",)


def _pinned(run: EnvRunner, pin: Mapping[str, str]) -> EnvRunner:
    """Wrap `run` so every git call names the repository at the landing's root.

    Returns:
        a runner that adds the pinned variables to each call's environment, after the call's own.

    """

    def pinned(argv: Sequence[str], extra: Mapping[str, str], cwd: Path) -> Done:
        return run(argv, {**extra, **pin}, cwd)

    return pinned


def _hook(root: Path, run: EnvRunner) -> tuple[str, ...]:
    """Run the repository's post-commit hook.

    Returns:
        what it printed as one line, or nothing when it printed nothing.

    """
    pushed = run(["hook", "run", "--ignore-missing", "post-commit"], {}, root)
    shown = (pushed.stdout + pushed.stderr).strip()
    return (shown,) if shown else ()
