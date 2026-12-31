# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The host's one structured command for runs of a slot word: `start` and `finish` (W4573, W4388).

    mikemol-marksctl start  --root DIR --repo NAME --run NAME --ref REF --commit PATH
                            --entry CARD=SHA [--entry CARD=SHA ...] [--policy FILE]
    mikemol-marksctl finish --root DIR --repo NAME --run NAME --word SHA --status passed|failed
    mikemol-marksctl grant  --root DIR --repo NAME --card CARD --ref REF --commit PATH
                            --entry CARD=SHA [--entry CARD=SHA ...] --run NAME [--run NAME ...]
                            [--policy FILE]

⚑⚑ THE SUBMIT'S OWN VALUES ARE READ, NOT TYPED (host ruling 2026-12-25). The caller names the repo,
the ref and the entries it parsed from the stack file; `start` reads the tree of the ref from git
and the base from `ls-remote origin refs/heads/main` itself, and takes the holder from the
repository's directory name, so no caller can hand in a tree, a base or a holder git did not show.
`finish` types no commits at all: it reads them from the run's own `started` mark (host review,
2026-12-25). `grant` reads the same two from git and takes the holder the same way, and it types no
guard reading: `mikemol.marks.grant` takes the five guards itself, and a guard that is not clear
writes no word and is answered as a refusal naming `guard <name>`; a word the reader would not read
back is refused by the writer and answered as a refusal naming `word`.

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
from mikemol.marks import grant, guards, lease, submit
from mikemol.marks.grant import Draft
from mikemol.marks.records import Entry
from mikemol.marks.writer import NotWritten, Run, default_run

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
GRANT_REQUIRED = ("--root", "--repo", "--card", "--ref", "--commit")
GRANT_FLAGS = (*GRANT_REQUIRED, "--policy")
GRANT_REPEATED = ("--entry", "--run")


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
class GrantArgs:
    """The command line of `grant`.

    Attributes:
        root: the directory holding the repositories.
        repo: the repository the word is granted to, by directory name.
        card: the card the stack lands.
        ref: the ref the stack's tip is read from.
        commit: the commit tool to ask for `--in-gate --json`.
        entries: the stack's entries as card and full sha, oldest first.
        runs: the runs the word admits, in order.
        policy: the guard policy file, or the empty string for the host default.

    """

    root: Path
    repo: str
    card: str
    ref: str
    commit: str
    entries: tuple[Entry, ...]
    runs: tuple[str, ...]
    policy: str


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


def _entries(texts: Sequence[str]) -> tuple[Entry, ...] | str:
    # Every value is CARD=SHA, or the message names the first that is not.
    parsed = [_entry(text) for text in texts]
    for entry in parsed:
        if isinstance(entry, Malformed):
            return f"--entry is CARD=SHA, not {entry.text!r}"
    return tuple(entry for entry in parsed if isinstance(entry, Entry))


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
    found = _entries(got.many["--entry"])
    if isinstance(found, str):
        return found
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


def parse_grant(rest: Sequence[str]) -> GrantArgs | str:
    """Read the command line of `grant`.

    Returns:
        the arguments, or the message naming what is wrong.

    """
    got = options(rest, GRANT_FLAGS, GRANT_REPEATED)
    if isinstance(got, str):
        return got
    lacking = _missing(got, GRANT_REQUIRED, GRANT_REPEATED)
    if lacking:
        return f"grant needs {lacking}"
    found = _entries(got.many["--entry"])
    if isinstance(found, str):
        return found
    seen = got.single
    return GrantArgs(
        Path(seen["--root"]),
        seen["--repo"],
        seen["--card"],
        seen["--ref"],
        seen["--commit"],
        found,
        tuple(got.many["--run"]),
        seen.get("--policy", ""),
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


@dataclass(frozen=True)
class Tip:
    """What git shows of a ref and of origin main.

    Attributes:
        tree: the ref's tree, in full.
        base: the commit origin main points at, in full.

    """

    tree: str
    base: str


def _read_tip(root: Path, repo: str, ref: str, run: Run) -> Tip | lease.Refused:
    # The tree and the base are read from git here, never taken from the caller.
    git = ["git", "-C", str(root / repo)]
    tree = run([*git, "rev-parse", "--verify", "--quiet", f"{ref}^{{tree}}"], "")
    if tree.returncode != 0 or not tree.stdout.strip():
        return lease.Refused("submit", f"{ref} has no tree to read")
    origin = run([*git, "ls-remote", "origin", MAIN], "")
    words = origin.stdout.split()
    if origin.returncode != 0 or not words:
        return lease.Refused("submit", "origin main could not be read")
    return Tip(tree.stdout.strip(), words[0])


def _read_submit(args: StartArgs, run: Run) -> lease.Submit | lease.Refused:
    tip = _read_tip(args.root, args.repo, args.ref, run)
    if isinstance(tip, lease.Refused):
        return tip
    return lease.Submit(args.repo, tip.base, args.ref, tip.tree, args.entries)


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


def _grant(args: GrantArgs, environ: Mapping[str, str], fetcher: reading.Fetch, run: Run) -> int:
    tools = tools_of(args.commit, args.policy, environ, fetcher)
    if isinstance(tools, lease.Refused):
        return _refuse(tools)
    tip = _read_tip(args.root, args.repo, args.ref, run)
    if isinstance(tip, lease.Refused):
        return _refuse(tip)
    draft = Draft(
        args.repo, args.card, args.ref, tip.tree, args.repo, tip.base, args.entries, args.runs
    )
    granted = grant.grant(args.root, draft, tools, run)
    if isinstance(granted, guards.Held):
        return _refuse(lease.Refused(f"guard {granted.name}", granted.why))
    if isinstance(granted, NotWritten):
        return _refuse(lease.Refused("word", granted.why))
    _say({"granted": granted.commit})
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
    problem = f"the verbs are start, finish and grant, not {verb!r}"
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
    if verb == "grant":
        asked = parse_grant(rest)
        if not isinstance(asked, str):
            return _grant(asked, env, fetcher, run)
        problem = asked
    sys.stderr.write(f"mikemol-marksctl: {problem}\n")
    return EXIT_USAGE
