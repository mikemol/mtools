# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Emit warrants.bib entries for test modules, transcribed from test docstrings.

Usage: mikemol-gen-warrants [--root DIR] [--layout L] <dist> <module> <section>
           >> <dist>/warrants.bib
   or: mikemol-gen-warrants [--root DIR] [--layout L] <dist> <module>=<section> [...] >> ...
   or: mikemol-gen-warrants --write [--prune] [--title KEY=TITLE ...] <dist> <module>=<section> ...
   or: mikemol-gen-warrants [--write] --refresh <dist> <module>=<section> ...

where <root>/<dist>/tests/test_<module>.py is the file and <section> is the RUBRIC KEY verbatim. A
function whose `-k <name>}` check already appears in warrants.bib is skipped, so re-running over a
grown file emits only the new functions. Several pairs in one call emit in the order given, into
one stream: a whole new distribution in one append, with no shell loop and no interleaving.

⚑⚑ `--write` DOES THE WHOLE JOB (W835, operator 2026-10-06: always mechanize). The stream form left
two hand steps: a `>>` redirect, and a rubric row for any new section, typed by hand, whose lost
trailing TAB broke the commit gate twice in one day. `--write` appends the entries to
`<dist>/warrants.bib` and a row for each new section to the dist's rubric, in whichever of
`rubric.jsonl` or `rubric.tsv` it has (the format is moving), taking each new section's heading from
`--title KEY=TITLE`. It never rewrites or reorders an existing row. A new section with no title is
exit 2 BEFORE anything is written, so a half-update never exists.

⚑ `--prune` REMOVES THE OTHER HALF OF A RENAME: a warrant whose check names a test function that no
longer exists in its test module (or a module that no longer exists) is a claim about nothing, and
renaming or deleting a test leaves one behind. It is dropped before the new entries are appended;
entries whose test still exists are kept byte for byte. Only with `--write`.

⚑⚑ `--prune` IS CHECKED AGAINST AN INDEPENDENT DERIVATION, AND `--dry-run` SHOWS IT (W840, operator
2026-10-06: "set equality, not read the count"). The 41-warrant prune of fence printed a plausible
number and was wrong. `--prune` now REFUSES (exit 2, nothing written) unless the set it would drop
equals the ORPHAN WARRANT set `count_test_functions.py --pairing` reports for the same distribution,
a separate parse, naming every pair in the symmetric difference; an absent or unrunnable checker is
also a refusal. `--dry-run` changes nothing and prints each warrant key it would drop with the
verdict of that comparison (exit 0 when equal, 2 when not); it still takes the usual operands.

⚑⚑ `--refresh` KEEPS A CLAIM TRUE WHEN ITS TEST'S DOCSTRING CHANGES (W4132, host ruling 2026-12-21:
the bib must not go stale, since a known-false claim in a tracked file is a false record). Every
function's first run writes its claim from its docstring and no later run touches it, so a fixed
docstring left the bib saying the old thing, and the only edit was by hand, which standing rule 14
forbids. For each entry of the named modules whose test still exists, `--refresh` renders the
docstring's claim again; where it differs, ONLY the `claim` and `title` fields are rewritten (the
title is the docstring's first line, so it is as false as the claim; key, section, check and every
other byte stay), and an entry already equal is untouched, so a run over an unchanged module is
byte-identical. Without `--write` it changes nothing and prints each key with
the old and the new claim; with `--write` it rewrites the bib, then appends and prunes as usual. A
brace in a docstring whose claim would change exits 2 before anything is written, as emit does. An
entry whose test is gone is `--prune`'s, not this.

