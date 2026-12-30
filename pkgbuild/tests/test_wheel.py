# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `wheel`: the wheel names exactly the planted package, and install copies it."""

from __future__ import annotations

import os
import venv
import zipfile
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.pkgbuild import wheel

_PYPROJECT = """\
[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[project]
name = "demo-dist"
version = "0.0.1"

[tool.setuptools]
packages = ["demo"]
"""


def _plant(root: Path) -> Path:
    """Write the tiny source tree under `root`.

    Returns:
        The planted pyproject.toml path.

    """
    (root / "demo").mkdir(parents=True)
    (root / "demo" / "__init__.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "ignored.py").write_text("NOT_PACKAGED = 1\n", encoding="utf-8")
    pyproject = root / "pyproject.toml"
    pyproject.write_text(_PYPROJECT, encoding="utf-8")
    return pyproject


def _built(tmp_path: Path) -> Path:
    """Build the planted project's wheel.

    Returns:
        The wheel's path.

    """
    pyproject = _plant(tmp_path / "src")
    out = tmp_path / "out.whl"
    wheel.build(str(out), str(pyproject))
    return out


def test_build_wheel_names_the_planted_package_and_its_dist_info(tmp_path: Path) -> None:
    """The built wheel carries the declared package and one dist-info, and nothing else."""
    with zipfile.ZipFile(_built(tmp_path)) as z:
        names = set(z.namelist())
    Having(names).contains("demo/__init__.py")
    Having(names).contains("demo_dist-0.0.1.dist-info/METADATA")
    Having(names).contains("demo_dist-0.0.1.dist-info/WHEEL")
    holds(not any(n.startswith("ignored") for n in names))
    That({n.split("/")[0] for n in names}).equals({"demo", "demo_dist-0.0.1.dist-info"})


def test_build_leaves_no_build_dir_and_restores_the_cwd(tmp_path: Path) -> None:
    """The build removes setuptools' `build/` at both ends and puts the cwd back."""
    before = Path.cwd()
    _built(tmp_path)
    That(Path.cwd()).equals(before)
    holds(not (tmp_path / "src" / "build").exists())


def test_build_removes_a_stale_build_dir_so_a_removed_package_cannot_ride_along(
    tmp_path: Path,
) -> None:
    """A `build/lib` left from an earlier build does not leak into the next wheel."""
    pyproject = _plant(tmp_path / "src")
    stale = tmp_path / "src" / "build" / "lib" / "ghost"
    stale.mkdir(parents=True)
    (stale / "__init__.py").write_text("", encoding="utf-8")
    out = tmp_path / "out.whl"
    wheel.build(str(out), str(pyproject))
    with zipfile.ZipFile(out) as z:
        holds(not any(n.startswith("ghost") for n in z.namelist()))


def test_install_copies_the_wheel_into_a_venv_and_marks_it_complete(tmp_path: Path) -> None:
    """Install extracts real files into site-packages and returns the venv's python path."""
    whl = _built(tmp_path)
    venv_dir = tmp_path / "cellvenv"
    python = wheel.install(str(venv_dir), str(whl))
    That(python).equals(str(venv_dir.resolve() / "bin" / "python"))
    needed((venv_dir / ".pk-complete").is_file())
    sites = list(venv_dir.glob("lib/python*/site-packages"))
    That(len(sites)).equals(1)
    installed = sites[0] / "demo" / "__init__.py"
    That(installed.read_text(encoding="utf-8")).equals("VALUE = 1\n")
    holds(not installed.is_symlink())


def test_install_reuses_a_complete_venv_instead_of_rebuilding_it(tmp_path: Path) -> None:
    """A second install over a complete venv leaves the first one's files untouched."""
    whl = _built(tmp_path)
    venv_dir = tmp_path / "cellvenv"
    wheel.install(str(venv_dir), str(whl))
    sentinel = venv_dir / "sentinel"
    sentinel.write_text("kept", encoding="utf-8")
    wheel.install(str(venv_dir), str(whl))
    That(sentinel.read_text(encoding="utf-8")).equals("kept")


def test_install_names_each_staged_dependency_root_once_in_a_pth(tmp_path: Path) -> None:
    """Dependency paths under `/site-packages/` become one root each in `_pydeps.pth`."""
    whl = _built(tmp_path)
    dep = tmp_path / "hub" / "pkg" / "site-packages"
    dep.mkdir(parents=True)
    venv_dir = tmp_path / "cellvenv"
    wheel.install(
        str(venv_dir),
        str(whl),
        str(dep / "alpha" / "__init__.py"),
        str(dep / "beta" / "__init__.py"),
        str(tmp_path / "not-a-staged-root.py"),
    )
    pth = next(venv_dir.glob("lib/python*/site-packages/_pydeps.pth"))
    That(pth.read_text(encoding="utf-8")).equals(f"{dep.resolve()}\n")


def test_main_build_writes_the_wheel(tmp_path: Path) -> None:
    """`main(["build", out, pyproject])` is the CLI spelling of `build` and returns 0."""
    pyproject = _plant(tmp_path / "src")
    out = tmp_path / "cli.whl"
    That(wheel.main(["build", str(out), str(pyproject)])).equals(0)
    needed(zipfile.is_zipfile(out))


def test_main_install_prints_the_python_path(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`main(["install", ...])` writes the venv's python path and a newline to stdout."""
    whl = _built(tmp_path)
    venv_dir = tmp_path / "cellvenv"
    That(wheel.main(["install", str(venv_dir), str(whl)])).equals(0)
    That(capsys.readouterr().out).equals(f"{venv_dir.resolve() / 'bin' / 'python'}\n")


@pytest.mark.parametrize("count", [0, 2])
def test_install_refuses_a_venv_with_zero_or_many_site_packages_naming_its_cardinality(
    count: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`install` takes exactly one site-packages: none and two are SystemExit, never index 0."""

    def create(_builder: venv.EnvBuilder, env_dir: Path) -> None:
        for minor in range(count):
            (env_dir / "lib" / f"python3.{minor}" / "site-packages").mkdir(parents=True)

    monkeypatch.setattr(venv.EnvBuilder, "create", create)
    venv_dir = tmp_path.resolve() / "cellvenv"
    with pytest.raises(SystemExit) as refused:
        wheel.install(str(venv_dir), str(tmp_path / "absent.whl"))
    planted = venv_dir.with_name(f"cellvenv.{os.getpid()}.tmp")
    found = sorted(planted.glob("lib/python*/site-packages"))
    That(str(refused.value)).equals(
        f"expected exactly one site-packages dir, found {count}: {found}"
    )


def test_install_links_the_interpreter_and_writes_no_pth_without_dependencies(
    tmp_path: Path,
) -> None:
    """`--copies` loses libpython, so the venv's python is a link; no deps means no .pth."""
    whl = _built(tmp_path)
    venv_dir = tmp_path / "cellvenv"
    python = wheel.install(str(venv_dir), str(whl))
    needed(Path(python).is_symlink())
    holds(not list(venv_dir.glob("lib/python*/site-packages/_pydeps.pth")))


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["build"],
        ["build", "only-one"],
        ["build", "a", "b", "extra"],
        ["install", "only-one"],
        ["frobnicate", "a", "b"],
    ],
)
def test_main_refuses_arguments_that_fit_no_command(argv: list[str]) -> None:
    """Wrong or missing arguments end in SystemExit carrying the usage text."""
    with pytest.raises(SystemExit) as refused:
        wheel.main(argv)
    Having(str(refused.value)).contains("Usage:")
