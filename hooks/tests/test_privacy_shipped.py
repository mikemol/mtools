# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for judging the files a built sdist and wheel ship (W1148).

⚑ THE ARTIFACTS ARE BUILT HERE from fragments, so this file does not match its own rules. ⚑ THE
JUDGE IS THE REAL opa over the real policy. ⚑ THE CONTROLS ARE A CLEAN ARTIFACT AND A TAR LINK:
a clean one must exit 0, and a link member is skipped, never followed.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import tarfile
import zipfile
from typing import TYPE_CHECKING, cast

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import privacy_audit, privacy_shipped

if TYPE_CHECKING:
    from pathlib import Path

_POLICY = privacy_audit.POLICY
_OPA = os.environ.get("OPA_BIN") or shutil.which("opa") or ""
pytestmark = pytest.mark.skipif(not _OPA, reason="no opa to judge with")
Row = dict[str, object]
_USAGE = 2
_HOME = "see /ho" + "me/realname/x\n"
_KEY = "KEY = 'AKIA" + "ABCDEFGHIJKLMNOP'\n"


def _sdist(tmp_path: Path, members: dict[str, str]) -> Path:
    path = tmp_path / "demo-0.1.tar.gz"
    with tarfile.open(path, "w:gz") as archive:
        for name, text in members.items():
            raw = text.encode("utf-8")
            info = tarfile.TarInfo(name)
            info.size = len(raw)
            archive.addfile(info, io.BytesIO(raw))
        link = tarfile.TarInfo("demo-0.1/link")
        link.type = tarfile.SYMTYPE
        link.linkname = "pkg/mod.py"
        archive.addfile(link)
    return path


def _wheel(tmp_path: Path, members: dict[str, str]) -> Path:
    path = tmp_path / "demo-0.1-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in members.items():
            archive.writestr(name, text)
    return path


