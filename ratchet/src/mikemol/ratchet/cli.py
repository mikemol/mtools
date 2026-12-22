# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Run the ratchet over a distribution's preview-rule census.

⚑⚑ THE BARE INVOCATION IS THE CHEAP READ, AND EXECUTION IS OPTED INTO. A sibling repo's
`findings.py --list` did not list keys — it EXECUTED every registered witness as a
subprocess and blew a two-minute timeout, and its `--times` re-ran rather than reading
recorded times. The tell is not in the name, and the expensive reading was the default one.
Here the default reports; `--init-absent` and `--write` are the flags that mutate.

⚑ `--init-absent` IS THE BIRTH MOVE AND IT IS DELIBERATELY NOT AUTOMATIC. A baseline that
creates itself on first run grandfathers whatever happened to be present at that moment,
and nobody chose that set. ABSENT must be converted to a recorded set by someone saying so.
"""

import argparse
import stat
import sys
import tempfile
from pathlib import Path
from typing import cast

from mikemol.ratchet import declaration, entries, fleetcensus, kinds, starting, treesguard, trend
from mikemol.ratchet.census import CensusUnavailableError, run_ruff
from mikemol.ratchet.core import ratchet, read_baseline, write_baseline
from mikemol.ratchet.declaration import DeclarationError
from mikemol.ratchet.expression import ExpressionError
from mikemol.ratchet.fleetcensus import (
    ListingError,
    Row,
    census,
    census_repo,
    tombstones,
    tombstones_under,
)
from mikemol.ratchet.keys import RUFF, SCHEMA_NAMES, MalformedKeyError, parse_all, schema_named
from mikemol.ratchet.rebaseline import main as rebaselines_main
from mikemol.ratchet.remap import (
    AskError,
    Held,
    held_kind,
    held_text,
    remap_guard,
    resolve,
    revisions_of,
    text_at,
)
from mikemol.ratchet.remap import __doc__ as remap_doc
from mikemol.ratchet.state import BaselineState

_BASELINE = Path("ratchet-preview.txt")


def _trend_of(repo: Path, rel: str, count: int) -> str:
    """Say which way one ratchet file's value went over its last `count` commits (W1908).

    Returns:
        `falling`, `flat`, `rising` or `unknown`, by the census's own counting at each commit.

    """
    revs = revisions_of(repo, rel, count)
    with tempfile.TemporaryDirectory() as scratch:
        series = trend.history(
            Path(rel).name, revs, lambda rev: text_at(repo, rev, rel), Path(scratch)
        )
    return trend.direction([value for _rev, value in series])


# ⚑⚑ "COULD NOT LOOK" IS NOT "LOOKED AND REFUSED", AND THE STATUS SAYS WHICH. 2 matches
# `remap.UNREADABLE` and argparse's own usage status: in all three the gate did not run. Every
# consumer measured (`.githooks/pre-commit`, `preflight.sh`, `hooks/tests/test_bar_fires.py`)
# tests only for nonzero, so each still refuses; only the reason becomes readable from the status.
CANNOT_CENSUS = 2


_REMAP = "remap"
_CENSUS = "census"
_REBASELINES = "rebaselines"
_DECLARE = "declare"
_RETIRED = "retired"
_TREES = "trees"


def _remap_main(argv: list[str]) -> int:
    """Run `mikemol-ratchet remap DIST FILE... [--rev REV] [--write]`.

    ⚑ A SUBCOMMAND, NOT A FLAG ON THE CENSUS: it shares neither ruff nor `ratchet-preview.txt`
    with it, and as a flag `--write` meant two different things. `--rev` exists only here.

    Returns:
        remap.CLEAN, remap.REFUSED or remap.UNREADABLE.

    """
    parser = argparse.ArgumentParser(prog=f"mikemol-ratchet {_REMAP}", description=remap_doc)
    parser.add_argument("dist", type=Path, help="a git work tree; FILEs are relative to it")
    parser.add_argument("files", nargs="+", metavar="FILE", help="JSON baselines to guard")
    parser.add_argument("--rev", default="HEAD", help="the revision to compare against")
    parser.add_argument(
        "--write",
        action="store_true",
        help="rewrite every file to its path-only projection (all or nothing)",
    )
    opts: dict[str, object] = vars(parser.parse_args(argv))
    code, lines = remap_guard(
        Path(str(opts["dist"])),
        [str(f) for f in cast("list[str]", opts["files"])],
        rev=str(opts["rev"]),
        write=bool(opts["write"]),
    )
    for line in lines:
        sys.stdout.write(f"{line}\n")
    return code


def _entry_lines(rows: list[Row], where: Path, single: bool) -> list[str]:
    """Spell each listable row's entries as JSON lines (W2306).

    ⚑ ONLY THE ROWS WHOSE COUNT THIS READS THE SAME WAY: a name-classified row (`entries_of`), a
    pyproject exemption row (`exemption_entries`) and a declared row (`declared_entries`, by its
    own expression), each listed as the census counts it. A suppression row counts comments in
    sources, so no list here would agree with its value; it is left out.

    Returns:
        one JSON line per entry, in row order; an unreadable file lists nothing.

    """
    lines: list[str] = []
    for row in rows:
        path = (where if single else where / row.repo) / row.ratchet
        if row.kind == entries.EXEMPTION_KIND:
            found = entries.exemption_entries(path)
        elif row.declared is not None:
            found = entries.declared_entries(path, row.declared.expression, row.declared.columns)
        elif row.guessed and row.kind in kinds.KIND_NAMES:
            found = entries.entries_of(path)
        else:
            continue
        lines.extend(entries.as_json(row.ratchet, row.kind, entry) for entry in found or [])
    return lines


def census_main(argv: list[str], lister: fleetcensus.Lister = fleetcensus.listing_of_index) -> int:
    """Run `mikemol-ratchet census ROOT`: list every ratchet file under the root (W1907).

    Args:
        argv: the arguments after `census`.
        lister: asks a repository for its tracked files, git's index by default; a test passes its
            own, so no census reaches git on its own.

    Returns:
        0, after one line per ratchet file and a count.

    """
    parser = argparse.ArgumentParser(prog=f"mikemol-ratchet {_CENSUS}")
    parser.add_argument("root", type=Path, help="the directory holding the repositories")
    parser.add_argument(
        "--repo", action="store_true", help="ROOT is itself one repository: census it alone"
    )
    parser.add_argument(
        "--trend",
        type=int,
        default=0,
        metavar="N",
        help="append trend=falling|flat|rising|unknown from each file's last N commits (W1908)",
    )
    parser.add_argument(
        "--entries",
        action="store_true",
        help="print one JSON line per entry of each listed ratchet file (W2306)",
    )
    opts: dict[str, object] = vars(parser.parse_args(argv))
    where = Path(str(opts["root"]))
    count = int(str(opts["trend"]))
    try:
        rows = census_repo(where, lister(where)) if opts["repo"] else census(where, lister)
        dead = tombstones(where) if opts["repo"] else tombstones_under(where)
    except (DeclarationError, ExpressionError, ListingError) as fault:
        sys.stderr.write(f"mikemol-ratchet census: {fault}\n")
        return 1
    if opts["entries"]:
        listed = _entry_lines(rows, where, bool(opts["repo"]))
        sys.stdout.write("".join(f"{line}\n" for line in listed))
        return 0
    for row in rows:
        repo = where if opts["repo"] else where / row.repo
        said = f" trend={_trend_of(repo, row.ratchet, count)}" if count else ""
        sys.stdout.write(f"{row.line()}{said}\n")
    for line in dead:
        sys.stdout.write(f"{line}\n")
    unread = sum(r.value is None for r in rows)
    sys.stdout.write(f"# {len(rows)} ratchet file(s), {unread} unread\n")
    return 0


def _declare_main(argv: list[str]) -> int:
    """Run `mikemol-ratchet declare REPO [--write]`: offer the starting `ratchets.json` (W1959).

    Returns:
        0 after printing it, or after writing it with `--write`; 1 when the repository already
        declares its ratchets or a link sits where the file would go.

    """
    parser = argparse.ArgumentParser(prog=f"mikemol-ratchet {_DECLARE}")
    parser.add_argument("repo", type=Path, help="the repository to offer a declaration for")
    parser.add_argument(
        "--write", action="store_true", help="save it as ratchets.json, only when none exists"
    )
    opts: dict[str, object] = vars(parser.parse_args(argv))
    where = Path(str(opts["repo"]))
    try:
        text, notes = starting.document(where)
        target = starting.write(where, text) if opts["write"] else None
    except DeclarationError as fault:
        sys.stderr.write(f"mikemol-ratchet {_DECLARE}: {fault}\n")
        return 1
    for note in notes:
        sys.stderr.write(f"{note}\n")
    sys.stdout.write(text)
    if target is not None:
        sys.stdout.write(f"# wrote {target}\n")
    return 0


def _retired_main(argv: list[str]) -> int:
    """Run `mikemol-ratchet retired REPO [--rev REV]`: the retired list only grows (W1963).

    ⚑ A TOMBSTONE HELD AT THE REVISION MAY NOT VANISH OR CHANGE in the working file; a
    revision with no declaration holds none, so there is nothing to lose.

    Returns:
        0 when every tombstone is kept, 1 after one line per lost or changed one, and
        CANNOT_CENSUS when either declaration cannot be read.

    """
    parser = argparse.ArgumentParser(prog=f"mikemol-ratchet {_RETIRED}")
    parser.add_argument("repo", type=Path, help="a git work tree holding ratchets.json")
    parser.add_argument("--rev", default="HEAD", help="the revision to compare against")
    opts: dict[str, object] = vars(parser.parse_args(argv))
    where = Path(str(opts["repo"]))
    held = text_at(where, str(opts["rev"]), declaration.NAME)
    try:
        before = [] if held is None else declaration.retired_in(held)
        lost = declaration.lost_retired(before, declaration.read_retired(where))
    except DeclarationError as fault:
        sys.stderr.write(f"mikemol-ratchet {_RETIRED}: {fault}\n")
        return CANNOT_CENSUS
    for line in lost:
        sys.stdout.write(f"{line}\n")
    return 1 if lost else 0


def _is_real_dir(path: Path) -> bool:
    # A directory, read by lstat so a link to one is not one (never read through a link).
    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except OSError:
        return False


def _trees_lost(where: Path, rev: str) -> list[str]:
    """List the pycheck trees `rev` judged that the working declaration no longer does.

    ⚑ ONE RESOLUTION FOR EVERY QUESTION (W4091): the revision is resolved once and each read below
    asks the sha, so HEAD's declaration and HEAD's directories are one commit's, though HEAD moves.
    A declaration or git that cannot be read is refused by `DeclarationError` or `AskError`.

    Returns:
        one line per dropped tree.

    """
    commit = resolve(where, rev)
    held = held_text(commit, declaration.NAME)
    before = declaration.trees_in(held.body) if held.held else declaration.DEFAULTED
    at_head = {tree for tree in before.listed if held_kind(commit, tree) is Held.TREE}
    now = {tree for tree in before.listed if _is_real_dir(where / tree)}
    return treesguard.lost_trees(before, declaration.read_trees(where), at_head, now)


def _trees_main(argv: list[str]) -> int:
    """Run `mikemol-ratchet trees REPO [--rev REV]`: the pycheck trees only grow (W3103, W4091).

    ⚑ A TREE THE REVISION JUDGED AND THE WORKING TREE STILL HOLDS MAY NOT BE LEFT OUT of the working
    declaration. A revision with no declaration, or none naming `pycheck.trees`, judged the default
    four that its own tree held, so a repository that never declared may not narrow those either,
    and one without `checks/` or `tools/` may declare exactly what it has.

    Returns:
        0 when every tree is still judged, 1 after one line per dropped one, and CANNOT_CENSUS
        when either declaration cannot be read or git cannot be asked (a revision that does not
        resolve, a directory that is no work tree).

    """
    parser = argparse.ArgumentParser(prog=f"mikemol-ratchet {_TREES}")
    parser.add_argument("repo", type=Path, help="a git work tree holding ratchets.json")
    parser.add_argument("--rev", default="HEAD", help="the revision to compare against")
    opts: dict[str, object] = vars(parser.parse_args(argv))
    where = Path(str(opts["repo"]))
    rev = str(opts["rev"])
    try:
        lost = _trees_lost(where, rev)
    except (DeclarationError, AskError) as fault:
        sys.stderr.write(f"mikemol-ratchet {_TREES}: {fault}\n")
        return CANNOT_CENSUS
    for line in lost:
        sys.stdout.write(f"{line}\n")
    return 1 if lost else 0


_SUBCOMMANDS = {
    _REMAP: _remap_main,
    _CENSUS: census_main,
    _REBASELINES: rebaselines_main,
    _DECLARE: _declare_main,
    _RETIRED: _retired_main,
    _TREES: _trees_main,
}


def main(argv: list[str] | None = None) -> int:
    """Run the ratchet for one distribution; 0 on pass, 1 on refusal, 2 when it cannot census.

    ⚑ `remap` AS THE FIRST ARGUMENT SELECTS THE SUBCOMMAND. A distribution directory literally
    named `remap` is reached as `./remap`.

    ⚑⚑ `--key-schema` IS DECLARED BY THE CALLER, NEVER GUESSED FROM THE KEYS. This package reads
    no per-distribution config, so the flag is the declaration; a schema inferred from key shape
    would read a malformed key as whichever schema it happened to fit. A census key the declared
    schema cannot parse refuses by name, and `--init-absent` mints nothing.

    Returns:
        0 on pass, 1 on refusal, CANNOT_CENSUS when ruff could not produce a census (the remap
        subcommand returns its own codes).

    """
    args_in = sys.argv[1:] if argv is None else argv
    subcommand = _SUBCOMMANDS.get(args_in[0]) if args_in else None
    if subcommand is not None:
        return subcommand(args_in[1:])
    parser = argparse.ArgumentParser(
        prog="mikemol-ratchet",
        description=__doc__,
        epilog=f"subcommand: mikemol-ratchet {_REMAP} DIST FILE... [--rev REV] [--write]",
    )
    parser.add_argument("dist", type=Path, help="the distribution root to census")
    parser.add_argument(
        "--init-absent",
        action="store_true",
        help="mint a baseline that does not exist yet (the birth move)",
    )
    parser.add_argument(
        "--write", action="store_true", help="lower the baseline when the census pays debt down"
    )
    parser.add_argument(
        "--key-schema",
        choices=SCHEMA_NAMES,
        default=RUFF,
        help="the declared grammar of a baseline key (default: ruff path:rule)",
    )
    args = parser.parse_args(args_in)

    # ⚑⚑ argparse's `Namespace` is untyped, so `args.dist` is `Any` and poisons the expression
    # it lands in under `disallow_any_expr` — and the poison is at the ATTRIBUTE ACCESS, so
    # wrapping it in `str()` narrows the result while the access itself is still a finding. The
    # boundary is `vars()`, which is a plain `dict[str, Any]`: reading through it and narrowing
    # each value once is the repair the rule exists to force. Silencing it would push the `Any`
    # downstream into `run_ruff` and the baseline path, which is exactly what hooks'
    # `mikemol.hooks.payload` exists to prevent for hook payloads.
    opts: dict[str, object] = vars(args)
    dist = Path(str(opts["dist"]))
    init_absent = bool(opts["init_absent"])
    write = bool(opts["write"])
    schema = str(opts["key_schema"])
    path = dist / _BASELINE
    try:
        census = run_ruff(dist, preview=True)
    except CensusUnavailableError as exc:
        sys.stderr.write(f"{exc}\n")
        return CANNOT_CENSUS

    if init_absent:
        state, _keys = read_baseline(path)
        if state is not BaselineState.ABSENT:
            sys.stderr.write(f"{path} is {state}, not ABSENT — refusing to re-mint\n")
            return 1
        try:
            parse_all(schema_named(schema), census)
        except MalformedKeyError as exc:
            sys.stderr.write(f"key schema {schema!r} refused: {exc} — minting nothing\n")
            return 1
        write_baseline(path, census, write=True)
        sys.stdout.write(f"{path}: minted {len(census)} key(s)\n")
        return 0

    code, lines = ratchet(census, path, write=write, schema=schema)
    for line in lines:
        sys.stdout.write(f"{line}\n")
    return code


# ⚑⚑ WITHOUT THIS GUARD THE MODULE DEFINES `main` AND NEVER CALLS IT. The console script installed
# by `[project.scripts]` calls it by name, so the venv path worked and hid the gap — but a
# `py_binary` naming this file as `main` RUNS IT AS A SCRIPT, and a script whose entry point is
# never invoked exits 0 having done nothing. Measured: the bazel target reported PASS with an
# empty transcript, which is why the caller now refuses on empty output.
if __name__ == "__main__":
    sys.exit(main())
