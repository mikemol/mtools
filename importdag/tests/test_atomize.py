# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The atomization plan names coarse modules from the graph and writes nothing (W2318)."""

import io
import json
from pathlib import Path
from typing import cast

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.importdag import atomize

CORE_RERUNS = 3
MID_RERUNS = 2
TESTS = 4
CORE_PERCENT = 75
MEDIAN = 50
COARSE_MODULES = 2
DOC: dict[str, object] = {
    "modules": {
        "src/core.py": {"imports": []},
        "src/mid.py": {"imports": ["src/core.py"]},
        "src/leaf.py": {"imports": []},
    },
    "tests": {
        "tests/test_a.py": {"imports": ["src/mid.py"]},
        "tests/test_b.py": {"imports": ["src/core.py"]},
        "tests/test_c.py": {"imports": ["src/leaf.py"]},
        "tests/test_d.py": {"imports": ["src/mid.py"]},
    },
}


def test_rows_count_each_modules_reverse_cone_coarsest_first() -> None:
    """Core is reached by a, b and d through mid; leaf by c alone."""
    measured = atomize.rows(DOC)
    That([(r.module, r.reruns, r.total) for r in measured]).equals(
        [
            ("src/core.py", CORE_RERUNS, TESTS),
            ("src/mid.py", MID_RERUNS, TESTS),
            ("src/leaf.py", 1, TESTS),
        ]
    )
    That(measured[0].percent).equals(CORE_PERCENT)


def test_cards_name_only_modules_at_or_above_the_floor() -> None:
    """The default floor of one half keeps core and mid, and leaves leaf."""
    titles = atomize.cards(atomize.rows(DOC))
    That(len(titles)).equals(COARSE_MODULES)
    needed(titles[0].startswith("Split src/core.py: a change reruns 3 of 4 tests (75%)"))
    needed(all("leaf" not in title for title in titles))


def test_the_median_percent_and_an_empty_graph() -> None:
    """The median of 75, 50 and 25 percent is 50; no modules reads 0."""
    That(atomize.median_percent(atomize.rows(DOC))).equals(MEDIAN)
    That(atomize.median_percent(atomize.rows({}))).equals(0)
    That(atomize.rows({})).equals([])


def test_report_prints_the_share_and_cards_and_writes_no_file(tmp_path: Path) -> None:
    """Through the command line: the plan is on stdout and the graph is untouched."""
    graph = tmp_path / "graph.json"
    graph.write_text(json.dumps(DOC), encoding="utf-8")
    before = graph.read_bytes()
    out = io.StringIO()
    That(atomize.report(DOC, MEDIAN, out)).equals(COARSE_MODULES)
    needed(out.getvalue().startswith("rerun share (median over 3 modules): 50%"))
    That(atomize.main([str(graph)])).equals(0)
    That(graph.read_bytes()).equals(before)
    That([p.name for p in tmp_path.iterdir()]).equals(["graph.json"])


def test_a_dist_with_no_tests_reads_zero_percent_and_never_divides_by_zero() -> None:
    """An empty test set is zero percent for every module, not a ZeroDivisionError."""
    That(atomize.Row("src/core.py", 0, 0).percent).equals(0)
    empty: dict[str, object] = {"modules": {"src/core.py": {"imports": []}}, "tests": {}}
    That(atomize.median_percent(atomize.rows(empty))).equals(0)
    That([row.percent for row in atomize.rows(empty)]).equals([0])


def test_an_unreadable_graph_is_refused_with_two(tmp_path: Path) -> None:
    """A missing file gives exit 2, not a traceback."""
    That(atomize.main([str(tmp_path / "nope.json")])).equals(atomize.UNREADABLE)


def test_a_module_every_test_loads_or_none_reaches_reruns_the_whole_dist() -> None:
    """A support file's import reaches every test; an unreached module runs the whole directory."""
    doc: dict[str, object] = {
        "modules": {
            "src/tied.py": {"imports": []},
            "src/under.py": {"imports": ["src/tied.py"]},
            "src/lonely.py": {"imports": []},
            "src/one.py": {"imports": []},
        },
        "support": {"tests/conftest.py": {"imports": ["src/under.py"]}},
        "tests": {
            "tests/test_a.py": {"imports": ["src/one.py"]},
            "tests/test_b.py": {"imports": []},
        },
    }
    measured = {row.module: (row.reruns, row.untested) for row in atomize.rows(doc)}
    That(measured).equals(
        {
            "src/tied.py": (2, False),
            "src/under.py": (2, False),
            "src/lonely.py": (2, True),
            "src/one.py": (1, False),
        }
    )
    titles = atomize.cards(atomize.rows(doc), atomize.PERCENT)
    Having(titles).contains(
        "Test src/lonely.py: no test reaches it, so a change reruns all 2 tests"
    )
    needed(any(title.startswith("Split src/tied.py: a change reruns 2 of 2") for title in titles))


