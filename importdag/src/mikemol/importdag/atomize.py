# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Propose atomization cards for a dist from its measured import graph, without writing (W2318).

A dist's median change reruns most of its tests when its sources are coarse: one module that most
tests import, directly or through a chain, is a module every edit of which reruns them all. The
operator's order (2026-11-06, W1888) is to atomize those dists before per-site mutation targets
land, so the long gate stops paying for coarse inputs. This reads the committed `graph.json` and
prints, for each module whose reverse cone holds at least `floor` percent of the dist's tests, one
card: split that source. The rerun percentage per dist (the median over modules) is the measure
W2319 will export.

⚑ SPLIT THE SOURCE, NEVER COLLAPSE TARGETS: a card names a module to divide along its importers'
needs. Nothing here edits a file or mints a card; the output is a plan a person or a later tool
turns into `--add` calls.
⚑ GENERATED, NOT HAND-WRITTEN: the rerun count is `cost.affected`, the reverse cone over the
graph's imports and declared reads. Two cases rerun every test and are counted so: a module in the
cone of a `support` file (every test loads it), and a module no test reaches (the gate's selector
then runs the whole test directory). Only Python modules get rows.
⚑ WHOLE PERCENTS, NO FLOATS: the share is an integer, so a floor compares exactly.
"""

import argparse
import json
import statistics
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO, cast

from mikemol.importdag import cost

DEFAULT_FLOOR = 50
PERCENT = 100
UNREADABLE = 2
USAGE = 2
METRIC = "median_rerun_percent"
OWNER = "mtools"
DESCRIBES = (
    "the median share of a dist's tests that a change to one of its modules reruns; "
    "computed when the dist's graph is regenerated, so it is idle between regenerations"
)


@dataclass(frozen=True, slots=True)
class Row:
    """One module and how many of the dist's tests a change to it reruns."""

    module: str
    reruns: int
    total: int
    untested: bool = False

    @property
    def percent(self) -> int:
        """The whole-number share of the dist's tests this module reruns (0 with no tests)."""
        return self.reruns * PERCENT // self.total if self.total else 0


def _names(doc: Mapping[str, object], key: str) -> list[str]:
    got = doc.get(key)
    return sorted(cast("dict[str, object]", got)) if isinstance(got, dict) else []


def _coarsest_first(row: Row) -> tuple[int, str]:
    return (-row.reruns, row.module)


def rows(doc: Mapping[str, object]) -> list[Row]:
    """Measure every module of the graph.

    Returns:
        one row per module, the most-rerunning first, ties by path.

    """
    total = len(_names(doc, "tests"))
    loaded_by_all: dict[str, object] = {
        "modules": doc.get("modules"),
        "tests": doc.get("support"),
    }
    measured: list[Row] = []
    for name in _names(doc, "modules"):
        reached = len(cost.affected(doc, [name]))
        everywhere = bool(cost.affected(loaded_by_all, [name]))
        untested = not reached and not everywhere
        reruns = total if everywhere or untested else reached
        measured.append(Row(name, reruns, total, untested))
    return sorted(measured, key=_coarsest_first)


def median_percent(measured: Sequence[Row]) -> int:
    """Take the dist's rerun share: the median percentage of tests a module change reruns.

    Returns:
        the median rounded down, or 0 for a dist with no modules.

    """
    return int(statistics.median(row.percent for row in measured)) if measured else 0


def metric_row(dist: str, percent: int, companion: str = "") -> str:
    """Write the dist's rerun share as one `mikemol-otlp metrics` line (W2319).

    ⚑ ONE SELF-DESCRIBING INSTRUMENT: the unit and the description ride in the row, the dist is an
    attribute and not part of the name, and the owner is named. A row is event-driven only when a
    companion series is given, because the registry refuses an event-driven row without one.

    Returns:
        the JSON object, sorted by key, without a newline.

    """
    row: dict[str, object] = {
        "name": METRIC,
        "value": percent,
        "fields": {"dist": dist},
        "unit": "percent",
        "owner": OWNER,
        "description": DESCRIBES,
    }
    if companion:
        row.update(freshness_class="event_driven", freshness_companion=companion)
    return json.dumps(row, sort_keys=True)


