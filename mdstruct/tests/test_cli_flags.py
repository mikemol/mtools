# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A flag a mode does not implement must REFUSE, never be silently ignored.

⚑⚑⚑ AN IGNORED FLAG IS WORSE THAN AN ABSENT ONE, AND A PEER MEASURED IT ON THIS TOOL. `rows`
accepted `--table N` and returned every row of every table, byte-identically for a valid index, a
different valid index, and an impossible one. Their control is what makes it a finding rather than
a suspicion: `--table 99` on a five-table document returned all 33 rows.

⚑⚑ THE COST LANDED IN A COMMIT MESSAGE OF MINE. I wrote *"measured with `mdstruct rows --table
6`"* as the evidence sentence for a defect report, and that operation never occurred — I had read
the full output and attributed the isolation to a filter that did nothing. The conclusion was
right and the reproduction step does not reproduce, which is one revision from a finding nobody
can re-derive.

⚑ THE ASYMMETRY IS THE TRAP. `classify` parses `--table` and refuses an unparseable value;
`rows` never looks for it. So the flag works in the mode a reader tries second, and the two modes
share a document, a vocabulary and a help text. `_rows` already refuses an unparseable `--col` and
refuses `--col` without `--starts` — it had the discipline for the flags it knew about, and no way
to notice one it did not.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import io
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, instance, needed
from mikemol.procrun.proc import capture

from mikemol.mdstruct import cli as _cli_module

pytestmark = pytest.mark.needs_pandoc

_FIXTURE = """# Doc

| alpha | beta |
|---|---|
| a1 | b1 |

| gamma | delta |
|---|---|
| g1 | d1 |
| g2 | d2 |
"""

# Table 1 holds two rows; table 0 holds one. Distinct sizes, so a scoped read is distinguishable
# from an unscoped one by COUNT as well as by content.
_TABLE_ONE_ROWS = 2

# No such table: the fixture has two. ⚑ The control — a flag that does nothing returns the same
# answer here as for a valid index, which is what makes the defect invisible without it.
_IMPOSSIBLE = "99"

_REFUSED = 2

# ⚑ THE MODULE'S SOURCE, LOCATED VIA THE IMPORTED PACKAGE rather than from this file's own path.
# A `Path(__file__).parent.parent / "src" / ...` spelling is the runfiles-layout trap this suite
# has already paid for twice: under bazel the tests and the sources sit in different trees, and a
# relative walk names nothing there while reading as correct here.
# ⚑ THE MODULE OBJECT, NOT `find_spec`, because a spec's `origin` is `str | None` on a spec that is
# itself `ModuleSpec | None` — two unions to narrow for a path that is not in question once the
# import succeeded. `__file__` on an imported module is the same fact with one narrowing.
_CLI_SOURCE = Path(str(_cli_module.__file__))


@dataclass(frozen=True)
class _Done:
    """The three fields of a finished child these arms read."""

    returncode: int
    stdout: str
    stderr: str


def _run(
    doc: Path,
    *args: str,
    mode: str = "rows",
    extra: list[str] | None = None,
    terminator: bool = False,
) -> _Done:
    """Invoke the CLI as a caller does, as a subprocess rather than in-process.

    ⚑ A SUBPROCESS IS THE SUBJECT HERE, NOT A CONVENIENCE. These arms are about what a mode does
    with an argv it does not understand, and an in-process call would test the library function
    the flag was supposed to reach — which is the very step the defect skipped.

    ⚑⚑ `mode` DEFAULTS TO `rows` SO THE FOUR EXISTING CALLERS ARE UNCHANGED. Rewriting them to
    pass a mode they already imply would be a diff across arms this change does not touch, and
    each one edited is one more chance to alter a measurement while meaning to relocate it.

    Args:
        doc: the fixture document, passed as the mode's path operand.
        *args: trailing arguments after the path, for the `rows`-shaped callers.
        mode: which mode to dispatch.
        extra: arguments placed AFTER the path, for modes taking modifiers.
        terminator: place `--` before the first of `*args`, so a dash-leading operand is passed
            as an operand rather than read as an option. ⚑ The subject of its own arm, so it is
            a parameter rather than something a caller spells inline and gets subtly wrong.

    Returns:
        the completed process, so an arm can assert on its exit status and both streams.

    """
    head = [sys.executable, "-m", "mikemol.mdstruct.cli", mode]
    # ⚑ `grep` TAKES ITS PATTERN BEFORE THE PATH and every other mode takes the path first, which
    # is the tool's own argument order — so the helper follows it rather than imposing one shape.
    lead = (
        [*(["--"] if terminator else []), *args, str(doc)] if mode == "grep" else [str(doc), *args]
    )
    done = capture([*head, *lead, *(extra or [])])
    return _Done(done.returncode, done.stdout, done.stderr)


def test_rows_scoped_to_one_table_returns_only_that_tables_rows(doc: Path) -> None:
    """⚑ THE CAPABILITY, ASSERTED BEFORE THE REFUSAL BELOW MEANS ANYTHING.

    A mode that refused every `--table` would satisfy an arm asserting only that impossible
    indices are rejected. This pins that a valid index does the thing the flag claims.
    """
    doc.write_text(_FIXTURE, encoding="utf-8")
    result = _run(doc, "--table", "1")
    That(result.returncode).equals(0, f"a valid table index was refused: {result.stderr!r}")
    body = [ln for ln in result.stdout.splitlines() if ln.startswith("  table ")]
    That(len(body)).equals(
        _TABLE_ONE_ROWS,
        (f"--table 1 returned {len(body)} row(s), expected {_TABLE_ONE_ROWS}: {body}"),
    )
    # ⚑ NAMED, NOT COUNTED. Two populations of two can differ entirely, and the failure this arm
    # exists for returns THREE rows spanning both tables — a count alone would catch that, but a
    # future off-by-one selecting table 0 twice would not.
    needed(all("table 1" in ln for ln in body), f"a row from another table appeared: {body}")


def test_an_impossible_table_index_refuses_rather_than_returning_everything(doc: Path) -> None:
    """⚑⚑⚑ THE MEASURED DEFECT: `--table 99` returned all 33 rows of a five-table document.

    Accepted silently, and byte-identical to a valid index — so a reader who mistypes an index, or
    who assumes a flag exists in this mode because it exists in a sibling mode, receives a
    complete answer to a question they did not ask and no signal that anything was wrong.

    ⚑ A REFUSAL, NOT AN EMPTY RESULT. Returning nothing would be indistinguishable from a table
    that genuinely has no rows, which is this tree's standing absence-versus-unavailable defect
    wearing a new hat.
    """
    doc.write_text(_FIXTURE, encoding="utf-8")
    result = _run(doc, "--table", _IMPOSSIBLE)
    That(result.returncode).equals(
        _REFUSED,
        (
            f"an impossible table index returned rc={result.returncode} with "
            f"{len(result.stdout.splitlines())} line(s) of output — it must refuse"
        ),
    )
    Having(result.stderr).contains(
        _IMPOSSIBLE, (f"the refusal must name the index it rejected; stderr was {result.stderr!r}")
    )


def test_an_unparseable_table_index_refuses(doc: Path) -> None:
    """⚑ THE SAME DISCIPLINE `--col` ALREADY HAS, and the reason is recorded beside it.

    Silently reading table 0 for `--table two` would answer a question nobody asked and report it
    as a clean result. `classify` refuses this; `rows` must agree, or one document read two ways
    gives two answers to one malformed query.
    """
    doc.write_text(_FIXTURE, encoding="utf-8")
    result = _run(doc, "--table", "two")
    That(result.returncode).equals(
        _REFUSED, (f"an unparseable table index returned rc={result.returncode}; it must refuse")
    )


def test_the_usage_text_names_every_registered_mode() -> None:
    """⚑⚑⚑ THE TOOL UNDER-REPORTED ITSELF, AND A PEER CONCLUDED A MODE DID NOT EXIST.

    Two spellings of one fact, and they drifted. The unknown-mode refusal DERIVES its list from
    the dispatch registry; the usage banner is hand-written prose. Measured 2026-09-12: the
    registry held ELEVEN modes and the banner named TEN. The missing one was `verify` —
    registered, dispatchable, and named by the routing table's own instruction (*"`verify` before
    any bounded write"*).

    ⚑⚑⚑ AND I FIRST WROTE THAT AS *12 AND 11*, WHICH IS WRONG IN BOTH TERMS AND SHIPPED IN THE
    COMMIT THAT FIXED THE DEFECT. I read the refusal's comma-separated list and COUNTED IT BY EYE
    rather than running a counter — in the very repair whose subject is a hand-maintained figure
    drifting from a derived one. `linux-sources-94` re-measured and reported 11; the registry
    literal has 11 entries. The defect, the fix and this arm are unaffected, and every figure in
    them was wrong.
    ⚑⚑ THE LESSON IS NOT *COUNT MORE CAREFULLY*. It is that a count stated in prose is the same
    object as the banner this arm exists to police, one layer up — so the arm below asserts a
    RELATION between two live surfaces and never a cardinality, and cannot inherit this mistake.

    ⚑⚑ AND THE COST IS NOT COSMETIC, because the usage text is what a reader consults BEFORE
    deciding a capability is absent. `linux-sources-94` was migrating onto this tool; a mode
    absent from `--help` reads as a mode the tool does not have, and the honest conclusion from
    that reading is to keep using the other implementation.

    ⚑ BOTH SURFACES ARE DRIVEN AS PROGRAMS, which is the correction to a first cut that imported
    the module and read the registry attribute directly. That version needed a private-name escape
    AND measured an attribute rather than the artifact — and the artifact is the point: these two
    strings are what a caller actually SEES, and reading the registry in-process proves nothing
    about whether the banner a user is shown agrees with the refusal a user is shown.

    ⚑⚑ THE REFUSAL IS THE DENOMINATOR, so the arm asserts it parsed a non-empty list before
    comparing. A split that silently yielded nothing would make this pass over zero modes — the
    vacuous-arm shape, arriving in the arm written to catch a different vacuity.

    ⚑⚑⚑ AND NO CARDINALITY APPEARS ANYWHERE, INCLUDING IN THE EVIDENCE STRING. A first version
    reported *"N of M mode(s) absent"*, which is a count in prose derived from a correct
    computation — stale the instant a mode is added, and the very thing the commit correcting this
    arm's own figures was about. `linux-sources-94` found the identical defect in their uncommitted
    equivalent (*"both surfaces name the same 13 slice(s)"*) from this rule. The assertion states a
    RELATION and the message names the DIFFERING ELEMENTS; a reader who wants a total counts the
    list.

    ⚑⚑ THE COMPARISON RUNS BOTH WAYS, because one-directional containment passes a banner that
    advertises a mode the dispatcher does not have — the opposite drift, and worse for a reader,
    since they would run it and get a refusal from the tool that documented it. F-armed in both
    directions: deleting the `verify` line reds one side, and a `phantom` line documenting an
    unregistered mode reds the other. The first arm could only have caught the first.

    ⚑⚑ THE POPULATION IS TWO SURFACES, AND THAT IS A MEASUREMENT RATHER THAN AN ASSUMPTION.
    `linux-sources-94` asked this of their own equivalent and found their tree publishes THREE
    slice lists — `--help`, the refusal, and a `--slices` flag matched by neither of their
    patterns — all agreeing today, so a two-surface comparison would have reported concord over an
    incomplete population. Swept here 2026-09-12: the only other enumerations of this mode set are
    `mdstruct/build/lib/` (a stale setuptools artifact, not a live surface) and findings prose
    recording past measurements. `cli.py` is the sole publisher. ⚑ A THIRD SURFACE ADDED LATER
    WOULD NOT BE CAUGHT BY THIS ARM — the defence there is not a better pattern but a surface the
    arm does not yet read, which is the no-cardinality rule in the POPULATION dimension rather
    than the value dimension.
    """
    banner = capture([sys.executable, "-m", "mikemol.mdstruct.cli"])
    refusal = capture([sys.executable, "-m", "mikemol.mdstruct.cli", "nosuchmode", "x.md"])
    declared = refusal.stderr.split("known modes are", 1)[-1].strip().rstrip(".")
    dispatchable = {m.strip() for m in declared.split(",") if m.strip()}
    dispatchable = needed(
        dispatchable,
        (
            f"the refusal named no modes — this arm cannot measure drift without its denominator; "
            f"stderr was {refusal.stderr!r}"
        ),
    )
    # ⚑ NARROWED AT THE BOUNDARY, NOT SUPPRESSED. `re.findall` is typed `list[Any]`, so every set
    # operation below would leak an `Any` through this repository's `disallow_any_expr` — and an
    # annotation on the binding alone does NOT close it, because the comprehension still reads
    # `Any` elements. `finditer` yields `Match[str]`, whose `.group` is `str` by construction, so
    # the narrowing happens where the type is actually known rather than being asserted downstream.
    # ⚑⚑ `[\w-]` RATHER THAN `\w`, AND THE ARM CAUGHT ITS OWN GAP. When the first HYPHENATED modes
    # landed (`replace-section`, `append-section`) this pattern matched neither, and the arm
    # reported them as documented-nowhere — a TRUE statement about the pattern and a false one
    # about the banner, which had both lines. A reader's pattern is a third spelling of the mode
    # set, one layer below the two this arm compares, and it drifted the moment the naming
    # convention widened.
    documented = {
        m.group(1) for m in re.finditer(r"^    mdstruct ([\w-]+) ", banner.stderr, re.MULTILINE)
    }
    documented = needed(
        documented,
        (
            f"the usage banner named no modes — with an empty set this arm's containment check is "
            f"vacuously true in one direction; stderr was {banner.stderr!r}"
        ),
    )
    That(dispatchable).equals(
        documented,
        (
            f"the two surfaces disagree. dispatchable but undocumented: "
            f"{sorted(dispatchable - documented)} — a reader concludes these do not exist. "
            f"documented but not dispatchable: {sorted(documented - dispatchable)} — a reader runs "
            f"these and is refused by the tool that advertised them."
        ),
    )


def test_an_operand_after_the_terminator_reaches_the_mode(doc: Path) -> None:
    """⚑⚑⚑ THE DEFECT THAT BLOCKS A WRITE CLI, MEASURED AT THE READ PATH WHERE IT IS HARMLESS.

    `main` filtered every dash-leading token out of its operands, and `--` with them. So a needle
    beginning with a dash VANISHED and the operands shifted left. Measured on the shipped tool
    before the repair: `grep -- '-caveat' FILE.md` reported a usage error, because both the
    terminator and the needle were discarded as option-shaped.

    ⚑⚑ FOR A READER THAT IS A BAD RESULT; FOR A WRITE IT IS THE SILENT-WRONG-TARGET CLASS. A
    `replace-section HEADING FILE.md` whose heading vanishes leaves a VALID two-operand shape, so
    the FILE slides into the heading slot and the write lands on a section nobody named — beneath
    the ambiguity refusal and `exact=`, before `find_section` is ever called. `grep` survives only
    because its arity check catches the collapse; a two-positional writer has no such luck.

    ⚑ A HEADING BEGINNING WITH PUNCTUATION IS NOT EXOTIC. This repository's worklist is full of
    `⟐`-prefixed headings; a changelog's are routinely `-`-prefixed. The existing modes never
    surfaced this because a PATTERN that looks like a flag is unusual, and a HEADING that does
    is not.
    """
    doc.write_text("# Top\n\n-caveat appears here\n", encoding="utf-8")
    result = _run(doc, "-caveat", mode="grep", terminator=True)
    That(result.returncode).equals(
        0,
        (
            f"a dash-leading needle after `--` did not reach the searcher; rc={result.returncode}, "
            f"stderr={result.stderr!r}"
        ),
    )
    Having(result.stdout).contains(
        "-caveat",
        (
            f"the match was not reported, so the needle reached the searcher as something else; "
            f"stdout was {result.stdout!r}"
        ),
    )


def test_a_flag_the_mode_does_not_own_is_refused(doc: Path) -> None:
    """⚑⚑⚑ A FILTER CANNOT REFUSE — the other half of the same root cause.

    Every dash token was discarded unread, so `spans FILE.md --nonsense-flag` ran CLEAN and
    reported success. **A flag that does nothing is indistinguishable from a flag that worked.**
    `substrate-9c` measured the identical shape in their own writer the same day and named the
    root exactly: *the filter is the only thing reading dash tokens, and a filter cannot refuse.*

    ⚑⚑ AND THE REFUSAL IS PER-MODE, WHICH A GLOBAL UNION COULD NOT BE. `--width` is a real flag
    that `lint` owns and `spans` does not read; a union of every flag the tool accepts would admit
    it here and answer a question nobody asked. The arm below uses `--width` on `spans` precisely
    because it is the case that separates ownership from mere spelling.
    """
    doc.write_text(_FIXTURE, encoding="utf-8")
    result = _run(doc, mode="spans", extra=["--width", "80"])
    That(result.returncode).equals(
        _REFUSED,
        (
            f"`spans --width` returned rc={result.returncode} — a mode that does not read a flag "
            "must "
            f"refuse it, not ignore it"
        ),
    )
    Having(result.stderr).contains(
        "--width", (f"the refusal must name the flag it rejected; stderr was {result.stderr!r}")
    )


def test_the_owning_mode_still_accepts_its_own_flag(doc: Path) -> None:
    """⚑ THE POSITIVE CONTROL, without which the arm above passes on a broken-shut gate.

    A refusal that fires on everything is not a refusal, it is a broken-shut gate — the one-armed
    failure this repository's two-armed hook discipline exists to prevent, arriving in argument
    parsing. `lint` owns `--width`, so it must still honour it in BOTH spellings the tool's own
    `_flag` contract accepts: a check on the raw token would refuse `--width=80`, which is a worse
    defect than the one being repaired.
    """
    doc.write_text(_FIXTURE, encoding="utf-8")
    spaced = _run(doc, mode="lint", extra=["--width", "200"])
    equals = _run(doc, mode="lint", extra=["--width=200"])
    That(spaced.returncode).not_equals(
        _REFUSED,
        (
            "`lint --width 200` was refused by the mode that owns the flag; "
            f"stderr={spaced.stderr!r}"
        ),
    )
    That(equals.returncode).not_equals(
        _REFUSED,
        (
            "`lint --width=200` was refused — the `=` spelling binds in `_flag`, so refusing it "
            "here "
            f"rejects a form the tool accepts; stderr={equals.stderr!r}"
        ),
    )


# ⚑⚑ THE CONTRACT GATE'S READER, AT MODULE LEVEL RATHER THAN INSIDE THE ARM. A first cut put the
# whole walk in the test body and ruff refused it at complexity 23 — correctly: a check nobody can
# read is a check nobody can audit, and this one exists to be audited. Split by QUESTION, so each
# helper answers one and the arm states the relation.


def _string_constants(tree: ast.Module) -> dict[str, str]:
    """Return every module-level `NAME = "literal"` binding.

    ⚑ A REGISTRY KEY SPELLED AS A NAME RESOLVES THROUGH HERE. `_MODES` keys `grep` via the constant
    `_PATTERN_MODE`, and the probe that became this gate recorded the VARIABLE NAME as a mode —
    reporting a spurious disagreement plus a phantom mode that does not exist. The probe's own
    defect wearing the shape of the thing it was built to find.

    Returns:
        `{name: value}` for module-level string assignments.

    """
    out: dict[str, str] = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Constant):
            continue
        value = node.value.value
        if not isinstance(value, str):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name):
                out[target.id] = value
    return out


def _string_literals(node: ast.AST) -> set[str]:
    """Return every string literal anywhere under `node`.

    Returns:
        The set of string constants, narrowed at the boundary — `Constant.value` is a union over
        every literal type, so indexing it without this check leaks `Any` into every caller.

    """
    return {
        e.value for e in ast.walk(node) if isinstance(e, ast.Constant) and isinstance(e.value, str)
    }


def _dict_literal(tree: ast.Module, name: str, consts: dict[str, str]) -> dict[str, ast.expr]:
    """Return the annotated module-level dict `name`, keyed by resolved string.

    Args:
        tree: the parsed module.
        name: the variable to find.
        consts: module-level string constants, for a key spelled as a NAME.

    Returns:
        `{key: value_node}`, empty when the name is absent — which the arm treats as a REFUSAL
        rather than as agreement, because a parse that silently yields nothing would make every
        comparison below vacuously true.

    """
    for node in ast.walk(tree):
        if not isinstance(node, ast.AnnAssign) or not isinstance(node.target, ast.Name):
            continue
        if node.target.id != name or not isinstance(node.value, ast.Dict):
            continue
        out: dict[str, ast.expr] = {}
        for k, v in zip(node.value.keys, node.value.values, strict=True):
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                out[k.value] = v
            elif isinstance(k, ast.Name):
                out[consts.get(k.id, k.id)] = v
        return out
    return {}


def _flags_reachable(
    funcs: dict[str, ast.FunctionDef], name: str, seen: set[str] | None = None
) -> set[str]:
    """Return every dash-leading literal reachable from `name`, following local calls.

    ⚑ FOLLOWING CALLS IS WHAT MAKES THIS MEASURE THE MODE rather than its adapter. Each registry
    entry names a thin `_x_mode` wrapper that delegates to the real reader, so a walk stopping at
    the wrapper would find no flags anywhere and report every mode as declaring flags it does not
    read — a gate that fires on everything, which is the broken-shut failure.

    Returns:
        The dash-leading string literals in `name` and in everything it calls.

    """
    seen = seen if seen is not None else set()
    if name in seen or name not in funcs:
        return set()
    seen.add(name)
    out = {lit for lit in _string_literals(funcs[name]) if lit.startswith("-") and lit != "-"}
    for node in ast.walk(funcs[name]):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            out |= _flags_reachable(funcs, node.func.id, seen)
    return out


def test_every_mode_declares_exactly_the_flags_its_code_reads() -> None:
    """⚑⚑⚑ THE MODE-CONTRACT GATE, on an operator ruling, armed over a tree that ALREADY PASSES IT.

    `_MODE_OPTS` says which modifiers a mode owns; the mode's own code reads flags by name. Two
    spellings of one fact — the drift class this module already measured once in the usage banner,
    where the registry and the hand-written help disagreed and a peer concluded a mode did not
    exist. Nothing had been checking the same relation for FLAGS.

    ⚑⚑ IT ASSERTS NOTHING NEW ABOUT QUALITY, WHICH IS WHY IT CAN BE ARMED NOW. Measured before it
    was written: twelve modes, zero disagreements, and the source needed no change. Arming a gate
    over a tree that does not yet pass it blocks the commits that would clean it — this
    repository's recorded sequencing hazard — so a gate firing on nothing today is the one that may
    land today.

    ⚑ READ FROM THE AST, NOT BY IMPORTING THE REGISTRY. The pre-commit gate runs BARE PYTEST with
    no bazel and no sandbox, so the check must not depend on import machinery beyond the module
    itself, and reading the literal is what lets a failure name the MODE rather than an object.

    ⚑ SUBSTRATE'S `climode` IS THE DECLARATION FORMAT THIS ANSWERS TO, adopted as a concept rather
    than imported — on their own advice that a declaration with no gate to read it is
    built-then-orphaned. This is that gate; with it, importing their format becomes a real question.
    """
    tree = ast.parse(_CLI_SOURCE.read_text(encoding="utf-8"))
    consts = _string_constants(tree)
    declared_nodes = _dict_literal(tree, "_MODE_OPTS", consts)
    registry = _dict_literal(tree, "_MODES", consts)
    funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}

    registry = needed(
        registry,
        (
            "no mode registry parsed — every comparison below would be vacuously true over an "
            "empty "
            "population, which is the shape this gate exists to catch one level down"
        ),
    )
    universal: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "_GLOBAL_OPTS" for t in node.targets
        ):
            universal = _string_literals(node.value)
    universal = needed(
        universal,
        (
            "the universal option set parsed empty — a future global option would then read as "
            "per-mode drift in every mode at once, which is a false report, not a missed one"
        ),
    )

    declared = {mode: _string_literals(node) for mode, node in declared_nodes.items()}
    drift: dict[str, tuple[list[str], list[str]]] = {}
    for mode, entry in registry.items():
        if not isinstance(entry, ast.Name):
            continue
        owns = declared.get(mode, set()) - universal
        reads = _flags_reachable(funcs, entry.id) - universal
        if owns != reads:
            drift[mode] = (sorted(owns - reads), sorted(reads - owns))

    holds(
        not drift,
        (
            f"declaration and implementation disagree. per mode, (declared-but-unread, "
            f"read-but-undeclared): {drift} — a declared flag the code never reads is a promise "
            "the "
            "refusal still honours, so a caller passes it and NOTHING HAPPENS; a read flag that "
            "is "
            f"undeclared is REFUSED by the very check that should admit it."
        ),
    )


_MULTI_TABLE = """# Doc

| state | means |
|---|---|
| open | not yet done |
| done | finished |

| rev | what changed |
|---|---|
| r1 | a revision-log row, which carries no state and never should |
| r2 | another |
| r3 | a third |

| item | state |
|---|---|
| alpha | open |
| beta | done |
"""


def test_an_unscoped_classify_discloses_that_it_read_every_table(doc: Path) -> None:
    """⚑⚑⚑ WITHOUT ITS SPAN THIS READER INVENTS GAPS THAT READ AS DOCUMENT DEFECTS.

    Measured on a real census carrying four tables of entirely different kinds — a surveyor
    roster, a revision log, a status table, and the state vocabulary itself. Unscoped: 56 rows
    classified, 48 UNCLASSIFIED. Scoped to the one table that carries statuses: 8 rows, 0
    unclassified. Same document, same question, and the unscoped reading manufactures a 48-row
    documentation gap that does not exist, because a revision-log row was never meant to carry a
    state.

    ⚑⚑ THE RESIDUE GROUP WAS ALREADY PRINTED AND THAT IS NOT THE SAME THING. Reporting the
    unclassified count without saying WHAT WAS READ describes a defect in the DOCUMENT; naming the
    tables describes a defect in the QUESTION. This tool's own rule is that every mode prints its
    denominator, and a count of rows is half of one — the other half is which tables they are from.
    """
    doc.write_text(_MULTI_TABLE, encoding="utf-8")
    result = _run(doc, mode="classify")
    That(result.returncode).equals(
        0, (f"classify refused a document that declares states: {result.stderr!r}")
    )
    Having(result.stdout).contains(
        "ALL 3 table(s)",
        (
            f"the unscoped read did not disclose how many tables it pooled, so its unclassified "
            f"count reads as a fact about the document; stdout was {result.stdout!r}"
        ),
    )
    Having(result.stdout).contains(
        "--table",
        (
            "the disclosure does not name the route to scoping — a reader told the reading is "
            "wide "
            f"and not how to narrow it is told half of something; stdout was {result.stdout!r}"
        ),
    )


def test_a_scoped_classify_names_the_table_it_read(doc: Path) -> None:
    """⚑ THE OTHER HALF, without which a tool printing one fixed disclosure passes the arm above.

    A scope announcement that does not change with `--table` is decoration rather than a
    denominator — the same defect one level up from the one being repaired, which is why the
    control asserts the NARROW text and the absence of the wide one.
    """
    doc.write_text(_MULTI_TABLE, encoding="utf-8")
    result = _run(doc, mode="classify", extra=["--table", "2"])
    That(result.returncode).equals(0, f"a valid table index was refused: {result.stderr!r}")
    Having(result.stdout).contains(
        "table 2",
        (
            "the scoped read did not name the table it was confined to; stdout was "
            f"{result.stdout!r}"
        ),
    )
    Having(result.stdout).lacks(
        "ALL ",
        (
            "the scoped read still announced a whole-document walk, so the disclosure does not "
            "track "
            f"what was actually read; stdout was {result.stdout!r}"
        ),
    )


# ⚑⚑⚑ THE FIVE MODES A MUTATION SWEEP FOUND UNEXERCISED AT THE CLI. Measured 2026-09-12 by
# replacing each def-site's body with `raise` and re-running the suite: 45 sites across mdstruct,
# 10 survivors, ALL of them here — these five modes and their adapters. Their LIBRARY functions
# are covered (all 8 sites in `tables.py`, all 3 in `verify.py`, all 4 in `spans.py` died), so the
# gap is precisely the ADAPTER: the mode is registered, documented in the banner, and checked by
# the contract gate for flag agreement, and no test ever ran it as a program.
# ⚑⚑ A READER OF 122 PASSING TESTS HAD NO WAY TO SEE THAT. This is the return the operator ruled
# for when they said BOTH, arriving on the mutation layer's first run.
_SWEEP_UNCOVERED = ("tables", "labels", "roundtrip", "fixpoint", "narrowest")


@pytest.mark.parametrize("mode", _SWEEP_UNCOVERED)
def test_a_registered_mode_answers_when_run_as_a_program(doc: Path, mode: str) -> None:
    """⚑⚑⚑ EVERY REGISTERED MODE MUST ANSWER, and five did not until a mutation sweep said so.

    Replacing any of these five bodies with `raise` changed NO test verdict. The library beneath
    each is well covered — every def-site in `tables.py`, `verify.py` and `spans.py` died under
    the same operator — so what was missing is the path from argv to that library: the mode
    dispatches, reads its flags, formats its answer and prints a denominator, and nothing checked
    that any of that happens.

    ⚑⚑ THE ASSERTION IS *IT ANSWERED*, NOT *IT ANSWERED THIS*. A mode's content is its own arms'
    subject; this one pins that the adapter exists and runs, which is the property the sweep found
    absent. Asserting content here would duplicate five suites and couple this arm to five
    formats.

    ⚑ AND IT REQUIRES A DENOMINATOR, because this tool's own rule is that every mode prints one.
    A mode that exits 0 with empty stdout would satisfy a bare returncode check while telling a
    caller nothing — the absence-versus-unavailable defect at the output boundary.
    """
    doc.write_text(_FIXTURE, encoding="utf-8")
    result = _run(doc, mode=mode)
    That(result.returncode).equals(
        0,
        (
            f"`{mode}` refused a well-formed document: rc={result.returncode}, "
            f"stderr={result.stderr!r}"
        ),
    )
    needed(
        result.stdout.strip(),
        (
            f"`{mode}` exited 0 and printed NOTHING — a mode that answers silently is "
            f"indistinguishable from one that did not run"
        ),
    )
    Having(result.stdout).contains(
        str(doc),
        (
            f"`{mode}` printed no denominator naming the document it read; this tool's rule is "
            "that "
            f"every mode prints one. stdout was {result.stdout!r}"
        ),
    )


_WIDE = "x" * 130


def test_lint_reads_every_path_it_is_given_and_attributes_findings_to_each(
    doc: Path,
) -> None:
    """⚑⚑ `lint` OVER A PATH POPULATION — W8, 2026-09-20.

    The corpus-wide question *how many files carry MD056* was unmeasurable: handed ninety paths,
    `lint` read the first and stopped, and a grep over its output returned 0 with a FAILED
    positive control. This arm hands it two documents with DIFFERENT findings and asserts each
    finding is reported under its own file — attribution, not just a count, because a mode that
    read both and printed everything under the first path would count right and name wrong.

    ⚑ POSITIVE CONTROL: the first document alone must produce its finding, so the second's
    presence in the output is evidence the loop reached it and not evidence the arm is vacuous.
    """
    first = doc
    first.write_text("# A\n\n" + _WIDE + "\n", encoding="utf-8")
    second = doc.parent / "second.md"
    second.write_text("# B\n\n<div>\n", encoding="utf-8")
    alone = _run(first, mode="lint")
    Having(alone.stdout).contains(
        "MD013", f"control: first file alone reports no MD013: {alone.stdout!r}"
    )
    result = _run(first, mode="lint", extra=[str(second)])
    That(result.returncode).equals(1, f"rc={result.returncode}, stderr={result.stderr!r}")
    lines = result.stdout.splitlines()

    def _at(needle: str) -> int:
        hits = [i for i, ln in enumerate(lines) if needle in ln]
        hits = needed(hits, f"{needle!r} never appears in lint's output: {result.stdout!r}")
        return hits[0]

    first_denominator = _at(str(first))
    second_denominator = _at(str(second))
    holds(first_denominator < second_denominator, "files reported out of the order given")
    # ⚑ ATTRIBUTION: MD013 (the wide line) precedes the first file's denominator; MD033 (the
    # inline HTML) sits between the two denominators — under the second file, not the first.
    md013_at = _at("MD013")
    md033_at = _at("MD033")
    holds(md013_at < first_denominator, "the first file's finding is not under the first file")
    holds(
        first_denominator < md033_at < second_denominator,
        ("the second file's finding is not under the second file"),
    )
    Having("\n".join(lines[first_denominator + 1 :])).lacks(
        "MD013", ("the first file's finding was repeated under the second")
    )


# ⚑⚑⚑ ARGPARSE PARITY — OPERATOR RULING 2026-09-20 (W9): migrate to argparse, parity FIRST.
# `cli.argparse_parser(mode)` exists beside the hand-rolled parser with no caller. The three arms
# below are why it may replace it: the arity table it is built from must match how the module
# actually reads each flag, and both parsers must accept, refuse and slot operands identically.
# ⚑ Reusing this module's AST readers rather than writing a second set: `_dict_literal` already
# reads `_MODE_OPTS` from source, and two readers of one table would be the re-derivation the
# repository's census discipline exists to catch.

_VALUE = "value"
_SWITCH = "switch"


def _is_flag_read(node: ast.AST) -> str | None:
    """Return the flag a `_flag(argv, "--x")` or `_flag_all(argv, "--x")` call reads, or None.

    Returns:
        the flag literal, or None when `node` is not that call shape.

    """
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
        return None
    if node.func.id not in {"_flag", "_flag_all"} or len(node.args) != _MIN_FLAG_ARGS:
        return None
    lit = node.args[1]
    return lit.value if isinstance(lit, ast.Constant) and isinstance(lit.value, str) else None


def _is_switch_read(node: ast.AST) -> str | None:
    """Return the flag a `"--x" in argv` test reads, or None.

    Returns:
        the flag literal, or None when `node` is not that comparison shape.

    """
    if not isinstance(node, ast.Compare) or len(node.ops) != 1:
        return None
    if not isinstance(node.ops[0], ast.In) or not isinstance(node.left, ast.Constant):
        return None
    rhs = node.comparators[0]
    if not isinstance(rhs, ast.Name) or rhs.id != "argv":
        return None
    lit = node.left.value
    return lit if isinstance(lit, str) and lit.startswith("-") else None


_MIN_FLAG_ARGS = 2


def _arity_from_call_sites(tree: ast.Module) -> dict[str, str]:
    """Derive each flag's arity from how `cli.py` reads it.

    Returns:
        flag → `_VALUE` (read by `_flag`) or `_SWITCH` (read by `in argv`). A flag read both
        ways is a defect in the module and is asserted against here rather than resolved.

    """
    found: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if (flag := _is_flag_read(node)) is not None:
            found.setdefault(flag, set()).add(_VALUE)
        if (flag := _is_switch_read(node)) is not None:
            found.setdefault(flag, set()).add(_SWITCH)
    # ⚑ POSITIVE CONTROL IN THE SAME FUNCTION AS THE NEGATIVE: the hooks vacuity floor refused
    # this helper for asserting `not both` with nothing truthy beside it — a walk that matched
    # no read at all would have passed. It was right.
    found = needed(found, "the walk found no flag read in cli.py — nothing below is measured")
    both = sorted(k for k, v in found.items() if len(v) > 1)
    holds(not both, f"read BOTH as value and as switch in cli.py: {both}")
    return {k: next(iter(v)) for k, v in found.items()}


def _stated_arity(tree: ast.Module, consts: dict[str, str]) -> dict[str, str]:
    """Read `_OPT_ARITY` from source.

    Returns:
        flag → `_VALUE`/`_SWITCH`; empty when the table is absent, which the caller REFUSES.

    """
    out: dict[str, str] = {}
    for flag, raw in _dict_literal(tree, "_OPT_ARITY", consts).items():
        node = instance(raw, ast.Constant, f"_OPT_ARITY[{flag!r}] is not a literal")
        holds(isinstance(node.value, bool), f"_OPT_ARITY[{flag!r}] is not a bool")
        out[flag] = _VALUE if node.value else _SWITCH
    return out


def test_every_flag_has_a_stated_arity_that_matches_how_it_is_read() -> None:
    """⚑⚑ `_OPT_ARITY` IS A RESTATED POPULATION, GATED IN BOTH DIRECTIONS AGAINST THE SOURCE.

    Membership: every flag in `_MODE_OPTS | _GLOBAL_OPTS` has a stated arity and nothing else
    does. Value: the stated arity equals the call-site reading. `-h`/`--help` are declared and
    never read by name (the usage arm is arity-based), so they are exempt from the read check
    and from nothing else.

    ⚑ POSITIVE CONTROLS: the derivation must find at least one flag of each arity, or a walker
    matching nothing would pass by vacuity.
    """
    tree = ast.parse(_CLI_SOURCE.read_text(encoding="utf-8"))
    consts = _string_constants(tree)
    declared: set[str] = set()
    for node in _dict_literal(tree, "_MODE_OPTS", consts).values():
        declared |= {lit for lit in _string_literals(node) if lit.startswith("-")}
    declared = needed(
        declared, "no _MODE_OPTS flags read from source — the reader failed, not the module"
    )
    globals_ = {"-h", "--help"}
    stated = _stated_arity(tree, consts)
    stated = needed(stated, "no _OPT_ARITY read from source — the reader failed, not the module")
    That((declared | globals_) - set(stated)).equals(
        set(), (f"declared but arity unstated: {sorted((declared | globals_) - set(stated))}")
    )
    That(set(stated) - (declared | globals_)).equals(
        set(), (f"arity stated for undeclared: {sorted(set(stated) - (declared | globals_))}")
    )
    derived = _arity_from_call_sites(tree)
    Having(derived.values()).contains(
        _VALUE, "walker found no `_flag(argv, …)` read — control failed"
    )
    Having(derived.values()).contains(_SWITCH, "walker found no `X in argv` read — control failed")
    disagreements = {
        f: (stated[f], r) for f, r in derived.items() if f in stated and stated[f] != r
    }
    holds(not disagreements, f"_OPT_ARITY (stated, read): {disagreements}")
    unread = sorted(set(stated) - set(derived) - globals_)
    holds(not unread, f"stated in _OPT_ARITY but never read by cli.py: {unread}")


def _old_parser(mode: str, rest: list[str]) -> tuple[bool, str | None]:
    """Take the hand-rolled parser's verdict through `main()`, its only public surface.

    Returns:
        `(accepted, path)`: accepted is False on a usage or unknown-flag refusal; path is the
        token `main` tried to open (it names it in `no such file: X`), or None when refused.

    """
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        rc = _cli_module.main(["mdstruct", mode, *rest])
    text = err.getvalue()
    if rc == 0 or "no such file: " not in text:
        return False, None
    return True, text.split("no such file: ", 1)[1].strip()


def _new_parser(mode: str, rest: list[str]) -> tuple[bool, str | None]:
    """Take the argparse parser's verdict, applying the same slotting rule `main` does.

    Returns:
        `(accepted, path)`: the operand `main` would open — the second for operand-first modes,
        the first otherwise — or None when argparse refuses or the arity is short.

    """
    parser = _cli_module.argparse_parser(mode)
    # ⚑ `exit_on_error=False` makes a refusal an `ArgumentError`, not a `SystemExit` — the
    # library never exits the process from inside this tool. Catching only the exception the
    # parser is built to raise is what keeps an unexpected exit visible as a failure here.
    try:
        ns = parser.parse_args(rest)
    except argparse.ArgumentError:
        return False, None
    # ⚑ NARROWED AT THE EDGE: `Namespace` attributes are `Any`, and this suite's mypy refuses an
    # `Any` expression; asserting the shape here is the one place the untyped value is met.
    raw: object = getattr(ns, "operands", None)
    raw = instance(raw, list, f"argparse operands are {type(raw).__name__}, not a list")
    ops: list[str] = [str(o) for o in raw]
    slot = 1 if mode in {"grep", "replace-section", "append-section"} else 0
    if len(ops) <= slot:
        return False, None
    return True, ops[slot]


# ⚑ SHAPES, NOT MODES. Each row is (mode, argv-after-mode, note); `NOFILE` stands in for the
# path so `main` reports it back. The set is the surface W11 measured plus both `_flag`
# spellings plus the refusals `_unknown_opts` makes plus the value-before-file order that was a
# LIVE defect until the arity table existed (`lint --width 80 FILE` → `no such file: 80`).
_NOFILE = "/nonexistent/parity.md"
_SHAPES: list[tuple[str, list[str], str]] = [
    ("spans", [_NOFILE], "one operand"),
    ("grep", ["needle", _NOFILE], "two operands"),
    ("grep", ["-i", "needle", _NOFILE], "switch before operands"),
    ("grep", ["needle", _NOFILE, "-E"], "switch after operands"),
    ("grep", ["--", "-needle", _NOFILE], "dash-leading operand after --"),
    ("lint", [_NOFILE, "--width", "80"], "value flag after file, spaced"),
    ("lint", ["--width", "80", _NOFILE], "value flag BEFORE file, spaced"),
    ("lint", [_NOFILE, "--width=80"], "value flag, equals"),
    ("rows", [_NOFILE, "--col", "1", "--starts", "filed"], "two value flags"),
    ("replace-section", ["H", _NOFILE, "--body-file", "b.md", "--apply"], "value + switch"),
    ("replace-section", [_NOFILE, "--body-file", "b.md"], "dropped heading"),
    ("spans", [_NOFILE, "--width", "80"], "flag this mode does not take"),
    ("grep", ["needle", _NOFILE, "--nonsense"], "undeclared flag"),
    ("lint", [_NOFILE, "--wid", "80"], "abbreviation"),
]


@pytest.mark.parametrize(("mode", "rest", "note"), _SHAPES, ids=[s[2] for s in _SHAPES])
def test_both_parsers_agree_on_every_shape(mode: str, rest: list[str], note: str) -> None:
    """Accept/refuse AND the file slot must agree for every shape.

    ⚑⚑ THE ARM THAT FOUND A LIVE DEFECT while being written: the hand-rolled parser put a value
    flag's VALUE into the operands, harmless with the flag after the file and wrong with it before
    — `lint --width 80 FILE` opened `80`. `_split_args` now consumes values per `_OPT_ARITY`.
    """
    old_ok, old_path = _old_parser(mode, rest)
    new_ok, new_path = _new_parser(mode, rest)
    That(old_ok).equals(
        new_ok,
        (f"{note}: old={'accept' if old_ok else 'refuse'} new={'accept' if new_ok else 'refuse'}"),
    )
    That(old_path).equals(
        new_path, f"{note}: file slot differs — old={old_path!r} new={new_path!r}"
    )
