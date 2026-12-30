# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the repin shell, over a tree of repos built in the test with a recording runner.

W958. ⚑ THE CLEAN REPO'S SUCCESSFUL REWRITE IS THE POSITIVE CONTROL: the refusals (dirty, current,
sync failure, bad sha) only mean something beside a repo that does get rewritten and synced.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import repin_cli

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    import pytest

_OLD = "03749d56d55741840da13d86533e7e8d698e3be8"
_NEW = "6868dd2e0b7f4a9c1d2e3f405162738495a6b7c8"
_REPO = "https://github.com/mikemol/mtools.git"
_LINE = f'"mikemol-hooks @ git+{_REPO}@{_OLD}#subdirectory=hooks"'
_WHEEL = "vendor/wheels/mikemol_ledger-0.1.0+gc3ca6d2-py3-none-any.whl"


def _tree(tmp_path: Path) -> Path:
    for name, body in {
        "alpha": f"dependencies = [{_LINE}]\n",
        "bravo": f"dependencies = [{_LINE}]\n",
        "charlie": f'mikemol-ledger = {{ path = "{_WHEEL}" }}\n',
        "delta": 'dependencies = ["requests"]\n',
        "mtools": f"dependencies = [{_LINE}]\n",
        ".hidden": f"dependencies = [{_LINE}]\n",
    }.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "pyproject.toml").write_text(body, encoding="utf-8")
    return tmp_path


class _Runner:
    """Record calls; report `bravo` dirty and let `uv sync` fail where told."""

    def __init__(self, *, failing: frozenset[str] = frozenset()) -> None:
        self.calls: list[tuple[str, tuple[str, ...]]] = []
        self.failing = failing

    def __call__(self, argv: Sequence[str], cwd: Path) -> tuple[int, str]:
        self.calls.append((cwd.name, tuple(argv)))
        if argv[0] == "git":
            return 0, " M pyproject.toml\n" if cwd.name == "bravo" else ""
        return (1, "") if cwd.name in self.failing else (0, "")


def test_the_survey_lists_each_pin_with_its_standing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """mtools, hidden directories and repos without pins are left out; a wheel is VENDORED."""
    root = _tree(tmp_path)
    That(repin_cli.main(["--root", str(root), "--sha", _NEW])).equals(0)
    That(capsys.readouterr().out.splitlines()).equals(
        [
            f"alpha\thooks\tpep508\t{_OLD}\tDIFFERS\tpyproject.toml:1",
            f"bravo\thooks\tpep508\t{_OLD}\tDIFFERS\tpyproject.toml:1",
            "charlie\tledger\twheel\tc3ca6d2\tVENDORED\tpyproject.toml:1",
            "WOULD-WRITE alpha",
            "WOULD-WRITE bravo",
        ]
    )


def test_write_repins_the_clean_repo_syncs_it_and_skips_the_dirty_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The control and the refusal side by side; nothing in the dirty repo or mtools changes."""
    root = _tree(tmp_path)
    runner = _Runner()
    That(repin_cli.main(["--root", str(root), "--sha", _NEW, "--fleet", "--write"], runner)).equals(
        0
    )
    Having((root / "alpha" / "pyproject.toml").read_text(encoding="utf-8")).contains(_NEW)
    Having((root / "bravo" / "pyproject.toml").read_text(encoding="utf-8")).contains(_OLD)
    Having((root / "mtools" / "pyproject.toml").read_text(encoding="utf-8")).contains(_OLD)
    That(capsys.readouterr().out.splitlines()[-2:]).equals(
        ["RESULT alpha synced", "RESULT bravo skipped-dirty"]
    )
    Having(runner.calls).contains(("alpha", ("uv", "sync", "--inexact")))
    Having(runner.calls).lacks(("bravo", ("uv", "sync", "--inexact")))
    # The control for W1421: never the plain sync that removes a repo's extras.
    Having(runner.calls).lacks(("alpha", ("uv", "sync")))


def test_no_sync_writes_without_running_uv(tmp_path: Path) -> None:
    """The rewrite alone, leaving the lock to the repo's own session."""
    root = _tree(tmp_path)
    runner = _Runner()
    argv = ["--root", str(root), "--sha", _NEW, "--fleet", "--write", "--no-sync"]
    That(repin_cli.main(argv, runner)).equals(0)
    needed(all(call[0] != "uv" for _repo, call in runner.calls))
    Having((root / "alpha" / "pyproject.toml").read_text(encoding="utf-8")).contains(_NEW)


