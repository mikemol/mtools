# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The host's one structured command for runs of a slot word: `start` and `finish` (W4573, W4388).

    mikemol-marksctl start  --root DIR --repo NAME --run NAME --ref REF --commit PATH
                            --entry CARD=SHA [--entry CARD=SHA ...] [--policy FILE]
    mikemol-marksctl finish --root DIR --repo NAME --run NAME --word SHA --status passed|failed

⚑⚑ THE SUBMIT'S OWN VALUES ARE READ, NOT TYPED (host ruling 2026-12-25). The caller names the repo,
the ref and the entries it parsed from the stack file; `start` reads the tree of the ref from git
and the base from `ls-remote origin refs/heads/main` itself, and takes the holder from the
repository's directory name, so no caller can hand in a tree, a base or a holder git did not show.
`finish` types no commits at all: it reads them from the run's own `started` mark (host review,
2026-12-25).

⚑ THE ANSWER IS ONE JSON LINE AND AN EXIT CODE. `start` prints `{"started": {...}}` and exits 0, or
`{"refused": {"field": ..., "why": ...}}` and exits 3; `finish` prints `{"written": COMMIT}` and
exits 0, or the same refusal and 3; a bad command line is a message on stderr and exit 2. Nothing is
assumed: a policy that is absent, wrong or without a kine-latency row is a refusal naming `policy`,
never a start with the p99 guard off.

⚑ THE p99 READER AND ITS LIMIT COME FROM THE FENCE GUARD POLICY (the kine-latency row), read through
fence's own reader, so this command is the one place that imports fence and `mikemol.marks` stays a
leaf. The in-gate guard asks the caller's own commit tool (`--commit PATH`) for `--in-gate --json`.

