# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The shell hook: which files are shell, what the linter says, and what an absent linter does.

⚑ PORTED FROM substrate's in-file selftest (letter 2026-09-22). The trap case, INVERTED from the
origin, where it passed only because of an SC2329 waiver this package no longer has any mechanism
for at all (operator ruling 2026-09-26: mtools carries NO WAIVERS).

⚑ THE LINTER ARMS ARE MARKED AND SKIP WITH A REASON when no shellcheck is found — a skip is visible
in the run, a silent pass is not.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, needed, present

from mikemol.hooks import shellcheck

_NO_LINTER = shellcheck.linter() is None
_needs_linter = pytest.mark.skipif(_NO_LINTER, reason="no shellcheck on PATH or at the mise shim")

_TRAP = (
    '#!/usr/bin/env bash\nset -uo pipefail\nT="$(mktemp)"\ncleanup() { rm -f "$T"; }\n'
    "trap cleanup EXIT\necho hi\nexit 0\n"
)


def _codes(found: list[shellcheck.Finding] | None) -> list[str]:
    """Return the rule codes of a verdict, failing loudly on UNKNOWN.

    Returns:
        the codes, in order.

    """
    found = present(found, "the linter rendered no verdict")
    return [code for code, _line, _msg in found]


# --- which files are shell ---


def test_a_sh_path_is_bash() -> None:
    """A `.sh` path with no shebang is bash, the house default."""
    That(shellcheck.shell_dialect("x.sh", "echo hi")).equals("bash")


def test_a_bash_shebang_is_bash() -> None:
    """A `#!/bin/bash` shebang is bash whatever the name."""
    That(shellcheck.shell_dialect("configure", "#!/bin/bash\necho hi")).equals("bash")


def test_a_sh_shebang_is_sh() -> None:
    """A `#!/bin/sh` shebang is the sh dialect, not bash."""
    That(shellcheck.shell_dialect("x", "#!/bin/sh\necho hi")).equals("sh")


def test_an_env_style_shebang_is_read() -> None:
    """`#!/usr/bin/env bash` is read through `env`."""
    That(shellcheck.shell_dialect("x", "#!/usr/bin/env bash\necho hi")).equals("bash")


def test_a_python_shebang_in_a_sh_file_is_not_shell() -> None:
    """The shebang outranks the suffix: a `.sh` file that is really python is not linted."""
    That(shellcheck.shell_dialect("x.sh", "#!/usr/bin/env python3\nprint(1)")).is_same(None)


def test_a_plain_python_file_is_not_shell() -> None:
    """A `.py` file with no shebang is not shell."""
    That(shellcheck.shell_dialect("x.py", "print(1)")).is_same(None)


def test_zsh_is_not_lintable() -> None:
    """A zsh shebang is an answer — not shell shellcheck can read — not a miss."""
    That(shellcheck.shell_dialect("x.zsh", "#!/bin/zsh\necho hi")).is_same(None)


def test_a_zsh_suffix_without_a_shebang_is_not_lintable() -> None:
    """A `.zsh` fragment is not defaulted to bash."""
    That(shellcheck.shell_dialect("x.zsh", "echo hi")).is_same(None)


def test_a_byte_order_mark_does_not_hide_the_shebang() -> None:
    """A leading BOM is stripped before the shebang is read."""
    That(shellcheck.shell_dialect("x", "﻿#!/bin/sh\necho hi")).equals("sh")


def test_a_markdown_file_is_not_shell() -> None:
    """Markdown with a backticked command in it is not shell."""
    That(shellcheck.shell_dialect("README.md", "# notes\n`echo hi`")).is_same(None)


def test_a_non_shell_file_is_not_linted() -> None:
    """A non-shell file is `[]` BEFORE the linter is looked for — no linter needed."""
    That(shellcheck.analyze_file("x.py", "import os\nprint(os.getcwd())")).equals([])


# --- no waivers, ever (operator ruling 2026-09-26) ---


def test_a_declared_table_of_any_shape_refuses(tmp_path: Path) -> None:
    """A governing pyproject that still declares the table is refused, whatever its shape.

    ⚑ ONE ARM COVERS EVERY SHAPE THE RETIRED READER USED TO DISTINGUISH — dated, undated, a bare
    list — because none of them matters any more: the table's mere presence is the violation.
    """
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "fixture"\n\n[tool.mikemol-hooks.shellcheck]\nexclude = ["SC2016"]\n',
        encoding="utf-8",
    )
    That(shellcheck.declared_waiver(str(tmp_path))).equals(tmp_path / "pyproject.toml")