⚑⚑ TWO LAYOUTS, BECAUSE THE ROOT IS NOT A DISTRIBUTION (W669). `--layout dist` (the default) is the
layout above: the file under `tests/`, keys `<dist>-<module>-...`, checks run by the distribution's
own `.venv`. `--layout atom` is the repository root's: a test module BESIDE the script it tests
(the runner every distribution's `mutants` target shares), keyed `root-<module>-...` and checked by
the hooks venv's interpreter from the repository root, which is how `check_mutants/warrants.bib`
was written by hand before this existed. In `atom`, `<dist>` names the directory holding the module
and its bib.

⚑ THE ROOT IS THE CWD OR `--root`, NEVER `__file__`. The origin (`.claude/gen_warrants.py`)
derived it from its own location, which is the defect this package exists to end: an installed
module lives in a venv, and a worktree's tests are invisible to a root fixed at the main repo.

⚑ A BRACE IN A DOCSTRING EXITS 2 — the could-not-transcribe code — and writes nothing to stdout,
so a `>>` append never receives a half-stream.

CONSUMED BY: the `mikemol-gen-warrants` console script.
"""

import argparse
import ast
import json
import re
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path

from mikemol.hooks.payload import as_record, text_of
from mikemol.hooks.warrant_crosscheck import UnverifiableError, difference, independent_orphans

_ARTICLES = ("a", "an", "the")
_LEGACY_ARGC = 2
RUBRIC_NAMES = ("rubric.jsonl", "rubric.tsv")
EXIT_UNTRANSCRIBABLE = 2
# One bib entry, from its `@misc{key,` line to the `}` that closes it on a line of its own, and the
# test a warrant's check names: `-m pytest <file> -k <function>}`.
_ENTRY = re.compile(r"\n?@misc\{[^,\n]+,\n.*?\n\}\n", re.DOTALL)
_CHECKED_TEST = re.compile(r"-m pytest (\S+) -k (\w+)\}")
_KEY = re.compile(r"@misc\{([^,\n]+),")
_SECTION = re.compile(r"^\s*section\s*=\s*\{([^}]*)\}", re.MULTILINE)
# The claim field as the generator writes it: group 2 is its text, up to the `check` field.
_CLAIM_FIELD = re.compile(r"(\n  claim  = \{)(.*?)(\},\n  check)", re.DOTALL)
_TITLE_FIELD = re.compile(r"(\n  title  = \{)(.*?)(\},\n  claim)", re.DOTALL)


class BraceError(ValueError):
    """A docstring carries a brace, which would corrupt a BibTeX field."""


class RubricError(ValueError):
    """A new section has no heading, or a heading the rubric format cannot carry."""


@dataclass(frozen=True)
class Layout:
    """Where a test module lives and how its warrants are keyed and checked.

    `tests` is the module's path under its base, with `{module}` filled in; `runner` is the
    interpreter the check command names; `key_prefix` replaces the distribution name in the key, or
    is None to keep it.
    """

    tests: str
    runner: str
    key_prefix: str | None


DIST = Layout("tests/test_{module}.py", ".venv/bin/python3", None)
ATOM = Layout("test_{module}.py", "hooks/.venv/bin/python3", "root")
LAYOUTS = {"dist": DIST, "atom": ATOM}
_LAYOUT_NAMES: tuple[str, ...] = tuple(LAYOUTS)


@dataclass(frozen=True)
class Spec:
    """One module to transcribe: where it is, the rubric section its entries land in, its layout."""

    dist: str
    module: str
    section: str
    layout: Layout = DIST

    @property
    def test_file(self) -> str:
        """Name the module's test file as its check commands spell it."""
        return self.layout.tests.format(module=self.module)

    @property
    def key_prefix(self) -> str:
        """Name the prefix every key of this module starts with."""
        return f"{self.layout.key_prefix or self.dist}-{self.module.replace('_', '-')}-"


@dataclass(frozen=True)
class Refresh:
    """One claim `--refresh` rewrites: the warrant's key, the claim it holds and the one it gets."""

    key: str
    old: str
    new: str


@dataclass(frozen=True)
class Options:
    """What one invocation asked for, read from the command line."""

    root: Path
    dist: str
    pairs: list[tuple[str, str]]
    layout: Layout
    titles: dict[str, str]
    write: bool
    prune: bool
    dry_run: bool = False
    refresh: bool = False


def title_of(doc: str) -> str:
    """Render a test docstring as the text of a bib `title` field.

    Returns:
        the docstring's first line, without its closing period.

    """
    return doc.partition("\n")[0].strip().rstrip(".")


def claim_of(doc: str) -> str:
    """Render a test docstring as the text of a bib `claim` field.

    Returns:
        the docstring's words, markers dropped, wrapped at 88 columns.

    """
    first, _, rest = doc.partition("\n")
    body = " ".join((first + " " + rest).split()).replace("⚑", "").replace("  ", " ")
    return textwrap.fill(body, width=88, subsequent_indent=" " * 12)


def _entry(spec: Spec, node: ast.FunctionDef, bib: str) -> str | None:
    """Render one function's entry, or None when the bib already carries it.

    Returns:
        the entry text, or None when already present.

    Raises:
        BraceError: the docstring carries a brace.

    """
    # Keyed on the FILE and the name: two modules may share a test name, and a name-only check
    # skipped the second.
    if f"{spec.test_file} -k {node.name}}}" in bib:
        return None
    doc = ast.get_docstring(node) or ""
    if "{" in doc or "}" in doc:
        msg = f"brace in docstring of {node.name}"
        raise BraceError(msg)
    words = node.name[len("test_") :].split("_")
    prefix = spec.key_prefix
    # An older entry may carry no `check` and keep the leading article in its key.
    if f"{{{prefix}{'-'.join(words)}," in bib:
        return None
    if words[0] in _ARTICLES:
        words = words[1:]
    key = prefix + "-".join(words)
    if f"{{{key}," in bib:
        return None
    title = title_of(doc)
    claim = claim_of(doc)
    check = f"cmd:{spec.layout.runner} -m pytest {spec.test_file} -k {node.name}"
    return (
        f"@misc{{{key},\n"
        f"  section = {{{spec.section}}},\n"
        f"  title  = {{{title}}},\n"
        f"  claim  = {{{claim}}},\n"
        f"  check  = {{{check}}},\n"
        f"}}\n"
    )


def bib_text(path: Path) -> str:
    """Read a warrants.bib, or "" for a distribution that has none yet.

    ⚑ A DISTRIBUTION'S FIRST WARRANTS HAD NO WAY IN (mtools:W873): `--write` read the bib first,
    so a new distribution needed one to exist, and the only ways to make it were a hand edit
    (refused by standing rule 14: the bib is appended from this tool's output, never edited) or a
    shell `touch`, the same hand move under another name. A missing bib is an empty one.

    Returns:
        the file's text, or the empty string when it does not exist.

    """
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def emit(root: Path, dist: str, pairs: list[tuple[str, str]], layout: Layout = DIST) -> list[str]:
    """Return the missing entries for each (module, section) pair, in the order given.

    Returns:
        one entry per test function the bib does not yet carry.

    """
    base = root / dist
    bib = bib_text(base / "warrants.bib")
    out: list[str] = []
    for module, section in pairs:
        spec = Spec(dist, module, section, layout)
        tree = ast.parse((base / spec.test_file).read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                entry = _entry(spec, node, bib)
                if entry is not None:
                    out.append(entry)
    return out


def _defined_tests(path: Path) -> set[str] | None:
    """Name the test functions a module defines.

    Returns:
        the names, or None when the module does not exist or does not parse.

    """
    docs = _test_docs(path)
    return None if docs is None else set(docs)


def _test_docs(path: Path) -> dict[str, str] | None:
    """Read each test function a module defines with its docstring ("" when it has none).

    Returns:
        the docstring by function name, or None when the module does not exist or does not parse.

    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except Exception as caught:
        if not isinstance(caught, (OSError, SyntaxError)):
            raise
        return None
    # ⚑ THE WHOLE TREE, NOT THE MODULE LEVEL: a class-based suite (fence's `class TestCaps: def
    # test_…`) defines its tests as methods, and reading only the top level judged 41 live warrants
    # stale in fence on the first real run. The pairing check walks the tree for the same reason.
    return {
        node.name: ast.get_docstring(node) or ""
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    }


def _stale_pair(
    base: Path, defined: dict[str, set[str] | None], text: str
) -> tuple[str, str] | None:
    """Say whether one bib entry's check names a test that no longer exists.

    ⚑ AN ENTRY WITH NO PARSEABLE CHECK IS KEPT: an older entry may carry none, and what cannot be
    shown stale is not removed. A module that no longer exists makes all its entries stale.

    Returns:
        the (module, test name) its check names when that test is gone, else None.

    """
    checked = _CHECKED_TEST.search(text)
    if checked is None:
        return None
    module, name = checked.group(1), checked.group(2)
    if module not in defined:
        defined[module] = _defined_tests(base / module)
    tests = defined[module]
    return None if tests is not None and name in tests else (module, name)


def prune(base: Path, bib: str) -> tuple[str, int]:
    """Drop the entries whose check names a test that no longer exists.

    Returns:
        the bib text without the stale entries, and how many were dropped.

    """
    defined: dict[str, set[str] | None] = {}
    dropped = 0

    def keep(found: re.Match[str]) -> str:
        nonlocal dropped
        text = found.group(0)
        if _stale_pair(base, defined, text) is None:
            return text
        dropped += 1
        return ""

    return _ENTRY.sub(keep, bib), dropped


def would_drop(base: Path, bib: str) -> list[tuple[str, str, str]]:
    """List what `prune` would drop, by the same rule, without dropping it.

    Returns:
        (warrant key, module, test name) for each stale entry, in bib order.

    """
    defined: dict[str, set[str] | None] = {}
    found: list[tuple[str, str, str]] = []
    for entry in _ENTRY.finditer(bib):
        pair = _stale_pair(base, defined, entry.group(0))
        key = _KEY.search(entry.group(0))
        if pair is not None and key is not None:
            found.append((key.group(1), *pair))
    return found


def _reworded(text: str, field: re.Match[str], doc: str) -> str:
    """Put a docstring's claim, and the title it also yields, into one entry's text.

    The title is the docstring's first line, so a claim that changes leaves the title false too.
    The claim field follows the title field, so rewriting it first leaves the title in place.

    Returns:
        the entry's text with both fields read from `doc`.

    """
    text = text[: field.start(2)] + claim_of(doc) + text[field.end(2) :]
    named = _TITLE_FIELD.search(text)
    if named is None:
        return text
    return text[: named.start(2)] + title_of(doc) + text[named.end(2) :]


def refresh(base: Path, bib: str, files: set[str]) -> tuple[str, list[Refresh]]:
    """Rewrite the claim, and the title, of each entry whose test docstring has changed.

    ⚑ ONLY THE CLAIM AND TITLE FIELDS, ONLY FOR A TEST THAT STILL EXISTS, in one of the named test
    files: the key, section and check of an entry, and every entry whose claim already reads as its
    docstring does, keep their bytes. An entry with no parseable check or claim is kept, and so is
    one whose test is gone (that is `--prune`'s).

    A changed docstring that carries a brace raises `BraceError`, which would corrupt the field.

    Returns:
        the bib text with the claims rewritten, and each change in bib order.

    """
    docs: dict[str, dict[str, str] | None] = {}
    changes: list[Refresh] = []

    def swap(found: re.Match[str]) -> str:
        text = found.group(0)
        checked = _CHECKED_TEST.search(text)
        key = _KEY.search(text)
        field = _CLAIM_FIELD.search(text)
        if checked is None or key is None or field is None or checked.group(1) not in files:
            return text
        module, name = checked.group(1), checked.group(2)
        if module not in docs:
            docs[module] = _test_docs(base / module)
        tests = docs[module]
        if tests is None or name not in tests:
            return text
        new = claim_of(tests[name])
        old = field.group(2)
        if new == old:
            return text
        if "{" in tests[name] or "}" in tests[name]:
            msg = f"brace in docstring of {name}"
            raise BraceError(msg)
        changes.append(Refresh(key.group(1), old, new))
        return _reworded(text, field, tests[name])

    return _ENTRY.sub(swap, bib), changes


def rubric_file(base: Path) -> Path | None:
    """Find the distribution's rubric: `rubric.jsonl` when it has one, else `rubric.tsv`.

    Returns:
        the rubric's path, or None for a distribution with no rubric.

    """
    return next((base / name for name in RUBRIC_NAMES if (base / name).is_file()), None)


def _row_key(path: Path, line: str) -> str | None:
    """Read the section key of one rubric line.

    Returns:
        the key, or None for a comment or blank line (they name nothing).

    """
    if not line.strip() or line.startswith("#"):
        return None
    if path.suffix == ".jsonl":
        parsed: object = json.loads(line)
        return text_of(as_record(parsed).get("key"))
    return line.split("\t", 1)[0].strip()


def rubric_keys(path: Path) -> set[str]:
    """Read the section keys a rubric already declares.

    Returns:
        the keys, from either format; comment and blank lines name nothing.

    """
    keys = (_row_key(path, line) for line in path.read_text(encoding="utf-8").splitlines())
    return {key for key in keys if key is not None}


def prune_rubric(path: Path, bib: str) -> int:
    """Drop the rubric rows whose section has no warrant left in `bib` (W925).

    ⚑ THE OTHER HALF OF A PRUNE: deleting a test module drops its warrants (`prune`) but left its
    section's rubric row, and the pairing gate refuses a rubric row without a warrant. The rule is
    the gate's own, so a prune can no longer leave the pairing in a state the gate rejects. Comments
    and blank lines, and each kept row's exact bytes (trailing tab included), are untouched.

    Returns:
        how many rows were dropped; the file is rewritten only when it is more than zero.

    """
    present = {str(found.group(1)) for found in _SECTION.finditer(bib)}
    kept: list[str] = []
    dropped = 0
    for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        key = _row_key(path, line)
        if key is not None and key not in present:
            dropped += 1
        else:
            kept.append(line)
    if dropped:
        path.write_text("".join(kept), encoding="utf-8")
    return dropped


def rubric_row(path: Path, key: str, title: str) -> str:
    """Render one rubric row in the rubric's own format.

    Returns:
        the row, newline-terminated.

    Raises:
        RubricError: the title holds a tab or a newline (a tsv row cannot carry either).

    """
    if "\t" in title or "\n" in title:
        msg = f"the heading for {key!r} holds a tab or a newline"
        raise RubricError(msg)
    if path.suffix == ".jsonl":
        record: dict[str, str] = {"key": key, "title": title}
        return json.dumps(record, ensure_ascii=False) + "\n"
    return f"{key}\t{title}\n"


def new_rubric_rows(
    base: Path, sections: list[str], titles: dict[str, str]
) -> tuple[Path | None, list[str]]:
    """Build the rows for every section the rubric does not yet declare, in the order given.

    Returns:
        the rubric file (None when the distribution has none, so nothing is added) and the rows.

    Raises:
        RubricError: a new section has no heading.

    """
    path = rubric_file(base)
    if path is None:
        return None, []
    known = rubric_keys(path)
    rows: list[str] = []
    for section in sections:
        if section in known:
            continue
        if section not in titles:
            msg = f"section {section!r} is not in {path.name}: pass --title {section}=<heading>"
            raise RubricError(msg)
        rows.append(rubric_row(path, section, titles[section]))
        known.add(section)
    return path, rows


def append_text(path: Path, text: str) -> None:
    """Append `text` to `path`, first ending an unterminated last line."""
    existing = bib_text(path)
    lead = "" if not existing or existing.endswith("\n") else "\n"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(lead + text)


def _pairs(args: list[str]) -> list[tuple[str, str]]:
    """Read the legacy `<module> <section>` form or the `<module>=<section>` list.

    Returns:
        the (module, section) pairs.

    """
    if len(args) == _LEGACY_ARGC and "=" not in args[0]:
        return [(args[0], args[1])]
    return [(m, s) for m, _, s in (arg.partition("=") for arg in args)]


def _titles(given: list[str]) -> dict[str, str]:
    """Read the repeated `KEY=TITLE` options.

    Returns:
        the heading for each key named.

    """
    return {key: title for key, _, title in (item.partition("=") for item in given)}


def _options(argv: list[str] | None) -> Options:
    """Read the command line.

    Returns:
        the options; argparse exits 2 on a usage error.

    """
    parser = argparse.ArgumentParser(prog="mikemol-gen-warrants", description=__doc__)
    parser.add_argument("--root", default=None, help="repo root (default: the cwd)")
    parser.add_argument("--layout", choices=_LAYOUT_NAMES, default="dist", help="test layout")
    parser.add_argument("--write", action="store_true", help="append to the bib and the rubric")
    parser.add_argument("--prune", action="store_true", help="with --write: drop stale warrants")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="list the warrants --prune would drop and check them against the pairing check "
        "(changes nothing)",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="rewrite each claim whose test docstring changed (with --write), or list them",
    )
    parser.add_argument("--title", action="append", help="KEY=HEADING, a new section")
    parser.add_argument("dist")
    parser.add_argument("pairs", nargs="+")
    # ⚑ argparse's `Namespace` is untyped; `vars()` is the boundary, narrowed once per value.
    opts: dict[str, object] = vars(parser.parse_args(argv))
    root_arg = opts["root"]
    pairs_arg = opts["pairs"]
    title_arg = opts["title"]
    return Options(
        root=Path(root_arg) if isinstance(root_arg, str) else Path.cwd(),
        dist=str(opts["dist"]),
        pairs=_pairs([str(a) for a in pairs_arg] if isinstance(pairs_arg, list) else []),
        layout=LAYOUTS[str(opts["layout"])],
        titles=_titles([str(t) for t in title_arg] if isinstance(title_arg, list) else []),
        write=bool(opts["write"]),
        prune=bool(opts["prune"]),
        dry_run=bool(opts["dry_run"]),
        refresh=bool(opts["refresh"]),
    )


def _verified_drops(options: Options) -> tuple[list[tuple[str, str, str]], list[str]]:
    """Find what a prune would drop and compare it with the independent orphan set (W840).

    Returns:
        the (key, module, name) entries it would drop, and the problems: every pair on which the
        pairing check disagrees, or why it could not be asked. No problems means set equality.

    """
    base = options.root / options.dist
    drops = would_drop(base, (base / "warrants.bib").read_text(encoding="utf-8"))
    try:
        orphans = independent_orphans(options.root, options.dist)
    except UnverifiableError as err:
        return drops, [str(err)]
    return drops, difference({(module, name) for _, module, name in drops}, orphans)


def _gate_prune(options: Options) -> int | None:
    """Refuse a prune the independent check disagrees with, or answer a dry run (W840).

    ⚑ BEFORE ANYTHING IS WRITTEN: a refusal here leaves the bib, the rubric and the appended
    entries all untouched, so a disagreement is never half a prune.

    Returns:
        an exit code when the run is over (a dry run's verdict, or a refusal), else None.

    """
    if not (options.dry_run or (options.prune and options.write)):
        return None
    drops, problems = _verified_drops(options)
    if options.dry_run:
        for key, module, name in drops:
            sys.stdout.write(f"WOULD DROP {key}  {module}::{name}\n")
        verdict = "equal to" if not problems else "DISAGREES WITH"
        sys.stdout.write(f"{len(drops)} would drop; {verdict} the pairing check's orphan set\n")
    for problem in problems:
        sys.stderr.write(f"{problem}\n")
    if problems:
        return EXIT_UNTRANSCRIBABLE
    return 0 if options.dry_run else None


def drop_empty_rubric_rows(base: Path) -> None:
    """Drop the rubric rows a prune left without a warrant, and say how many (W925)."""
    path = rubric_file(base)
    if path is None:
        return
    gone = prune_rubric(path, (base / "warrants.bib").read_text(encoding="utf-8"))
    if gone:
        sys.stderr.write(f"{gone} rubric rows left without a warrant dropped\n")


def _apply(options: Options, entries: list[str], rubric: Path | None, rows: list[str]) -> int:
    """Prune stale warrants when asked, then append the entries and the rubric rows.

    ⚑ EVERYTHING WAS BUILT BEFORE THIS RUNS: a refusal (a brace, an untitled section) has already
    happened, so what is written here cannot be half of an update.

    Returns:
        how many stale warrants were dropped.

    """
    base = options.root / options.dist
    dropped = 0
    if options.prune:
        pruned, dropped = prune(base, (base / "warrants.bib").read_text(encoding="utf-8"))
        if dropped:
            (base / "warrants.bib").write_text(pruned, encoding="utf-8")
    if entries:
        append_text(base / "warrants.bib", "\n" + "\n".join(entries))
    if rubric is not None and rows:
        append_text(rubric, "".join(rows))
    if options.prune:
        drop_empty_rubric_rows(base)
    return dropped


def _flat(claim: str) -> str:
    """Put a wrapped claim on one line, for the list `--refresh` prints.

    Returns:
        the claim's words, single-spaced.

    """
    return " ".join(claim.split())


@dataclass(frozen=True)
class Plan:
    """Everything one run will do, built before anything is written.

    `out` is the missing entries; `rubric` and `rows` the rubric's file and its new rows (none
    without `--write`); `claims` the bib text with the refreshed claims and `changes` each one.
    """

    out: list[str]
    rubric: Path | None
    rows: list[str]
    claims: str
    changes: list[Refresh]


def _plan(options: Options) -> Plan:
    """Build the run's whole plan, so that a refusal (a brace, an untitled section) is first.

    Returns:
        the plan.

    """
    base = options.root / options.dist
    out = emit(options.root, options.dist, options.pairs, options.layout)
    claims = ""
    changes: list[Refresh] = []
    if options.refresh:
        specs = [Spec(options.dist, m, s, options.layout) for m, s in options.pairs]
        claims, changes = refresh(
            base, bib_text(base / "warrants.bib"), {spec.test_file for spec in specs}
        )
    rubric: Path | None = None
    rows: list[str] = []
    if options.write:
        sections = [section for _, section in options.pairs]
        rubric, rows = new_rubric_rows(base, sections, options.titles)
    return Plan(out, rubric, rows, claims, changes)


def _list_refresh(changes: list[Refresh]) -> int:
    """Print each claim `--refresh` would rewrite, with the old and the new text.

    Returns:
        0.

    """
    for change in changes:
        sys.stdout.write(f"REFRESH {change.key}\n")
        sys.stdout.write(f"  old: {_flat(change.old)}\n  new: {_flat(change.new)}\n")
    sys.stderr.write(f"{len(changes)} claims would be refreshed\n")
    return 0


def _write(options: Options, plan: Plan) -> int:
    """Store the refreshed claims, then prune and append, and report the counts on stderr.

    Returns:
        0.

    """
    if plan.changes:
        (options.root / options.dist / "warrants.bib").write_text(plan.claims, encoding="utf-8")
    dropped = _apply(options, plan.out, plan.rubric, plan.rows)
    refreshed = f", {len(plan.changes)} claims refreshed" if options.refresh else ""
    sys.stderr.write(
        f"{len(plan.out)} warrants appended, {dropped} stale dropped, {len(plan.rows)} rubric rows"
        f"{refreshed}\n"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    """Write or print the missing entries, and report the counts on stderr.

    Returns:
        0 on success, 2 when a docstring carries a brace or a new section has no heading.

    """
    options = _options(argv)
    try:
        plan = _plan(options)
    except Exception as err:
        if not isinstance(err, (BraceError, RubricError)):
            raise
        sys.stderr.write(f"{err}\n")
        return EXIT_UNTRANSCRIBABLE
    refused = _gate_prune(options)
    if refused is not None:
        return refused
    if options.refresh and not options.write:
        return _list_refresh(plan.changes)
    if options.write:
        return _write(options, plan)
    if plan.out:
        sys.stdout.write("\n" + "\n".join(plan.out))
    sys.stderr.write(f"{len(plan.out)} warrants\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
