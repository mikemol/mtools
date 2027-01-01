# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the dependency map (mtools:W1251, W1252): seven edge kinds read from the tree.

⚑ THE CONTROLS ARE WHAT MUST NOT BECOME AN EDGE: a standard-library import, a path-like word in a
docstring, prose that merely contains `.md`, a name in code that is not a comment or string, a
call whose argv is a variable, a tool name in a docstring or a shell comment, and a wrapper's own
name. Each is planted beside the edge it must not be confused with.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.corpus import depmap

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

_REFUSALS = 3
_MODULE = '''\
"""Reads `docs/guide.md` and speaks of nemik."""

import os
import rdflib
from mikemol.pathsforward import cli


def run(argv):
    import dateutil

    subprocess.run(["/usr/bin/git", "status"])
    subprocess.run(argv)
    subprocess.run(["-C", "repo", "status"])
    shutil.which("opa")
    return "x/paths-forward.json", "hello.md world", os, cli, rdflib, dateutil
'''
_TOOLS = '"""Calls mikemol-skipped."""\nX = "mikemol-fence"\n'
_WRAPPER = "#!/usr/bin/env bash\n# nemik-comment-only\nexec nemik-check mikemol-hook-w\n"
_SETTINGS = (
    '{"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": '
    '[{"command": "A=1 mikemol-hook-x nemik-check"}]}], '
    '"SessionStart": [{"hooks": [{"command": "mikemol-hook-s"}]}]}}'
)


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "fleet"
    (root / "pkg" / "src").mkdir(parents=True)
    (root / "pkg" / "tests").mkdir()
    (root / "pkg" / "bin").mkdir()
    (root / ".claude").mkdir()
    (root / "pkg" / "pyproject.toml").write_text("", encoding="utf-8")
    (root / "pkg" / "src" / "a.py").write_text(_MODULE, encoding="utf-8")
    (root / "pkg" / "src" / "b.py").write_text(_TOOLS, encoding="utf-8")
    (root / "pkg" / "tests" / "test_a.py").write_text("import pytest\n", encoding="utf-8")
    (root / "pkg" / "bin" / "mikemol-hook-w").write_text(_WRAPPER, encoding="utf-8")
    (root / ".claude" / "settings.json").write_text(_SETTINGS, encoding="utf-8")
    (root / "loose.py").write_text("# nemik in a comment\nnemik = 1\n", encoding="utf-8")
    return root


def _rows(edges: list[depmap.Edge]) -> set[tuple[str, str, str, bool]]:
    return {(e.kind, e.source, e.target, e.deferred) for e in edges}


def test_owner_names_the_distribution_and_leaves_other_names_whole() -> None:
    """The shared namespace collapses to `mikemol.<dist>`; anything else to its top-level name."""
    That(depmap.owner("mikemol.pathsforward.cli")).equals("mikemol.pathsforward")
    That(depmap.owner("mikemol.pathsforward")).equals("mikemol.pathsforward")
    That(depmap.owner("mikemol")).equals("mikemol")
    That(depmap.owner("rdflib.graph")).equals("rdflib")


def test_imports_are_split_into_module_level_and_deferred_and_drop_the_standard_library(
    tmp_path: Path,
) -> None:
    """`os` is dropped; `dateutil` is inside a function, so deferred; the rest are eager."""
    got = _rows(depmap.derive([_repo(tmp_path)]))
    src = "fleet/pkg"
    Having(got).contains(("import", src, "mikemol.pathsforward", False))
    Having(got).contains(("import", src, "rdflib", False))
    Having(got).contains(("import", src, "dateutil", True))
    holds(not any(row[2] == "os" for row in got))
    Having(got).contains(("import", f"{src}:tests", "pytest", False))


def test_a_file_directly_under_the_repo_is_labelled_by_the_repo_alone(tmp_path: Path) -> None:
    """`loose.py` is in no dist, so its source is `fleet`, and a tests directory adds `:tests`."""
    sources = {e.source for e in depmap.derive([_repo(tmp_path)], "nemik")}
    Having(sources).contains("fleet")
    Having(sources).contains("fleet/pkg")
    Having(sources).contains("fleet/pkg:tests")


def test_a_literal_argv_names_its_executable_and_a_variable_argv_names_nothing(
    tmp_path: Path,
) -> None:
    """`git` comes from the literal list by basename and `opa` from `which`; `argv` is blind."""
    got = {(e.kind, e.target) for e in depmap.derive([_repo(tmp_path)]) if e.kind == "subprocess"}
    That(got).equals({("subprocess", "git"), ("subprocess", "opa")})


def test_a_path_constant_is_an_edge_and_a_docstring_or_prose_is_not(tmp_path: Path) -> None:
    """`paths-forward.json` is named by a constant; the docstring's guide.md and prose are not."""
    paths = {e.target for e in depmap.derive([_repo(tmp_path)]) if e.kind == "path"}
    That(paths).equals({"x/paths-forward.json"})