def test_no_governing_project_declares_nothing() -> None:
    """With no path there is no project, and nothing is declared."""
    That(shellcheck.declared_waiver("")).is_same(None)


def test_an_unparseable_pyproject_declares_nothing(tmp_path: Path) -> None:
    """A pyproject that is not TOML is read as declaring nothing, not a crash."""
    (tmp_path / "pyproject.toml").write_text("[project\n", encoding="utf-8")
    That(shellcheck.declared_waiver(str(tmp_path))).is_same(None)


def test_a_pyproject_with_no_shellcheck_table_declares_nothing(tmp_path: Path) -> None:
    """A governed tree that never carried the table is unaffected."""
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "fixture"\n', encoding="utf-8")
    That(shellcheck.declared_waiver(str(tmp_path))).is_same(None)


# --- where `-x` resolves a source from ---


def test_cwd_for_a_governed_path_is_the_project_root(tmp_path: Path) -> None:
    """A path under a pyproject.toml resolves to that project's root, not its own directory."""
    (tmp_path / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    nested = tmp_path / "scripts"
    nested.mkdir()
    That(shellcheck.cwd_for(str(nested / "run.sh"))).equals(str(tmp_path))


def test_cwd_for_an_ungoverned_path_is_its_own_directory(tmp_path: Path) -> None:
    """A path under no pyproject.toml resolves to its own directory."""
    That(shellcheck.cwd_for(str(tmp_path / "run.sh"))).equals(str(tmp_path))


def test_cwd_for_no_path_is_the_process_cwd() -> None:
    """An empty anchor (a Bash command with no cwd in the payload) falls back to the process cwd."""
    That(shellcheck.cwd_for("")).equals(str(Path.cwd()))


# --- the linter's output, narrowed ---


def test_a_json1_comment_becomes_a_finding() -> None:
    """A well-formed comment becomes (code, line, message)."""
    raw = {"comments": [{"code": 2086, "line": 3, "message": " Double quote. "}]}
    That(shellcheck.findings_of(raw)).equals([("SC2086", 3, "Double quote.")])


def test_a_non_mapping_output_yields_no_findings() -> None:
    """An output shape this hook does not read yields no findings, not a wrong verdict."""
    That(shellcheck.findings_of(["not", "a", "mapping"])).equals([])


def test_a_non_list_comments_field_yields_no_findings() -> None:
    """`comments` that is not a list yields no findings."""
    That(shellcheck.findings_of({"comments": "none"})).equals([])


def test_a_non_integer_line_reads_as_zero() -> None:
    """A malformed line number is 0 — visibly wrong rather than silently shifted."""
    That(shellcheck.findings_of({"comments": [{"code": 1, "line": "3"}]})).equals([("SC1", 0, "")])


# --- what the edit will put on disk ---


def test_write_carries_the_whole_content() -> None:
    """A Write's content is the post-edit file, exactly."""
    got = shellcheck.post_edit_content("Write", {"file_path": "a.sh", "content": "echo 1"})
    That(got).equals(("a.sh", "echo 1"))


def test_an_unreadable_edit_target_is_unknown() -> None:
    """An Edit whose target cannot be read yields None — unknown, not a guess."""
    tool_input: dict[str, object] = {
        "file_path": "/nonexistent/zz.sh",
        "old_string": "a",
        "new_string": "b",
    }
    That(shellcheck.post_edit_content("Edit", tool_input)[1]).is_same(None)


def test_an_edit_replaces_the_first_occurrence_only(tmp_path: Path) -> None:
    """An Edit without `replace_all` applies once, as the harness does."""
    target = tmp_path / "a.sh"
    target.write_text("x x", encoding="utf-8")
    tool_input: dict[str, object] = {"file_path": str(target), "old_string": "x", "new_string": "y"}
    That(shellcheck.post_edit_content("Edit", tool_input)[1]).equals("y x")


def test_an_edit_with_replace_all_replaces_every_occurrence(tmp_path: Path) -> None:
    """`replace_all` applies the edit everywhere."""
    target = tmp_path / "a.sh"
    target.write_text("x x", encoding="utf-8")
    tool_input: dict[str, object] = {
        "file_path": str(target),
        "old_string": "x",
        "new_string": "y",
        "replace_all": True,
    }
    That(shellcheck.post_edit_content("Edit", tool_input)[1]).equals("y y")


def test_another_tool_carries_no_content() -> None:
    """A tool that writes nothing this hook can reconstruct yields None."""
    That(shellcheck.post_edit_content("Read", {"file_path": "a.sh"})[1]).is_same(None)


# --- the repair exemption ---


def test_installing_the_linter_is_a_repair() -> None:
    """`mise use -g shellcheck@latest` is the repair the refusal names."""
    needed(shellcheck.is_repair("mise use -g shellcheck@latest"))


def test_installing_something_else_is_not_a_repair() -> None:
    """The package manager alone is not exempt: `apt install jq` stays refused."""
    holds(not shellcheck.is_repair("apt install jq"))


# --- the real linter ---


@pytest.mark.needs_shellcheck
@_needs_linter
def test_an_unquoted_expansion_is_caught() -> None:
    """`[ $f = x ]` is a finding — the T-arm."""
    needed(_codes(shellcheck.analyze_command("f=$1; [ $f = x ] && echo hi")))


@pytest.mark.needs_shellcheck
@_needs_linter
def test_clean_shell_passes() -> None:
    """`echo "hello"` is measured-clean — the F-arm, without which the hook could deny all."""
    That(shellcheck.analyze_command('echo "hello"')).equals([])


@pytest.mark.needs_shellcheck
@_needs_linter
def test_a_clean_file_passes() -> None:
    """A clean bash file is measured-clean."""
    body = '#!/usr/bin/env bash\nset -euo pipefail\necho "hi"\n'
    That(shellcheck.analyze_file("x.sh", body)).equals([])


@pytest.mark.needs_shellcheck
@_needs_linter
def test_a_trap_handler_before_an_exit_fires() -> None:
    """SC2329 fires on a trap handler before `exit 0` — nothing waives it any more.

    ⚑ INVERTED FROM THE ORIGIN, where this passed only because the origin waived SC2329.
    """
    Having(_codes(shellcheck.analyze_file("x.sh", _TRAP))).contains("SC2329")


@pytest.mark.needs_shellcheck
@_needs_linter
def test_sourcing_a_present_sibling_is_clean(tmp_path: Path) -> None:
    """`-x` follows a relative source into a real sibling file: no SC1091 (W41).

    tmp_path carries no pyproject.toml, so `cwd_for` falls back to the script's own directory,
    where `lib.sh` sits.
    """
    (tmp_path / "lib.sh").write_text("greet() { echo hi; }\n", encoding="utf-8")
    body = '#!/usr/bin/env bash\n. "./lib.sh"\ngreet\n'
    script = tmp_path / "run.sh"
    script.write_text(body, encoding="utf-8")
    Having(_codes(shellcheck.analyze_file(str(script), body))).lacks("SC1091")


@pytest.mark.needs_shellcheck
@_needs_linter
def test_a_source_directive_naming_a_sibling_under_a_governed_root_is_clean(
    tmp_path: Path,
) -> None:
    """A `# shellcheck source=<leaf>` naming the script's OWN sibling resolves (W430).

    ⚑ MEASURED ON substrate's `scripts/membudget`: the hook runs from the project ROOT (so
    `.githooks/` can find a root helper), and shellcheck resolves a relative `source=` against the
    process cwd, so the sibling `scripts/membudget-ledger` read as SC1091 although present. The
    script's own directory must be on the source path as well.
    """
    (tmp_path / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "lib").write_text("greet() { echo hi; }\n", encoding="utf-8")
    body = '#!/usr/bin/env bash\n# shellcheck source=lib\n. "$SELFDIR/lib"\ngreet\n'
    script = scripts / "run"
    script.write_text(body, encoding="utf-8")
    Having(_codes(shellcheck.analyze_file(str(script), body))).lacks("SC1091")


@pytest.mark.needs_shellcheck
@_needs_linter
def test_sourcing_a_missing_sibling_still_fires() -> None:
    """A source pointing at nothing on disk is a REAL finding, not swallowed by `-x` (W41)."""
    body = '#!/usr/bin/env bash\n. "./absent.sh"\n'
    Having(_codes(shellcheck.analyze_file("run.sh", body))).contains("SC1091")


@pytest.mark.needs_shellcheck
@_needs_linter
def test_a_finding_on_the_first_line_reports_line_one() -> None:
    """The synthetic preamble is invisible: the operator's first line is line 1."""
    found = shellcheck.analyze_command("[ $x = y ]")
    found = present(found)
    That({line for _code, line, _msg in found}).equals({1})


@pytest.mark.needs_shellcheck
@_needs_linter
def test_a_fragment_earns_no_missing_shebang_finding() -> None:
    """SC2148 is about the wrapper, never reported for a command fragment.

    ⚑ THE POSITIVE CONTROL IS IN THE SAME FUNCTION: the same fragment's defect IS reported, so
    an empty verdict cannot pass this arm.
    """
    codes = _codes(shellcheck.analyze_command("echo $x"))
    codes = needed(codes)
    Having(codes).lacks("SC2148")


@pytest.mark.needs_shellcheck
@_needs_linter
def test_a_commit_message_heredoc_body_is_data() -> None:
    """Prose with `$word` and backticks in a heredoc body is not linted as shell."""
    That(shellcheck.analyze_command("git commit -F - <<EOF\nfix $thing and `x`\nEOF")).equals([])


@pytest.mark.needs_shellcheck
@_needs_linter
def test_neutralizing_does_not_unterminate_the_document() -> None:
    """Quoting the tag leaves the heredoc terminated: no SC1044/SC1072."""
    That(shellcheck.analyze_command("cat <<EOF\nhi\nEOF")).equals([])


@pytest.mark.needs_shellcheck
@_needs_linter
def test_a_finding_after_a_heredoc_keeps_its_true_line() -> None:
    """Real shell after a heredoc still lints, on its own line — the body was quoted, not cut."""
    found = shellcheck.analyze_command("cat <<EOF\nprose $v\nEOF\n[ $x = y ]")
    found = present(found)
    That([line for _code, line, _msg in found]).equals([4, 4])


@pytest.mark.needs_shellcheck
@_needs_linter
def test_an_already_quoted_heredoc_tag_is_left_alone() -> None:
    """A quoted tag is not re-quoted, and its body stays data."""
    That(shellcheck.analyze_command("cat <<'EOF'\nprose $v\nEOF")).equals([])


# --- the hook, through main() ---


def _main(
    monkeypatch: pytest.MonkeyPatch, record: dict[str, object], *, own: str | None, shared: str
) -> None:
    """Run `main()` over one payload with the switches set as given."""
    if own is None:
        monkeypatch.delenv(shellcheck.OWN_SWITCH, raising=False)
    else:
        monkeypatch.setenv(shellcheck.OWN_SWITCH, own)
    monkeypatch.setenv("STRUCT_HOOK_BLOCK", shared)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(record)))
    That(shellcheck.main()).equals(0)