def test_a_failed_sync_exits_one_and_says_which_repo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The text is rewritten, the sync failure is reported and the exit says so."""
    root = _tree(tmp_path)
    runner = _Runner(failing=frozenset({"alpha"}))
    That(repin_cli.main(["--root", str(root), "--sha", _NEW, "--fleet", "--write"], runner)).equals(
        1
    )
    Having(capsys.readouterr().out).contains("RESULT alpha sync-failed")


def test_a_repo_already_at_the_target_is_current_and_not_synced(tmp_path: Path) -> None:
    """A second run changes nothing and runs nothing."""
    root = _tree(tmp_path)
    argv = ["--root", str(root), "--sha", _NEW, "--fleet", "--write", "--no-sync"]
    repin_cli.main(argv, _Runner())
    again = _Runner()
    That(repin_cli.main(argv, again)).equals(0)
    needed(all(call[0] != "uv" for _repo, call in again.calls))


def test_only_the_named_dists_move(tmp_path: Path) -> None:
    """--dist narrows both the survey and the rewrite."""
    root = _tree(tmp_path)
    argv = [
        "--root",
        str(root),
        "--sha",
        _NEW,
        "--fleet",
        "--write",
        "--no-sync",
        "--dist",
        "nosuch",
    ]
    That(repin_cli.main(argv, _Runner())).equals(0)
    Having((root / "alpha" / "pyproject.toml").read_text(encoding="utf-8")).contains(_OLD)


def test_a_root_that_is_itself_a_repo_is_read_as_that_repo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W962: pointing --root at a repo reads its own pyproject, not its subdirectories'."""
    (tmp_path / "pyproject.toml").write_text(f"dependencies = [{_LINE}]\n", encoding="utf-8")
    stale = tmp_path / "stale"
    stale.mkdir()
    (stale / "pyproject.toml").write_text(f"dependencies = [{_LINE}]\n", encoding="utf-8")
    That(repin_cli.main(["--root", str(tmp_path), "--sha", _NEW])).equals(0)
    That(capsys.readouterr().out.splitlines()).equals(
        [
            f"{tmp_path.name}\thooks\tpep508\t{_OLD}\tDIFFERS\tpyproject.toml:1",
            f"WOULD-WRITE {tmp_path.name}",
        ]
    )


