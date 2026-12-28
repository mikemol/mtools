# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The Python edit gate: which edits it judges, what the checkers say, what an absent one does.

⚑ PORTED FROM substrate's in-file selftest (letter 2026-09-22), one case per function. Arms that
need a checker build a fixture project whose `.venv` is THIS distribution's venv, which carries
ruff and mypy as runtime dependencies — so they skip only when that venv is absent, and say so.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import pycheck, pycheck_message

_HOST_VENV = Path(sys.executable).absolute().parent.parent
_needs_checkers = pytest.mark.skipif(
    not (_HOST_VENV / "bin" / "ruff").exists(), reason="no ruff beside this interpreter"
)

_CLEAN = '"""A clean probe."""\n\nimport os\n\nSEP: str = os.sep\n'
_IMPORT_ONLY = '"""A probe."""\n\nimport os\n'
_USE_ONLY = '"""A probe."""\n\nSEP: str = os.sep\n'

# One more than the threshold, so the routing arm crosses it by construction.
_OVER = pycheck_message.PAYABLE_IN_ONE_EDIT + 1


def _project(tmp_path: Path, *, venv: bool = True, select: str = '["F"]') -> Path:
    """Write a fixture project (ruff rules `select`, strict mypy, one excluded dir).

    Returns:
        the project root.

    """
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "fx"\n\n[tool.ruff]\nextend-exclude = ["gen"]\n\n'
        f"[tool.ruff.lint]\nselect = {select}\n\n[tool.mypy]\nstrict = true\n",
        encoding="utf-8",
    )
    if venv:
        (tmp_path / ".venv").symlink_to(_HOST_VENV)
    return tmp_path


def _main(monkeypatch: pytest.MonkeyPatch, record: dict[str, object], *, own: str) -> None:
    """Run `main()` over one payload with this hook's switch set as given."""
    monkeypatch.setenv(pycheck.OWN_SWITCH, own)
    monkeypatch.setenv("STRUCT_HOOK_BLOCK", "0")
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(record)))
    That(pycheck.main()).equals(0)


def _write(path: Path, content: str) -> dict[str, object]:
    """Build a Write payload.

    Returns:
        the payload record.

    """
    tool_input: dict[str, object] = {"file_path": str(path), "content": content}
    return {"tool_name": "Write", "tool_input": tool_input}


# --- the fold, pure ---


def test_a_finding_beside_a_could_not_run_refuses_and_states_the_blindness() -> None:
    """Mixed roster: the finding survives, and the coverage note names what did not run."""
    ok, report = pycheck.compose([("ruff", (False, "F401")), ("mypy", (None, "mypy absent"))])
    holds(ok is False)
    Having(report).contains("mypy absent")


def test_roster_order_does_not_change_the_verdict() -> None:
    """Permuting the mixed roster still refuses — the first-hit defect cannot return."""
    holds(pycheck.compose([("mypy", (None, "x")), ("ruff", (False, "F401"))])[0] is False)


def test_clean_under_partial_coverage_is_unknown() -> None:
    """One clean, one absent is UNKNOWN; the positive control is full coverage reading clean."""
    That(pycheck.compose([("ruff", (True, "")), ("mypy", (None, "x"))])[0]).is_same(None)
    holds(pycheck.compose([("ruff", (True, "")), ("mypy", (True, ""))])[0] is True)


def test_an_empty_roster_is_unknown() -> None:
    """Zero checkers is never a green."""
    That(pycheck.compose([])[0]).is_same(None)


# --- syntax, pure ---


def test_unparseable_content_names_its_error() -> None:
    """A truncated def is a reason; parseable source is the empty string."""
    needed(pycheck.syntax_error("def broken(\n", "a.py"))
    holds(not pycheck.syntax_error(_CLEAN, "a.py"))


def test_a_nul_byte_refuses() -> None:
    """The ValueError path (no position) still yields a reason."""
    needed(pycheck.syntax_error("x = 1\x00\n", "a.py"))


# --- the message, pure ---


def test_an_unused_import_names_the_one_write_grain() -> None:
    """Both ruff spellings trip the grain note; an unrelated rule is the control."""
    Having(pycheck_message.render("F401 [*] `os` imported but unused", "a.py")).contains("ONE Edit")
    Having(pycheck_message.render("unused-import: [*] `os` imported", "a.py")).contains("ONE Edit")
    Having(pycheck_message.render("line-too-long: E501", "a.py")).lacks("ONE Edit")


def test_mypy_name_defined_names_the_grain() -> None:
    """The mypy undefined-name code trips the note too."""
    msg = pycheck_message.render('a.py:1: error: Name "os" is not defined  [name-defined]', "a.py")
    Having(msg).contains("ONE Edit")