def test_a_linter_that_outlasts_its_bound_is_unknown_not_a_hang(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A hung linter renders no verdict: `run` answers None (UNKNOWN), never findings or a raise."""
    hanger = tmp_path / "shellcheck"
    hanger.write_text("#!/bin/sh\nsleep 30\n", encoding="utf-8")
    hanger.chmod(0o755)
    monkeypatch.setattr(shellcheck, "linter", lambda: str(hanger))
    monkeypatch.setattr(shellcheck, "_TIMEOUT_S", 0.2)
    That(shellcheck.run("echo hi\n")).is_same(None)


def _absent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Make the linter unfindable: an empty PATH and a shim that does not exist."""
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(shellcheck, "MISE_SHIM", tmp_path / "no-shim")


_BASH: dict[str, object] = {"tool_name": "Bash", "tool_input": {"command": "echo hi"}}


def test_an_armed_hook_with_no_linter_refuses_and_names_the_repair(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Armed with no linter: a deny naming the install — never a silent allow."""
    _absent(monkeypatch, tmp_path)
    _main(monkeypatch, _BASH, own="1", shared="0")
    out = capsys.readouterr().out
    Having(out).contains('"deny"')
    Having(out).contains("mise use -g shellcheck@latest")


def test_an_unarmed_hook_with_no_linter_advises_on_stderr(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Unarmed with no linter: nothing on stdout, the advisory on stderr."""
    _absent(monkeypatch, tmp_path)
    _main(monkeypatch, _BASH, own="0", shared="0")
    got = capsys.readouterr()
    holds(not got.out)
    Having(got.err).contains("cannot render a verdict")


def test_an_armed_hook_with_no_linter_admits_the_install(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The install the refusal names is admitted, and says so — no deadlock."""
    _absent(monkeypatch, tmp_path)
    record: dict[str, object] = {
        "tool_name": "Bash",
        "tool_input": {"command": "mise use -g shellcheck@latest"},
    }
    _main(monkeypatch, record, own="1", shared="0")
    got = capsys.readouterr()
    holds(not got.out)
    Having(got.err).contains("ADMITTING")


def test_an_armed_hook_with_no_linter_admits_a_non_shell_write(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A non-shell file never reaches the linter, so the settings stay editable.

    ⚑ THE CONTROL IS THE ARM ABOVE THIS FILE'S FIRST: the same environment denies a Bash call.
    """
    _absent(monkeypatch, tmp_path)
    record: dict[str, object] = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(tmp_path / "settings.json"), "content": "{}"},
    }
    _main(monkeypatch, record, own="1", shared="0")
    holds(not capsys.readouterr().out)


def test_an_unparseable_verdict_is_refused_as_unknown(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A present linter that returns no parseable verdict is UNKNOWN, and refused as such."""
    fake = tmp_path / "shellcheck"
    fake.write_text("#!/bin/sh\necho not-json\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    _main(monkeypatch, _BASH, own="1", shared="0")
    out = capsys.readouterr().out
    Having(out).contains('"deny"')
    Having(out).contains("no parseable verdict")


def test_the_own_switch_at_zero_stands_down_over_the_shared_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """`SHELLCHECK_HOOK_BLOCK=0` wins over `STRUCT_HOOK_BLOCK=1`: no deny."""
    _absent(monkeypatch, tmp_path)
    _main(monkeypatch, _BASH, own="0", shared="1")
    holds(not capsys.readouterr().out)


def test_the_shared_switch_arms_when_the_own_one_is_unset(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """With its own switch unset, the shared one arms this hook — by ITS name, not pycheck's."""
    _absent(monkeypatch, tmp_path)
    monkeypatch.setenv("PYCHECK_HOOK_BLOCK", "0")
    _main(monkeypatch, _BASH, own=None, shared="1")
    Having(capsys.readouterr().out).contains('"deny"')


@pytest.mark.needs_shellcheck
@_needs_linter
def test_an_armed_hook_denies_a_finding_and_names_the_rule(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Armed, a linted defect is a deny naming the rule and pointing at mtools, not a waiver."""
    record: dict[str, object] = {"tool_name": "Bash", "tool_input": {"command": "[ $x = y ]"}}
    _main(monkeypatch, record, own="1", shared="0")
    out = capsys.readouterr().out
    Having(out).contains("SC2086")
    Having(out).contains("NO WAIVERS")


@pytest.mark.needs_shellcheck
@_needs_linter
def test_an_armed_hook_allows_clean_shell(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Armed, clean shell produces no decision — the not-deny arm."""
    record: dict[str, object] = {"tool_name": "Bash", "tool_input": {"command": 'echo "hi"'}}
    _main(monkeypatch, record, own="1", shared="0")
    holds(not capsys.readouterr().out)


def test_an_armed_hook_refuses_a_declared_waiver_table_before_the_linter(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A tree that still declares the table is refused, even over an otherwise-clean command.

    ⚑ NO `@_needs_linter`: `_verdict_bash` returns the pseudo-finding BEFORE the linter would ever
    run, so this arm holds even where shellcheck itself is absent — the table is refused on sight.
    """
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "fixture"\n\n[tool.mikemol-hooks.shellcheck.exclude]\n'
        'SC2086 = "measured 2026-09-22"\n',
        encoding="utf-8",
    )
    record: dict[str, object] = {
        "tool_name": "Bash",
        "tool_input": {"command": 'echo "hi"'},
        "cwd": str(tmp_path),
    }
    _main(monkeypatch, record, own="1", shared="0")
    out = capsys.readouterr().out
    Having(out).contains('"deny"')
    Having(out).contains("NO WAIVERS")
    Having(out).contains(str(tmp_path / "pyproject.toml"))


def test_a_malformed_payload_denies_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Garbage on stdin exits 0 and denies nothing."""
    monkeypatch.setenv(shellcheck.OWN_SWITCH, "1")
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    That(shellcheck.main()).equals(0)
    holds(not capsys.readouterr().out)