CONSUMED BY: mikemol-commit's stack submit (W4569), which runs it through the pinned marksctl venv.
"""

import json
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from mikemol.fence import guard_cli, policy, reading
from mikemol.marks import guards, lease, submit
from mikemol.marks.records import Entry
from mikemol.marks.writer import Run, default_run

KINE = "kine-latency"
EXIT_OK = 0
EXIT_USAGE = 2
EXIT_REFUSED = 3
MAIN = "refs/heads/main"
PAIR = 2
START_REQUIRED = ("--root", "--repo", "--run", "--ref", "--commit")
START_FLAGS = (*START_REQUIRED, "--policy")
START_REPEATED = ("--entry",)
FINISH_FLAGS = ("--root", "--repo", "--run", "--word", "--status")


@dataclass(frozen=True)
class StartArgs:
    """The command line of `start`.

    Attributes:
        root: the directory holding the repositories.
        repo: the repository the word is granted to, by directory name.
        run: the run's name.
        ref: the ref the stack's tip is read from.
        commit: the commit tool to ask for `--in-gate --json`.
        entries: the stack's entries as card and full sha, oldest first.
        policy: the guard policy file, or the empty string for the host default.

    """

    root: Path
    repo: str
    run: str
    ref: str
    commit: str
    entries: tuple[Entry, ...]
    policy: str


@dataclass(frozen=True)
class FinishArgs:
    """The command line of `finish`.

    Attributes:
        root: the directory holding the repositories.
        repo: the repository the word is granted to.
        run: the run's name.
        word: the commit of the word mark.
        status: `passed` or `failed`.

    """

    root: Path
    repo: str
    run: str
    word: str
    status: str


@dataclass(frozen=True)
class Options:
    """Option and value pairs, with the options that may repeat.

    Attributes:
        single: each single option and its value.
        many: the values of each repeated option, in the order given.

    """

    single: dict[str, str]
    many: dict[str, list[str]]


def options(rest: Sequence[str], flags: Sequence[str], repeated: Sequence[str]) -> Options | str:
    """Read option and value pairs.

    Returns:
        the options, or the message naming the first unknown option or missing value.

    """
    got = Options({}, {})
    for place in range(0, len(rest), PAIR):
        name = rest[place]
        if name not in flags and name not in repeated:
            return f"unknown option {name}"
        if place + 1 >= len(rest):
            return f"{name} has no value"
        if name in repeated:
            got.many.setdefault(name, []).append(rest[place + 1])
        else:
            got.single[name] = rest[place + 1]
    return got


def _missing(got: Options, required: Sequence[str], repeated: Sequence[str]) -> str:
    absent = [name for name in required if name not in got.single]
    unfilled = [name for name in repeated if not got.many.get(name)]
    return ", ".join([*absent, *unfilled])


@dataclass(frozen=True)
class Malformed:
    """An `--entry` value that is not CARD=SHA.

    Attributes:
        text: the value as given.

    """

    text: str


def _entry(text: str) -> Entry | Malformed:
    card, sep, sha = text.partition("=")
    return Entry(card, sha) if sep and card and sha else Malformed(text)


def parse_start(rest: Sequence[str]) -> StartArgs | str:
    """Read the command line of `start`.

    Returns:
        the arguments, or the message naming what is wrong.

    """
    got = options(rest, START_FLAGS, START_REPEATED)
    if isinstance(got, str):
        return got
    lacking = _missing(got, START_REQUIRED, START_REPEATED)
    if lacking:
        return f"start needs {lacking}"
    entries = [_entry(text) for text in got.many["--entry"]]
    for entry in entries:
        if isinstance(entry, Malformed):
            return f"--entry is CARD=SHA, not {entry.text!r}"
    found = tuple(entry for entry in entries if isinstance(entry, Entry))
    seen = got.single
    return StartArgs(
        Path(seen["--root"]),
        seen["--repo"],
        seen["--run"],
        seen["--ref"],
        seen["--commit"],
        found,
        seen.get("--policy", ""),
    )


def parse_finish(rest: Sequence[str]) -> FinishArgs | str:
    """Read the command line of `finish`.

    Returns:
        the arguments, or the message naming what is wrong.

    """
    got = options(rest, FINISH_FLAGS, ())
    if isinstance(got, str):
        return got
    lacking = _missing(got, FINISH_FLAGS, ())
    if lacking:
        return f"finish needs {lacking}"
    seen = got.single
    return FinishArgs(
        Path(seen["--root"]),
        seen["--repo"],
        seen["--run"],
        seen["--word"],
        seen["--status"],
    )


def tools_of(
    commit: str, flag: str, environ: Mapping[str, str], fetcher: reading.Fetch
) -> guards.Tools | lease.Refused:
    """Build the guard readers from the fence policy's kine-latency row.

    Returns:
        the readers, or a refusal naming `policy` when the policy file is absent, wrong or has no
        kine-latency row.

    """
    path, _ = guard_cli.policy_path(flag or None, environ)
    if not path.is_file():
        return lease.Refused("policy", "the guard policy file does not exist")
    try:
        specs = policy.load(path)
    except policy.PolicyError as caught:
        return lease.Refused("policy", f"the guard policy is wrong: {caught}")
    kine = [spec for spec in specs if spec.row.name == KINE]
    if not kine:
        return lease.Refused("policy", f"the guard policy has no {KINE} row")
    spec = kine[0]
    read = reading.reader(spec.endpoint, spec.query, environ, fetcher)
    return guards.Tools(commit, read, spec.row.above)


def _read_submit(args: StartArgs, run: Run) -> lease.Submit | lease.Refused:
    # The tree and the base are read from git here, never taken from the caller.
    git = ["git", "-C", str(args.root / args.repo)]
    tree = run([*git, "rev-parse", "--verify", "--quiet", f"{args.ref}^{{tree}}"], "")
    if tree.returncode != 0 or not tree.stdout.strip():
        return lease.Refused("submit", f"{args.ref} has no tree to read")
    origin = run([*git, "ls-remote", "origin", MAIN], "")
    words = origin.stdout.split()
    if origin.returncode != 0 or not words:
        return lease.Refused("submit", "origin main could not be read")
    return lease.Submit(args.repo, words[0], args.ref, tree.stdout.strip(), args.entries)


def _say(body: Mapping[str, object]) -> None:
    sys.stdout.write(json.dumps(body, sort_keys=True) + "\n")


def _refuse(refused: lease.Refused) -> int:
    _say({"refused": {"field": refused.field, "why": refused.why}})
    return EXIT_REFUSED


def _start(args: StartArgs, environ: Mapping[str, str], fetcher: reading.Fetch, run: Run) -> int:
    tools = tools_of(args.commit, args.policy, environ, fetcher)
    if isinstance(tools, lease.Refused):
        return _refuse(tools)
    asked = _read_submit(args, run)
    if isinstance(asked, lease.Refused):
        return _refuse(asked)
    started = submit.start(submit.Ask(args.root, args.repo, asked, args.run, tools), run)
    if isinstance(started, lease.Refused):
        return _refuse(started)
    _say(
        {
            "started": {
                "repo": started.repo,
                "run": started.run,
                "submit": list(started.submit),
                "word": started.word,
            }
        }
    )
    return EXIT_OK


def _finish(args: FinishArgs, run: Run) -> int:
    target = submit.Target(args.repo, args.word, args.run)
    written = submit.finish(args.root, target, args.status, run)
    if isinstance(written, lease.Refused):
        return _refuse(written)
    _say({"written": written.commit})
    return EXIT_OK


def main(
    argv: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    fetcher: reading.Fetch = reading.fetch,
    run: Run = default_run,
) -> int:
    """Run `mikemol-marksctl`.

    Returns:
        0 when the mark is written, 3 for a refusal, 2 for a bad command line.

    """
    args = list(sys.argv[1:] if argv is None else argv)
    env = os.environ if environ is None else environ
    verb, rest = (args[0], args[1:]) if args else ("", [])
    problem = f"the verbs are start and finish, not {verb!r}"
    if verb == "start":
        parsed = parse_start(rest)
        if not isinstance(parsed, str):
            return _start(parsed, env, fetcher, run)
        problem = parsed
    if verb == "finish":
        done = parse_finish(rest)
        if not isinstance(done, str):
            return _finish(done, run)
        problem = done
    sys.stderr.write(f"mikemol-marksctl: {problem}\n")
    return EXIT_USAGE