def test_a_large_debt_routes_to_splitting() -> None:
    """Over the threshold the advice changes; under it, it does not."""
    over = "\n".join(f"a.py:{i}: error: x" for i in range(_OVER))
    Having(pycheck_message.render(over, "a.py")).contains(f"{_OVER} FINDINGS")
    Having(pycheck_message.render("a.py:1: error: x", "a.py")).lacks("FINDINGS —")


def test_the_refusal_is_bounded_and_says_so() -> None:
    """A long report is clipped with the withheld count."""
    long = "\n".join(f"line {i}" for i in range(_OVER * 2))
    Having(pycheck_message.clip(long, pycheck_message.MAX_LINES)).contains("withheld")


# --- the hook, through main() ---


def test_a_non_python_write_is_not_judged(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A `.json` write never reaches a checker, even armed with no venv."""
    root = _project(tmp_path, venv=False)
    _main(monkeypatch, _write(root / "settings.json", "{}"), own="1")
    holds(not capsys.readouterr().out)


def test_an_armed_hook_with_no_venv_refuses_and_names_the_repair(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Armed, a project without checkers is a deny naming `uv sync` — never a silent allow."""
    root = _project(tmp_path, venv=False)
    _main(monkeypatch, _write(root / "src" / "a.py", _CLEAN), own="1")
    out = capsys.readouterr().out
    Having(out).contains('"deny"')
    Having(out).contains("uv sync")


def test_an_unarmed_hook_with_no_venv_advises_on_stderr(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Unarmed: nothing on stdout, the advisory on stderr."""
    root = _project(tmp_path, venv=False)
    _main(monkeypatch, _write(root / "src" / "a.py", _CLEAN), own="0")
    got = capsys.readouterr()
    holds(not got.out)
    Having(got.err).contains("cannot render a verdict")


def test_an_unparseable_write_refuses_without_any_checker(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Syntax is decided before the roster — but only once a venv exists to run it."""
    root = _project(tmp_path)
    _main(monkeypatch, _write(root / "src" / "a.py", "def broken(\n"), own="1")
    Having(capsys.readouterr().out).contains("[syntax]")


@_needs_checkers
def test_an_import_alone_is_refused_with_the_grain(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The first half of a split edit is refused, and the refusal names the grain."""
    root = _project(tmp_path)
    _main(monkeypatch, _write(root / "src" / "a.py", _IMPORT_ONLY), own="1")
    out = capsys.readouterr().out
    Having(out).contains("F401")
    Having(out).contains("ONE Edit")


@_needs_checkers
def test_a_use_alone_is_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The second half alone is refused too (F821)."""
    root = _project(tmp_path)
    _main(monkeypatch, _write(root / "src" / "a.py", _USE_ONLY), own="1")
    Having(capsys.readouterr().out).contains("F821")


@_needs_checkers
def test_import_and_use_in_one_write_is_admitted(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The not-deny arm: both halves in one write pass the same fixture."""
    root = _project(tmp_path)
    _main(monkeypatch, _write(root / "src" / "a.py", _CLEAN), own="1")
    holds(not capsys.readouterr().out)


def _atom(root: Path) -> Path:
    """Give `root` an atom directory carrying its own `mypy.ini` and a sibling module.

    Returns:
        the atom directory.

    """
    atom = root / "atom"
    atom.mkdir()
    (atom / "mypy.ini").write_text("[mypy]\nstrict = True\n", encoding="utf-8")
    sib = '"""Sibling."""\n\n\ndef f() -> int:\n    """One."""\n    return 1\n'
    (atom / "sib.py").write_text(sib, encoding="utf-8")
    return atom


@_needs_checkers
def test_an_atom_mypy_ini_governs_its_own_files(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """W482: mypy runs under the atom's own `mypy.ini`, from its directory, as the gate does."""
    atom = _atom(_project(tmp_path))
    good = '"""User."""\n\nimport sib\n\nX: int = sib.f()\n'
    _main(monkeypatch, _write(atom / "user.py", good), own="1")
    holds(not capsys.readouterr().out)


@_needs_checkers
def test_an_atom_file_with_a_real_type_error_is_still_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """W482's other arm: under the atom's config a real mypy finding still refuses."""
    atom = _atom(_project(tmp_path))
    bad = '"""User."""\n\nimport sib\n\nX: str = sib.f()\n'
    _main(monkeypatch, _write(atom / "user.py", bad), own="1")
    out = capsys.readouterr().out
    Having(out).contains("[assignment]")
    Having(out).lacks("import-not-found")


@_needs_checkers
def test_extend_exclude_reaches_an_in_flight_edit(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """`--force-exclude`: the same F401 content is admitted under `gen/`, refused under `src/`."""
    root = _project(tmp_path)
    _main(monkeypatch, _write(root / "gen" / "a.py", _IMPORT_ONLY), own="1")
    holds(not capsys.readouterr().out)
    _main(monkeypatch, _write(root / "src" / "a.py", _IMPORT_ONLY), own="1")
    Having(capsys.readouterr().out).contains("F401")


@_needs_checkers
def test_a_format_dirty_write_is_refused_though_ruff_check_passes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Content that `ruff check` and mypy pass but `ruff format --check` fails is refused.

    ⚑⚑ Measured by linux-sources (its parity run against this hook, 2026-09-24): without the
    format bar the edit gate ADMITS a file the commit gate then refuses, the gap a per-edit gate
    exists to close. The control is the clean write above, which is already formatted.
    """
    root = _project(tmp_path)
    _main(monkeypatch, _write(root / "src" / "a.py", '"""A probe."""\n\nX: int=1\n'), own="1")
    Having(capsys.readouterr().out).contains("format")


def _package(root: Path) -> Path:
    """Write a two-module package on disk, `a` importing its sibling `b` relatively.

    Returns:
        the package directory.

    """
    pkg = root / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "b.py").write_text('"""A sibling."""\n\nVALUE: int = 1\n', encoding="utf-8")
    old = '"""A module."""\n\nfrom . import b\n\nTWICE: int = b.VALUE\n'
    (pkg / "a.py").write_text(old, encoding="utf-8")
    return pkg


_RELATIVE_OK = '"""A module."""\n\nfrom . import b\n\nTWICE: int = b.VALUE * 2\n'
_RELATIVE_BAD = '"""A module."""\n\nfrom . import b\n\nTWICE: str = b.VALUE * 2\n'


@_needs_checkers
def test_a_relative_import_in_an_existing_file_is_judged_not_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Mypy reads the edit AS the real path, so `from . import b` resolves (mtools:W868).

    ⚑⚑ Staged as a root-level temp file the same content died with "No parent module -- cannot
    perform relative import" and nothing else was checked, so a package of relative imports
    read as unjudged (measured on linux-sources and memmesh). The control is the next test: a
    type error planted in the same import shape is still reported.
    """
    pkg = _package(_project(tmp_path))
    _main(monkeypatch, _write(pkg / "a.py", _RELATIVE_OK), own="1")
    out = capsys.readouterr().out
    Having(out).lacks("No parent module")
    holds(not out)


@_needs_checkers
def test_a_type_error_beside_a_relative_import_is_still_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The shadowed run is a real check: a planted `str` for an `int` is refused."""
    pkg = _package(_project(tmp_path))
    _main(monkeypatch, _write(pkg / "a.py", _RELATIVE_BAD), own="1")
    out = capsys.readouterr().out
    Having(out).contains("assignment")


_INIT_OK = '"""A package."""\n\nfrom .b import VALUE\n\n__all__ = ["VALUE"]\n'
_INIT_MISSING = '"""A package."""\n\nfrom .nowhere import VALUE\n\n__all__ = ["VALUE"]\n'


@_needs_checkers
def test_a_relative_import_in_a_package_init_is_judged_not_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """`from .b import VALUE` in an existing `__init__.py` type-checks (mtools:W938).

    ⚑ gcalculus measured `import-not-found: .table` for exactly this shape and worked around it
    with the absolute spelling. The shadowed run (W868) already reads the edit AS the real path;
    this arm holds the `__init__.py` case, and the next test is its control: a relative import
    that names nothing is still reported.
    """
    pkg = _package(_project(tmp_path))
    _main(monkeypatch, _write(pkg / "__init__.py", _INIT_OK), own="1")
    holds(not capsys.readouterr().out)


@_needs_checkers
def test_a_relative_import_of_nothing_in_a_package_init_is_still_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The control: the shadowed run in `__init__.py` is a real check, a missing module refuses."""
    pkg = _package(_project(tmp_path))
    _main(monkeypatch, _write(pkg / "__init__.py", _INIT_MISSING), own="1")
    Having(capsys.readouterr().out).contains("import-not-found")


@_needs_checkers
def test_a_relative_import_in_a_file_not_yet_on_disk_keeps_the_staged_copy(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A new file has no real path to shadow, so it is still unjudged: the recorded limit."""
    pkg = _package(_project(tmp_path))
    _main(monkeypatch, _write(pkg / "c.py", _RELATIVE_OK), own="1")
    Having(capsys.readouterr().out).contains("No parent module")


@_needs_checkers
def test_writing_a_missing_package_marker_is_admitted(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A new `__init__.py` in a markerless directory is admitted; a module beside it is not.

    ⚑⚑ Measured by linux-sources: the write that SUPPLIES the marker was refused with INP001
    ("add an __init__.py"), because pre-write the marker is not on disk yet. Only a file named
    exactly `__init__.py` is exempt from INP001, so a plain module in the same directory is still
    refused, the arm that keeps the exemption from widening.
    """
    root = _project(tmp_path, select='["INP"]')
    _main(monkeypatch, _write(root / "zz_nopkg" / "__init__.py", '"""A package."""\n'), own="1")
    holds(not capsys.readouterr().out)
    _main(monkeypatch, _write(root / "zz_nopkg" / "mod.py", '"""A module."""\n'), own="1")
    Having(capsys.readouterr().out).contains("INP001")


def test_a_malformed_payload_denies_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Garbage on stdin exits 0 and denies nothing."""
    monkeypatch.setenv(pycheck.OWN_SWITCH, "1")
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    That(pycheck.main()).equals(0)
    holds(not capsys.readouterr().out)


# --- Python decided by shebang as well as suffix (linux-sources:W140) ---

_PY_SCRIPT_DEFECT = "#!/usr/bin/env python3\n" + _IMPORT_ONLY
_SH_SCRIPT = "#!/bin/sh\n" + _IMPORT_ONLY


def test_is_python_ors_the_suffix_with_a_python_shebang() -> None:
    """A `.py` name is Python whatever its first line; any other name needs the shebang."""
    needed(pycheck.is_python("a.py", "x = 1\n"))
    needed(pycheck.is_python("a.py", "#!/bin/sh\n"))
    needed(pycheck.is_python("tool", "#!/usr/bin/env python3\n"))
    needed(pycheck.is_python("tool", "#!/usr/bin/python3.12 -u\n"))
    needed(pycheck.is_python("tool", "#! python\n"))
    holds(not pycheck.is_python("tool", "#!/bin/sh\n"))
    holds(not pycheck.is_python("tool", "x = 1\n"))
    holds(not pycheck.is_python("tool", "#!/usr/bin/env pythonic\n"))


def test_a_bom_before_the_shebang_is_stripped() -> None:
    """The shebang is read past a byte-order mark, as shellcheck reads its own."""
    needed(pycheck.is_python("tool", "﻿#!/usr/bin/env python3\n"))
    holds(not pycheck.is_python("tool", "﻿#!/bin/sh\n"))


def test_a_python_shebang_in_a_sh_file_is_python(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The shebang declares it: a `.sh` name with a python shebang reaches this gate (pinned)."""
    root = _project(tmp_path, venv=False)
    needed(pycheck.is_python("run.sh", "#!/usr/bin/env python3\n"))
    _main(monkeypatch, _write(root / "run.sh", _PY_SCRIPT_DEFECT), own="1")
    Having(capsys.readouterr().out).contains("cannot render a verdict")


def test_a_bom_shebang_file_reaches_the_gate(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A BOM-prefixed python shebang on an extensionless name is judged, not skipped."""
    root = _project(tmp_path, venv=False)
    _main(monkeypatch, _write(root / "tool", "﻿" + _PY_SCRIPT_DEFECT), own="1")
    Having(capsys.readouterr().out).contains("cannot render a verdict")


def test_a_sh_shebang_file_is_not_checked_as_python(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """An extensionless `#!/bin/sh` file never reaches a checker, even armed with no venv."""
    root = _project(tmp_path, venv=False)
    _main(monkeypatch, _write(root / "tool", _SH_SCRIPT), own="1")
    holds(not capsys.readouterr().out)


@_needs_checkers
def test_an_extensionless_python_shebang_defect_is_denied(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A brand-new extensionless Write with a python shebang and an F401 is denied at once."""
    root = _project(tmp_path)
    holds(not (root / "tool").exists())
    _main(monkeypatch, _write(root / "tool", _PY_SCRIPT_DEFECT), own="1")
    Having(capsys.readouterr().out).contains("F401")


@_needs_checkers
def test_a_clean_extensionless_python_shebang_file_is_admitted(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The not-deny arm: the same shebang over clean code passes."""
    root = _project(tmp_path)
    _main(monkeypatch, _write(root / "tool", "#!/usr/bin/env python3\n" + _CLEAN), own="1")
    holds(not capsys.readouterr().out)


@_needs_checkers
def test_a_py_file_without_a_shebang_is_still_checked(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The suffix still votes alone: a `.py` file with no shebang is refused for its defect."""
    root = _project(tmp_path)
    _main(monkeypatch, _write(root / "src" / "a.py", _IMPORT_ONLY), own="1")
    Having(capsys.readouterr().out).contains("F401")


@_needs_checkers
def test_a_suppression_in_a_shebang_file_is_still_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The suppression handling is unchanged for a shebang file: an added directive refuses."""
    root = _project(tmp_path)
    marker = "# no" + "qa: F401"
    body = f"#!/usr/bin/env python3\n{_IMPORT_ONLY.replace('import os', f'import os  {marker}')}"
    _main(monkeypatch, _write(root / "tool", body), own="1")
    Having(capsys.readouterr().out).contains("suppression")
