# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that the pre-commit's per-dist pytest imports its siblings from the tip tree (W4846).

The block is the real one: it is cut out of `.githooks/pre-commit` between its own markers and run
in bash over a toy tree, with the gate's `say` and `run_checked` stubbed and
`hooks/.venv/bin/python3` a wrapper around this interpreter. The B4 case is the witness: a consumer
imports a verb its sibling's OLD installed copy lacks, the tip's sibling has it, and the import
fails with the old copy first on the path and passes with the tip's sibling roots ahead of it, no
venv touched.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest
from mikemol.expect import Having, That, needed

from mikemol.hooks import runproc, siblingpath

pytestmark = pytest.mark.stages("//:.githooks/pre-commit")

_GATE = Path(__file__).parent.parent.parent / ".githooks" / "pre-commit"
_BEGIN = "# BEGIN sibling_pythonpath\n"
_END = "# END sibling_pythonpath\n"
_PROJECT = '[project]\nname = "mikemol-{name}"\n'
_SOURCES = '[tool.uv.sources]\nmikemol-{name} = {{ path = "../{name}" }}\n'
_VERB = "def verb() -> int:\n    return 1\n"
_OLD = "OLD = 1\n"
_USE = "from mikemol.sib.api import verb; print(verb())"


def _write(path: Path, text: str) -> None:
    """Write `text` to `path`, creating its directories."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _dist(root: Path, name: str, *needs: str) -> None:
    """Lay out a dist whose pyproject names each of `needs` as a path source."""
    sources = "".join(_SOURCES.format(name=need) for need in needs)
    table = f"\n{sources}" if sources else ""
    _write(root / name / "pyproject.toml", _PROJECT.format(name=name) + table)


def _tree(tmp_path: Path) -> Path:
    """Build a tree with a consumer, a sibling holding the new verb, and the sibling's old copy.

    Returns:
        the tree's root; the old installed copy sits beside it in `old`.

    """
    root = tmp_path / "tip"
    _dist(root, "consumer", "sib")
    _dist(root, "sib")
    _write(root / "sib" / "src" / "mikemol" / "sib" / "api.py", _VERB)
    _write(root / "consumer" / "src" / "mikemol" / "consumer" / "use.py", "")
    _write(tmp_path / "old" / "mikemol" / "sib" / "api.py", _OLD)
    return root


def _stage(tmp_path: Path) -> str:
    """Stage the `hooks` interpreter wrapper under `tmp_path` and cut the gate's real block.

    Returns:
        the text of the block between its own markers.

    """
    bin_dir = tmp_path / "tools" / "hooks" / ".venv" / "bin"
    own_src = Path(siblingpath.__file__).resolve().parents[2]
    _write(
        bin_dir / "python3",
        f'#!/bin/sh\nexec env PYTHONPATH="$PYTHONPATH:{own_src}" "{sys.executable}" "$@"\n',
    )
    (bin_dir / "python3").chmod(0o755)
    body = _GATE.read_text(encoding="utf-8")
    start = body.index(_BEGIN)
    return body[start : body.index(_END, start) + len(_END)]


def _real(name: str) -> str:
    """Cut the gate's own definition of shell function `name`, as it stands in the file.

    Returns:
        the function's text, from its name to its closing brace.

    """
    body = _GATE.read_text(encoding="utf-8")
    start = body.index(f"\n{name}() {{") + 1
    line = body[start : body.index("\n", start)]
    if line.rstrip().endswith("}"):
        return line
    return body[start : body.index("\n}\n", start) + len("\n}\n")]


def _refusal() -> str:
    """Cut the gate's own refusal before the suite, as it stands in the file.

    Returns:
        the `if [ "$fail" -ne 0 ]` block that ends the cheap checks.

    """
    body = _GATE.read_text(encoding="utf-8")
    start = body.index('if [ "$fail" -ne 0 ]; then\n  record_refusal pre-commit')
    return body[start : body.index("\nfi\n", start) + len("\nfi\n")]


def _run_real_gate(root: Path, tmp_path: Path) -> runproc.Result:
    """Run the cut block under the gate's REAL `run_checked`, `note_failure` and refusal.

    Only `record_refusal`, which writes a record elsewhere, is stubbed; the verdict is the gate's.

    Returns:
        the bash run's result: exit 1 when the cheap checks refuse, 0 when the suite is reached.

    """
    block = _stage(tmp_path)
    logs = tmp_path / "logs"
    logs.mkdir()
    names = ("note_failure", "say", "phase", "run_checked")
    functions = "".join(f"{_real(name)}\n" for name in names)
    script = tmp_path / "real_gate.sh"
    script.write_text(
        f'root="{root}"\ntools="{tmp_path / "tools"}"\ndist="consumer"\n'
        f'MIKEMOL_REAL_ROOT="{root}"\nfail=0\nfailed_checks=""\nfailed_detail=""\n'
        f'_witness_logs="{logs}"\nrecord_refusal() {{ :; }}\n'
        f"{functions}{block}{_refusal()}echo REACHED_THE_SUITE\n",
        encoding="utf-8",
    )
    bash = shutil.which("bash")
    needed(bash is not None)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return runproc.run([str(bash), str(script)], env=env)


def _run(root: Path, tmp_path: Path, *, real: bool) -> tuple[list[str], str]:
    """Run the cut block in bash over `root`, as the gate would for the `consumer` dist.

    Returns:
        the `_pyenv` entries the block left, and the block's standard output.

    """
    block = _stage(tmp_path)
    marker = f'MIKEMOL_REAL_ROOT="{root}"\n' if real else "unset MIKEMOL_REAL_ROOT\n"
    script = tmp_path / "gate_block.sh"
    script.write_text(
        f'root="{root}"\ntools="{tmp_path / "tools"}"\ndist="consumer"\n{marker}'
        'say() { echo "$*"; }\n'
        'run_checked() { shift; "$@" || echo "REFUSED"; }\n'
        f'{block}for entry in ${{_pyenv[@]+"${{_pyenv[@]}}"}}; do echo "$entry"; done\n',
        encoding="utf-8",
    )
    bash = shutil.which("bash")
    needed(bash is not None)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    done = runproc.run([str(bash), str(script)], env=env)
    That(done.returncode).equals(0, done.stderr)
    entries = [line for line in done.stdout.splitlines() if line.startswith("PYTHONPATH=")]
    return entries, done.stdout


def _import(path: str) -> runproc.Result:
    """Import the sibling's verb in a child whose `PYTHONPATH` is `path`.

    Returns:
        the child's result.

    """
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = path
    return runproc.run([sys.executable, "-c", _USE], env=env)


def test_the_siblings_src_roots_are_named_from_the_tip_tree(tmp_path: Path) -> None:
    """The consumer names its sibling, so the fragment is that sibling's `src` in the tree."""
    root = _tree(tmp_path)
    joined, problems = siblingpath.fragment(root, "consumer")
    That(problems).equals([])
    That(joined).equals(str((root / "sib" / "src").resolve()))