def _run(
    paths: list[Path], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> tuple[int, list[Row]]:
    monkeypatch.setenv("OPA_BIN", _OPA)
    status = privacy_shipped.run([str(p) for p in paths])
    out = capsys.readouterr().out
    return status, [cast("Row", json.loads(line)) for line in out.splitlines()]


def test_findings_in_an_sdist_and_a_wheel_are_named_by_artifact_member_and_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A key in the sdist and a home path in the wheel; the deny makes the exit 1."""
    sdist = _sdist(tmp_path, {"demo-0.1/pkg/mod.py": "x = 1\n" + _KEY})
    wheel = _wheel(tmp_path, {"pkg/doc.py": _HOME})
    status, rows = _run([sdist, wheel], capsys, monkeypatch)
    found = {(r["kind"], r["rule"], r["path"], r["line"]) for r in rows if "rule" in r}
    That(found).equals(
        {
            ("deny", "aws-access-key", "demo-0.1.tar.gz/demo-0.1/pkg/mod.py", _USAGE),
            ("withheld", "home-path", "demo-0.1-py3-none-any.whl/pkg/doc.py", 1),
        }
    )
    That(status).equals(1)


def test_a_clean_artifact_exits_zero_and_a_tar_link_is_skipped_not_followed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control: one clean member and a link, so one file is judged and one is skipped."""
    sdist = _sdist(tmp_path, {"demo-0.1/pkg/mod.py": "x = 1\n"})
    status, rows = _run([sdist], capsys, monkeypatch)
    That(status).equals(0)
    That(rows).equals(
        [
            {
                "artifact": "demo-0.1.tar.gz",
                "deny": 0,
                "files": 1,
                "skipped": 1,
                "unaccepted": 0,
                "withheld": 0,
            }
        ]
    )


def test_a_member_with_a_nul_in_its_head_is_skipped_as_binary_and_text_keeps_its_lines() -> None:
    """A NUL among the first bytes makes a member binary: no lines, flagged; text is decoded."""
    That(privacy_shipped.entry_of("a/b.bin", b"x\0y\n")).equals(
        ({"path": "a/b.bin", "lines": []}, True)
    )
    That(privacy_shipped.entry_of("a/t.txt", b"one\ntwo\n")).equals(
        ({"path": "a/t.txt", "lines": ["one", "two"]}, False)
    )


def test_an_accepted_withheld_line_passes_and_the_same_line_elsewhere_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The policy accepts the trailer address in commit_kata.py only; elsewhere it fails."""
    line = "by a" + "@mailhost.net\n"
    kept = _wheel(tmp_path, {"mikemol/hooks/commit_kata.py": line})
    status, rows = _run([kept], capsys, monkeypatch)
    That(status).equals(0)
    holds(rows[0]["accepted"] is True)
    That(rows[-1]["unaccepted"]).equals(0)
    That(rows[-1]["withheld"]).equals(1)
    other = tmp_path / "other"
    other.mkdir()
    elsewhere = _wheel(other, {"mikemol/hooks/other.py": line})
    status, rows = _run([elsewhere], capsys, monkeypatch)
    That(status).equals(1)
    Having(rows[0]).lacks("accepted")
    That(rows[-1]["unaccepted"]).equals(1)


def test_the_output_never_carries_the_matched_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither the key nor the home directory name reaches standard output."""
    wheel = _wheel(tmp_path, {"pkg/a.py": _KEY + _HOME})
    monkeypatch.setenv("OPA_BIN", _OPA)
    privacy_shipped.run([str(wheel)])
    out = capsys.readouterr().out
    Having(out).lacks("ABCDEFGHIJKLMNOP")
    Having(out).lacks("realname")


def test_a_judge_that_cannot_judge_exits_two_and_is_never_a_finding(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dead opa and a missing policy file are exit 2 with a message, not a traceback (W1211).

    ⚑ A TRACEBACK EXITS 1, WHICH IS ALSO "A FINDING": the first real release-check read 34 crashes
    as 34 privacy failures. Exit 2 is what the caller reads as `unavailable`.
    """
    wheel = _wheel(tmp_path, {"pkg/a.py": "x = 1\n"})
    monkeypatch.setenv("OPA_BIN", "false")
    That(privacy_shipped.run([str(wheel)])).equals(_USAGE)
    Having(capsys.readouterr().err).contains("cannot judge")
    monkeypatch.setenv("OPA_BIN", _OPA)
    monkeypatch.setenv("MIKEMOL_PRIVACY_POLICY", str(tmp_path / "absent.rego"))
    That(privacy_shipped.run([str(wheel)])).equals(_USAGE)
    Having(capsys.readouterr().err).contains("cannot judge")


def test_the_policy_is_read_from_the_environment_when_it_is_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A copy of the policy elsewhere, named by the variable, judges the same way."""
    copy = tmp_path / "copy.rego"
    copy.write_text(_POLICY.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("MIKEMOL_PRIVACY_POLICY", str(copy))
    status, rows = _run([_wheel(tmp_path, {"pkg/.env": "A=1\n"})], capsys, monkeypatch)
    That(status).equals(1)
    That(rows[0]["rule"]).equals("env-file")


def test_no_artifacts_or_no_judge_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """No arguments and no `OPA_BIN` each exit 2 with the usage line.

    A judge that cannot run also exits 2, so the usage line is what tells the two apart.
    """
    monkeypatch.setenv("OPA_BIN", "opa")
    That(privacy_shipped.run([])).equals(_USAGE)
    needed(capsys.readouterr().err.startswith("usage:"))
    monkeypatch.delenv("OPA_BIN", raising=False)
    That(privacy_shipped.run(["x.whl"])).equals(_USAGE)
    needed(capsys.readouterr().err.startswith("usage:"))


def test_the_console_entry_exits_with_the_status_of_the_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`main` hands `sys.argv[1:]` to `run` and exits with its status: no artifact is usage."""
    monkeypatch.setenv("OPA_BIN", "opa")
    monkeypatch.setattr("sys.argv", ["mikemol-privacy-shipped"])
    with pytest.raises(SystemExit) as raised:
        privacy_shipped.main()
    That(raised.value.code).equals(_USAGE)
    needed(capsys.readouterr().err.startswith("usage:"))