def test_a_tool_constant_is_an_edge_and_the_same_name_in_a_docstring_is_not(
    tmp_path: Path,
) -> None:
    """`mikemol-fence` is a string constant in b.py; `mikemol-skipped` is its docstring."""
    tools = {e.target for e in depmap.derive([_repo(tmp_path)]) if e.kind == "tool"}
    That(tools).equals({"mikemol-fence"})


def test_a_hook_command_is_read_with_its_event_and_matcher(tmp_path: Path) -> None:
    """Both names in the Bash command belong to `PreToolUse[Bash]`; the other has no matcher."""
    got = {(e.source, e.target) for e in depmap.derive([_repo(tmp_path)]) if e.kind == "hook"}
    That(got).equals(
        {
            ("fleet:PreToolUse[Bash]", "mikemol-hook-x"),
            ("fleet:PreToolUse[Bash]", "nemik-check"),
            ("fleet:SessionStart", "mikemol-hook-s"),
        }
    )


def test_settings_that_are_absent_or_not_json_name_no_hook(tmp_path: Path) -> None:
    """The control for the hook reader: no file, and a file that is not JSON, give no edge."""
    bare = tmp_path / "bare"
    bare.mkdir()
    That(depmap.hook_edges(bare)).equals([])
    (bare / ".claude").mkdir()
    (bare / ".claude" / "settings.json").write_text("{not json", encoding="utf-8")
    That(depmap.hook_edges(bare)).equals([])


def test_a_shell_wrapper_names_what_it_runs_and_not_a_comment_or_itself(tmp_path: Path) -> None:
    """`nemik-check` is run on line 3; the comment's name and the wrapper's own name are not."""
    got = {
        (e.source, e.file, e.line, e.target)
        for e in depmap.derive([_repo(tmp_path)])
        if e.kind == "shell"
    }
    That(got).equals({("fleet/pkg", "pkg/bin/mikemol-hook-w", 3, "nemik-check")})


def test_a_mention_is_a_comment_or_string_token_and_not_a_name_in_code(tmp_path: Path) -> None:
    """The docstring and the comment name nemik; the variable `nemik = 1` is not a mention."""
    root = _repo(tmp_path)
    edges = depmap.derive([root], "NEMIK")
    hits = {(e.source, e.file, e.line) for e in edges if e.kind == "mention"}
    That(hits).equals({("fleet/pkg", "pkg/src/a.py", 1), ("fleet", "loose.py", 1)})
    That({e.target for e in edges if e.kind == "mention"}).equals({"nemik"})
    holds(not any(e.kind == "mention" for e in depmap.derive([root])))


def test_aggregate_counts_each_edge_and_marks_a_purely_deferred_import() -> None:
    """Two occurrences count two; an import seen only inside a definition ends in `deferred`."""
    edges = [
        depmap.Edge("path", "r", "a.py", 1, "q.json"),
        depmap.Edge("path", "r", "a.py", 2, "q.json"),
        depmap.Edge("import", "r", "a.py", 0, "lazy", deferred=True),
        depmap.Edge("import", "r", "a.py", 0, "both", deferred=True),
        depmap.Edge("import", "r", "b.py", 0, "both"),
    ]
    That(depmap.aggregate(edges)).equals(
        ["2\timport\tr\tboth", "1\timport\tr\tlazy\tdeferred", "2\tpath\tr\tq.json"]
    )


def test_occurrences_carry_file_line_and_the_deferred_mark() -> None:
    """One row per occurrence, `file:line`, with `deferred` only on a deferred edge."""
    edges = [
        depmap.Edge("subprocess", "r", "a.py", 7, "git"),
        depmap.Edge("import", "r", "a.py", 0, "lazy", deferred=True),
    ]
    That(depmap.occurrences(edges)).equals(
        ["subprocess\tr\ta.py:7\tgit", "import\tr\ta.py:0\tlazy\tdeferred"]
    )


def test_main_prints_the_blind_spot_first_and_the_aggregate_by_default(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The first lines say what the reader cannot see; `--rows` switches to per-occurrence rows."""
    root = str(_repo(tmp_path))
    That(depmap.main([root])).equals(0)
    aggregated = capsys.readouterr().out
    needed(aggregated.startswith("# cannot see:"))
    Having(aggregated).contains("1\tsubprocess\tfleet/pkg\tgit\n")
    That(depmap.main(["--rows", root])).equals(0)
    rows = capsys.readouterr().out
    Having(rows).contains("subprocess\tfleet/pkg\tpkg/src/a.py:11\tgit\n")
    That(depmap.main(["--mention", "nemik", root])).equals(0)
    Having(capsys.readouterr().out).contains("mention\tfleet")


def test_main_refuses_a_missing_root_a_dangling_mention_and_a_non_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Each usage error exits 2 and prints the usage line, and prints no map."""
    nothing = str(tmp_path / "absent")
    That(depmap.main([])).equals(depmap.EXIT_USAGE)
    That(depmap.main(["--mention"])).equals(depmap.EXIT_USAGE)
    That(depmap.main([nothing])).equals(depmap.EXIT_USAGE)
    captured = capsys.readouterr()
    That(captured.err.count("usage:")).equals(_REFUSALS)
    holds(not captured.out)