def _title(row: Row) -> str:
    if row.untested:
        return f"Test {row.module}: no test reaches it, so a change reruns all {row.total} tests"
    return (
        f"Split {row.module}: a change reruns {row.reruns} of {row.total} tests "
        f"({row.percent}%); divide it along its importers' needs"
    )


def cards(measured: Sequence[Row], floor: int = DEFAULT_FLOOR) -> list[str]:
    """Write one atomization card title per coarse module.

    Returns:
        the titles, the coarsest first; a module is coarse when its percent is at least `floor`.

    """
    return [_title(row) for row in measured if row.percent >= floor]


def report(doc: Mapping[str, object], floor: int, out: TextIO) -> int:
    """Print the dist's rerun share and its proposed cards.

    Returns:
        the number of cards proposed.

    """
    measured = rows(doc)
    proposed = cards(measured, floor)
    head = f"rerun share (median over {len(measured)} modules): {median_percent(measured)}%\n"
    out.writelines([head, *(f"card: {title}\n" for title in proposed)])
    return len(proposed)


def _is_graph(doc: object) -> bool:
    if not isinstance(doc, dict):
        return False
    named = cast("dict[str, object]", doc)
    return all(isinstance(named.get(key), dict) for key in ("modules", "tests"))


def _given(opts: dict[str, object], key: str) -> str | None:
    value = opts[key]
    return None if value is None else str(value)


def _refusal(opts: dict[str, object]) -> str | None:
    """Say why the options cannot be combined (W3640).

    ⚑ AN EMPTY VALUE IS A VALUE, NOT AN ABSENT OPTION: `--emit ""` once printed the plan, so a
    typo read as the question not asked. `--floor` shapes the plan and `--emit` prints no plan,
    so the pair is refused rather than the floor ignored.

    Returns:
        the reason, or None when the options may be used together.

    """
    emit, companion = _given(opts, "emit"), _given(opts, "companion")
    if "" in {emit, companion}:
        return "--emit and --companion each need a value"
    if companion is not None and emit is None:
        return "--companion needs --emit"
    if emit is not None and opts["floor"] is not None:
        return "--floor does not apply to --emit"
    return None


def main(argv: list[str] | None = None) -> int:
    """Print the atomization plan for one dist's graph file; write nothing.

    Returns:
        0 on success; 2 when the options cannot be combined or the file cannot be read as JSON
        or is not a graph.

    """
    parser = argparse.ArgumentParser(prog="mikemol-atomize", description=__doc__)
    parser.add_argument("graph")
    parser.add_argument("--floor", type=int, help=f"percent of tests (default {DEFAULT_FLOOR})")
    parser.add_argument("--emit", metavar="DIST", help="print the DIST row for the metrics store")
    parser.add_argument("--companion", metavar="SERIES", help="--emit: the vouching series")
    opts: dict[str, object] = vars(parser.parse_args(sys.argv[1:] if argv is None else argv))
    why = _refusal(opts)
    if why is not None:
        sys.stderr.write(f"mikemol-atomize: {why}\n")
        return USAGE
    path = Path(str(opts["graph"]))
    try:
        doc = cast("dict[str, object]", json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as err:
        sys.stderr.write(f"mikemol-atomize: cannot read {path}: {err}\n")
        return UNREADABLE
    if not _is_graph(doc):
        sys.stderr.write(f"mikemol-atomize: {path} is not a graph: no modules and tests maps\n")
        return UNREADABLE
    emit = _given(opts, "emit")
    if emit is not None:
        row = metric_row(emit, median_percent(rows(doc)), _given(opts, "companion") or "")
        sys.stdout.write(row + "\n")
        return 0
    floor = DEFAULT_FLOOR if opts["floor"] is None else int(str(opts["floor"]))
    report(doc, floor, sys.stdout)
    return 0
