# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""`mikemol-commit REPO --stack FILE --freeze-from DIR`: freeze a stack from a scratch tree (W2103).

⚑ THE FILES A STACK FREEZES AT SUBMIT COME FROM THE MAIN TREE, so a stack built on a queued stack's
files had to be built there, beside the carrier's uncommitted bytes (luthen-observability:W1831, the
incident github:W90: a host-read file carried in the main tree through a check-then-use race).
`--freeze-from DIR` takes the bytes from DIR, a scratch worktree of the same repository, while the
queue, the lease and the ledger stay the main repository's. A submission is still a (base, tree)
pair: the tree is whatever DIR holds at submit, the base is the repository's HEAD.

⚑ DIR MUST BE THE SAME REPOSITORY, judged by git's common directory (a linked worktree shares its
main's). Any other directory would put files from an unrelated tree into this repository's object
store and land them: `refusal` is the check, and it takes the two common directories as values so
the judgement is pure.

⚑ THE PARSE IS ONLY THE FORM `REPO --stack FILE --freeze-from DIR`; any other arrangement of the
flag is not recognised as this form and is left to the commit's own usage error.

⚑ `--freeze-ref REF` TAKES THE BYTES FROM A COMMIT, WITH NO DIRECTORY AT ALL (W3619). A run's
input is then a git state: nothing is read from a working tree but the queue files, so a passed
review ref can be landed as the object that was reviewed. REF is resolved to a commit id once, at
submit (`pin`), and that id rides the environment to the run.

CONSUMED BY: `commit_kata`.
"""

from collections.abc import MutableMapping, Sequence
from pathlib import Path

from mikemol.hooks.isolated import EnvRunner
from mikemol.hooks.stacksnap import REF_ENV

FLAG = "--freeze-from"
REF_FLAG = "--freeze-ref"
_FORM_PLAIN = 3
_FORM_FROM = 5


def parse(args: Sequence[str]) -> Path | None:
    """Read the directory of `REPO --stack FILE --freeze-from DIR`.

    Returns:
        DIR, or None when the arguments are not exactly that five-word form.

    """
    if len(args) == _FORM_FROM and args[1] == "--stack" and args[3] == FLAG:
        return Path(args[4])
    return None


def parse_ref(args: Sequence[str]) -> str | None:
    """Read the commit name of `REPO --stack FILE --freeze-ref REF`.

    Returns:
        REF, or None when the arguments are not exactly that five-word form.

    """
    if len(args) == _FORM_FROM and args[1] == "--stack" and args[3] == REF_FLAG:
        return args[4]
    return None


def form_is_stack(args: Sequence[str]) -> bool:
    """Say whether the arguments are `REPO --stack FILE`, alone or with a freeze source.

    Returns:
        True for any of the three stack forms.

    """
    if len(args) == _FORM_PLAIN:
        return args[1] == "--stack"
    return parse(args) is not None or parse_ref(args) is not None


def resolve(root: Path, ref: str, run: EnvRunner) -> str | None:
    """Name the commit a ref points at now.

    Returns:
        the commit id, or None when `root` has no commit of that name.

    """
    argv = ["rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}"]
    done = run(argv, {}, root)
    named = done.stdout.strip()
    return named if done.returncode == 0 and named else None


def ref_refusal(root: Path, args: Sequence[str], run: EnvRunner) -> str | None:
    """Judge a `--freeze-ref REF`: it must name a commit of the repository.

    Returns:
        the refusal text naming REF, or None without the flag or when REF resolves.

    """
    ref = parse_ref(args)
    if ref is None or resolve(root, ref, run) is not None:
        return None
    return f"NOT COMMITTED: --freeze-ref {ref} names no commit of this repository (W3619)"


def pin(env: MutableMapping[str, str], root: Path, args: Sequence[str], run: EnvRunner) -> None:
    """Record the commit `--freeze-ref` names, or clear a record left from outside.

    ⚑ A REF THAT NO LONGER RESOLVES IS RECORDED AS GIVEN, never dropped: the freeze then reads no
    commit and refuses every path, where a dropped record would have read the working tree.
    """
    env.pop(REF_ENV, None)
    ref = parse_ref(args)
    if ref is not None:
        env[REF_ENV] = resolve(root, ref, run) or ref


def refusal(repo_common: Path | None, dir_common: Path | None, given: Path) -> str | None:
    """Judge a `--freeze-from` directory by the git common directory it shares with the repository.

    Returns:
        the refusal text naming the directory, or None when both common directories are known and
        are the same.

    """
    if repo_common is None or dir_common is None:
        return f"NOT COMMITTED: --freeze-from {given} is not a directory git can read (W2103)"
    if repo_common.resolve() != dir_common.resolve():
        return (
            f"NOT COMMITTED: --freeze-from {given} belongs to another repository "
            f"({dir_common}), not this one ({repo_common}) (W2103)"
        )
    return None