def test_the_command_prints_the_plan_for_the_floor_it_is_given(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A floor of 75 leaves one card on stdout."""
    graph = tmp_path / "graph.json"
    graph.write_text(json.dumps(DOC), encoding="utf-8")
    That(atomize.main([str(graph), "--floor", str(CORE_PERCENT)])).equals(0)
    That(capsys.readouterr().out.splitlines()).equals(
        [
            "rerun share (median over 3 modules): 50%",
            (
                "card: Split src/core.py: a change reruns 3 of 4 tests (75%); "
                "divide it along its importers' needs"
            ),
        ]
    )


@pytest.mark.parametrize("body", ["{}", "[1]", '{"modules": {}, "tests": []}'])
def test_a_file_that_is_not_a_graph_is_refused_with_two(tmp_path: Path, body: str) -> None:
    """An empty object, a list and a list of tests are refused, not read as an empty plan."""
    graph = tmp_path / "graph.json"
    graph.write_text(body, encoding="utf-8")
    That(atomize.main([str(graph)])).equals(atomize.UNREADABLE)


def test_emit_prints_one_self_describing_row_for_the_dist_and_no_plan(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The row carries the median, the dist as an attribute, a unit and an owner; no card text."""
    graph = tmp_path / "graph.json"
    graph.write_text(json.dumps(DOC), encoding="utf-8")
    That(atomize.main([str(graph), "--emit", "demo"])).equals(0)
    lines = capsys.readouterr().out.splitlines()
    That(len(lines)).equals(1)
    row = cast("dict[str, object]", json.loads(lines[0]))
    That(row["name"]).equals(atomize.METRIC)
    That(row["value"]).equals(MEDIAN)
    That(row["fields"]).equals({"dist": "demo"})
    That((row["unit"], row["owner"])).equals(("percent", atomize.OWNER))
    That(row["description"]).equals(atomize.DESCRIBES)
    Having(row).lacks("freshness_class")


def test_a_companion_makes_the_row_event_driven_and_is_refused_without_emit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The companion names the vouching series; given alone it is a usage refusal, no output."""
    graph = tmp_path / "graph.json"
    graph.write_text(json.dumps(DOC), encoding="utf-8")
    That(atomize.main([str(graph), "--emit", "demo", "--companion", "a.b"])).equals(0)
    row = cast("dict[str, object]", json.loads(capsys.readouterr().out))
    That((row["freshness_class"], row["freshness_companion"])).equals(("event_driven", "a.b"))
    That(atomize.main([str(graph), "--companion", "a.b"])).equals(atomize.USAGE)
    holds(not capsys.readouterr().out)


@pytest.mark.parametrize(
    "args",
    [
        ["--emit", ""],
        ["--emit", "demo", "--companion", ""],
        ["--emit", "demo", "--floor", "50"],
    ],
)
def test_options_that_cannot_be_combined_are_a_usage_refusal_with_no_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], args: list[str]
) -> None:
    """An empty value is not an absent option, and a floor beside --emit is not ignored (W3640)."""
    graph = tmp_path / "graph.json"
    graph.write_text(json.dumps(DOC), encoding="utf-8")
    That(atomize.main([str(graph), *args])).equals(atomize.USAGE)
    seen = capsys.readouterr()
    holds(not seen.out)
    needed(seen.err.startswith("mikemol-atomize: "))


def test_without_a_floor_the_default_floor_chooses_the_cards(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No --floor keeps the half: core and mid are carded, leaf is not."""
    graph = tmp_path / "graph.json"
    graph.write_text(json.dumps(DOC), encoding="utf-8")
    That(atomize.main([str(graph)])).equals(0)
    That(len(capsys.readouterr().out.splitlines())).equals(1 + COARSE_MODULES)