def test_a_dist_that_names_no_sibling_has_an_empty_fragment(tmp_path: Path) -> None:
    """A dist with no path sources adds nothing to the path."""
    root = _tree(tmp_path)
    That(siblingpath.fragment(root, "sib")).equals(("", []))


def test_a_sibling_of_a_sibling_is_on_the_path_too_nearest_first(tmp_path: Path) -> None:
    """The fragment is closed over the siblings' own path sources, the direct one first."""
    root = _tree(tmp_path)
    _dist(root, "sib", "deep")
    _dist(root, "deep")
    _write(root / "deep" / "src" / "mikemol" / "deep" / "x.py", "")
    joined, problems = siblingpath.fragment(root, "consumer")
    That(problems).equals([])
    That(joined.split(os.pathsep)).equals(
        [str((root / "sib" / "src").resolve()), str((root / "deep" / "src").resolve())]
    )


def test_a_sibling_with_no_src_is_a_problem_naming_it(tmp_path: Path) -> None:
    """A sibling the tree has no `src` for is refused by name, never left out."""
    root = _tree(tmp_path)
    shutil.rmtree(root / "sib" / "src")
    joined, problems = siblingpath.fragment(root, "consumer")
    That(joined).equals("")
    Having("\n".join(problems)).contains("sibling sib has no src in the snapshot")


