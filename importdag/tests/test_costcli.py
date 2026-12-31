# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The landing-cost command joins the graph's cone with luthen's series, and names what it lacks.

⚑ THE CONTROLS: a test with no measurement is listed and adds nothing, a manifest path the graph
does not name makes the count a floor and is said, a store that answers nothing prices nothing
instead of inventing, and an unreadable graph is exit 2.
"""

import io
import json
import sys
from itertools import starmap
from pathlib import Path

from mikemol.expect import Having, That, holds, needed

from mikemol.importdag import costcli

_USAGE = 2
_GRAPH: dict[str, object] = {
    "modules": {"src/x.py": {"imports": []}},
    "tests": {
        "tests/test_x.py": {"imports": ["src/x.py"], "reads": []},
        "tests/test_y.py": {"imports": ["src/x.py"], "reads": []},
    },
}
_STORE: dict[str, dict[str, str]] = {
    costcli.MEDIAN.format(repo="r"): {"//d:test_x": "2.5"},
    costcli.P90.format(repo="r"): {"//d:test_x": "4.0"},
    costcli.SAMPLES.format(repo="r"): {"//d:test_x": "7"},
}


def _row(target: str, value: str) -> str:
    metric: dict[str, str] = {"repo": "r", "target": target}
    row: dict[str, object] = {"metric": metric, "value": [1, value]}
    return json.dumps(row) + "\n"


def _query(promql: str) -> str:
    return "".join(starmap(_row, _STORE.get(promql, {}).items()))


def _silent(_promql: str) -> str:
    return ""


def test_the_report_prices_the_measured_and_names_the_unmeasured() -> None:
    """test_x is measured (2.5 s, 4.0 s, 7 samples); test_y is not and is listed."""
    lines = costcli.report(_GRAPH, ["src/x.py"], "r", _query)
    That(lines[0]).equals("tests rerun: 2")
    Having(lines[1]).contains("median 2.5 s, p90 4.0 s over 1 measured")
    Having(lines[1]).contains("fewest samples 7")
    That(lines[2]).equals("unmeasured (1): tests/test_y.py")


def test_a_store_that_answers_nothing_prices_nothing_and_lists_every_test() -> None:
    """No series means every test is unmeasured and the sums are 0, not an invented average."""
    lines = costcli.report(_GRAPH, ["src/x.py", "src/nowhere.py"], "r", _silent)
    That(lines[0]).equals("tests rerun: 2")
    That(lines[1]).equals("not in the graph (the count is a floor): src/nowhere.py")
    Having(lines[2]).contains("median 0.0 s, p90 0.0 s over 0 measured")
    Having(lines[2]).contains("fewest samples none")
    Having(lines[3]).contains("unmeasured (2)")


def test_the_command_reads_the_dists_graph_and_strips_the_dist_prefix(tmp_path: Path) -> None:
    """`--dist d` reads <root>/d/graph.json and a manifest path `d/src/x.py` names `src/x.py`."""
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "graph.json").write_text(json.dumps(_GRAPH), encoding="utf-8")
    out = io.StringIO()
    argv = ["--dist", "d", "--repo", "r", "--root", str(tmp_path), "d/src/x.py", "other/z.py"]
    That(costcli.main(argv, out, _query)).equals(0)
    needed(out.getvalue().startswith("tests rerun: 2\n"))


def test_an_unreadable_graph_is_a_usage_failure_that_prints_nothing(tmp_path: Path) -> None:
    """No graph.json is exit 2 and nothing on stdout."""
    out = io.StringIO()
    argv = ["--dist", "d", "--repo", "r", "--root", str(tmp_path), "d/src/x.py"]
    That(costcli.main(argv, out, _silent)).equals(_USAGE)
    holds(not out.getvalue())


def _program(path: Path, body: str) -> str:
    path.write_text(f"#!{sys.executable}\nimport sys\n{body}", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


def test_a_query_returns_the_programs_answer_only_when_it_succeeds(tmp_path: Path) -> None:
    """The query runs `<program> query-metrics PROMQL`: its output on exit 0, nothing otherwise.

    A failing exit and a program that cannot be run both answer empty, so the report names the
    tests unmeasured instead of pricing from a broken store.
    """
    answers = _program(tmp_path / "answers", "print(' '.join(sys.argv[1:]))\n")
    That(costcli.run_query(answers)("up")).equals("query-metrics up\n")
    fails = _program(tmp_path / "fails", "print('partial')\nsys.exit(3)\n")
    holds(not costcli.run_query(fails)("up"))
    holds(not costcli.run_query(str(tmp_path / "absent"))("up"))