def test_a_pin_on_a_later_line_reports_that_line_and_the_old_columns_come_first(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W966: the line is the pin's own, and splitting the first five columns still works."""
    body = f'name = "x"\nversion = "1"\ndependencies = [{_LINE}]\n'
    (tmp_path / "pyproject.toml").write_text(body, encoding="utf-8")
    That(repin_cli.main(["--root", str(tmp_path), "--sha", _NEW])).equals(0)
    line = capsys.readouterr().out.splitlines()[0]
    columns = line.split("\t")
    That(columns[:5]).equals([tmp_path.name, "hooks", "pep508", _OLD, "DIFFERS"])
    That(columns[5]).equals("pyproject.toml:3")


def test_a_write_over_a_directory_of_repos_is_refused_without_fleet(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W1458: the control for the fleet writes above; without --fleet nothing is touched."""
    root = _tree(tmp_path)
    runner = _Runner()
    code = repin_cli.main(["--root", str(root), "--sha", _NEW, "--write"], runner)
    That(code).equals(repin_cli.EXIT_USAGE)
    Having(capsys.readouterr().err).contains("add --fleet to move them all")
    That(runner.calls).equals([])
    Having((root / "alpha" / "pyproject.toml").read_text(encoding="utf-8")).contains(_OLD)


def test_a_write_from_inside_one_repo_moves_only_that_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W1458: no --root and no --fleet means the invoking repo, never its neighbours."""
    root = _tree(tmp_path)
    monkeypatch.chdir(root / "alpha")
    argv = ["--sha", _NEW, "--write", "--no-sync"]
    That(repin_cli.main(argv, _Runner())).equals(0)
    Having((root / "alpha" / "pyproject.toml").read_text(encoding="utf-8")).contains(_NEW)
    Having((root / "bravo" / "pyproject.toml").read_text(encoding="utf-8")).contains(_OLD)


def test_a_write_from_a_directory_of_repos_with_no_root_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W1458: the el-openglo case, a bare --write from a place that holds other repos."""
    root = _tree(tmp_path)
    monkeypatch.chdir(root)
    code = repin_cli.main(["--sha", _NEW, "--write", "--no-sync"], _Runner())
    That(code).equals(repin_cli.EXIT_USAGE)
    Having((root / "alpha" / "pyproject.toml").read_text(encoding="utf-8")).contains(_OLD)


def test_the_dry_run_names_the_repos_a_write_would_change(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W1458: WOULD-WRITE lists each repo with a differing git pin, once, and not a wheel repo."""
    root = _tree(tmp_path)
    That(repin_cli.main(["--root", str(root), "--sha", _NEW])).equals(0)
    would = [x for x in capsys.readouterr().out.splitlines() if x.startswith("WOULD-WRITE")]
    That(would).equals(["WOULD-WRITE alpha", "WOULD-WRITE bravo"])


def _only_linked_is_a_link(path: Path) -> bool:
    return path.name == "linked"


def test_a_symlinked_or_bazel_directory_is_never_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W962: no link is read as data; `is_symlink` is patched, so no link is ever created."""
    monkeypatch.setattr("pathlib.Path.is_symlink", _only_linked_is_a_link)
    for name in ("linked", "bazel-bin", "real"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "pyproject.toml").write_text(f"x = [{_LINE}]\n", encoding="utf-8")
    That([r.name for r in repin_cli.repos(tmp_path)]).equals(["real"])


def test_usage_refusals_exit_two_and_write_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No --sha with --write, a short sha, an unknown flag and a missing value."""
    root = _tree(tmp_path)
    before = (root / "alpha" / "pyproject.toml").read_text(encoding="utf-8")
    for argv in (
        ["--root", str(root), "--write"],
        ["--root", str(root), "--sha", "abc123", "--write"],
        ["--root", str(root), "--bogus"],
        ["--root"],
    ):
        That(repin_cli.main(argv, _Runner())).equals(repin_cli.EXIT_USAGE)
    holds(not capsys.readouterr().out)
    That((root / "alpha" / "pyproject.toml").read_text(encoding="utf-8")).equals(before)


def test_write_with_the_scope_named_but_no_sha_is_refused_by_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--fleet --write` with no `--sha` is refused for the sha, and said by name.

    The test above passes `--write` with no scope either, so the scope refusal exits 2 by itself
    and the cell `write-without-sha-admitted` survived. Here the scope is named, so the only thing
    between this argv and a survey that writes nothing and exits 0 is the sha refusal.
    """
    root = _tree(tmp_path)
    before = (root / "alpha" / "pyproject.toml").read_text(encoding="utf-8")
    code = repin_cli.main(["--root", str(root), "--fleet", "--write"], _Runner())
    That(code).equals(repin_cli.EXIT_USAGE)
    seen = capsys.readouterr()
    Having(seen.err).contains("--write needs --sha")
    holds(not seen.out)
    That((root / "alpha" / "pyproject.toml").read_text(encoding="utf-8")).equals(before)