def test_main_prints_the_fragment_and_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The shell reads the fragment from standard output, one line."""
    root = _tree(tmp_path)
    That(siblingpath.main([str(root), "consumer"])).equals(siblingpath.EXIT_OK)
    That(capsys.readouterr().out).equals(f"{(root / 'sib' / 'src').resolve()}\n")


def test_main_prints_problems_to_stderr_and_nothing_to_stdout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A sibling that cannot be read exits 7 with the line on stderr and nothing on stdout."""
    root = _tree(tmp_path)
    shutil.rmtree(root / "sib" / "src")
    That(siblingpath.main([str(root), "consumer"])).equals(siblingpath.EXIT_UNREADABLE)
    seen = capsys.readouterr()
    That(seen.out).equals("")
    Having(seen.err).contains("consumer: sibling sib has no src in the snapshot")


def test_main_with_the_wrong_arguments_is_a_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Neither a root alone nor three arguments is a call."""
    That(siblingpath.main(["only-a-root"])).equals(siblingpath.EXIT_USAGE)
    That(siblingpath.main(["a", "b", "c"])).equals(siblingpath.EXIT_USAGE)
    Having(capsys.readouterr().err).contains("usage: siblingpath ROOT DIST")


def test_the_block_leads_the_path_with_the_dists_src_then_the_tips_sibling(tmp_path: Path) -> None:
    """Under an isolated commit the check's path is the dist's own `src`, then the sibling's."""
    root = _tree(tmp_path)
    entries, _ = _run(root, tmp_path, real=True)
    That(entries).equals([f"PYTHONPATH={root}/consumer/src:{(root / 'sib' / 'src').resolve()}"])


def test_b4_the_old_installed_copy_loses_to_the_tips_sibling_ahead_of_it(tmp_path: Path) -> None:
    """The B4 case: the verb exists only in the tip; with its roots first the import passes."""
    root = _tree(tmp_path)
    entries, _ = _run(root, tmp_path, real=True)
    path = entries[0].removeprefix("PYTHONPATH=")
    old = str(tmp_path / "old")
    That(_import(old).returncode).not_equals(0)
    Having(_import(old).stderr).contains("cannot import name 'verb'")
    done = _import(f"{path}{os.pathsep}{old}")
    That(done.returncode).equals(0, done.stderr)
    That(done.stdout.strip()).equals("1")


def test_the_old_copy_ahead_of_the_siblings_fails_again_so_the_order_is_the_point(
    tmp_path: Path,
) -> None:
    """The control: the same roots behind the old copy do not help."""
    root = _tree(tmp_path)
    entries, _ = _run(root, tmp_path, real=True)
    path = entries[0].removeprefix("PYTHONPATH=")
    behind = _import(f"{tmp_path / 'old'}{os.pathsep}{path}")
    That(behind.returncode).not_equals(0)
    Having(behind.stderr).contains("cannot import name 'verb'")


def test_a_plain_commit_sets_no_path_at_all(tmp_path: Path) -> None:
    """Outside an isolated commit the editable installs name the tree: the block adds nothing."""
    root = _tree(tmp_path)
    entries, out = _run(root, tmp_path, real=False)
    That(entries).equals([])
    Having(out).lacks("REFUSED")


def test_an_unreadable_sibling_refuses_the_check_and_keeps_the_dists_own_path(
    tmp_path: Path,
) -> None:
    """The refusal is recorded by `run_checked`; the dist's own `src` is still the path."""
    root = _tree(tmp_path)
    shutil.rmtree(root / "sib" / "src")
    entries, out = _run(root, tmp_path, real=True)
    Having(out).contains("REFUSED")
    That(entries).equals([f"PYTHONPATH={root}/consumer/src"])


def test_an_unreadable_sibling_ends_the_gate_before_the_suite_under_its_own_run_checked(
    tmp_path: Path,
) -> None:
    """The gate's real `run_checked` records the failure and its real refusal stops the run."""
    root = _tree(tmp_path)
    shutil.rmtree(root / "sib" / "src")
    done = _run_real_gate(root, tmp_path)
    That(done.returncode).equals(1, done.stderr)
    Having(done.stderr).contains("REFUSED before the suite")
    Having(done.stderr).contains("its siblings' sources are read from the snapshot")
    Having(done.stdout).lacks("REACHED_THE_SUITE")


def test_a_readable_sibling_reaches_the_suite_under_the_gates_own_run_checked(
    tmp_path: Path,
) -> None:
    """Control: with every sibling readable the same real functions let the run go on."""
    root = _tree(tmp_path)
    done = _run_real_gate(root, tmp_path)
    That(done.returncode).equals(0, done.stderr)
    Having(done.stderr).lacks("REFUSED")
    Having(done.stdout).contains("REACHED_THE_SUITE")
