# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The marks command: one record on standard input, Written or NotWritten as the exit code."""

import io
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds
from mikemol.procrun.proc import capture

from mikemol.marks import cli, records, writer

_RULING = records.Ruling(repo="mtools", card="github:W454", text="the marks code lives in a dist")
_HOST_QUEUE = (".claude", "paths-forward.json")


def _git(where: Path, *args: str) -> str:
    done = capture(["git", "-C", str(where), *args])
    That(done.returncode).equals(0)
    return done.stdout


def _repo(where: Path) -> Path:
    where.mkdir(parents=True)
    _git(where, "init", "-q", "-b", "main")
    (where / "tracked.txt").write_text("tracked\n", encoding="utf-8")
    _git(where, "add", "tracked.txt")
    _git(where, "-c", "user.name=t", "-c", "user.email=t@invalid", "commit", "-q", "-m", "first")
    return where


def _world(tmp_path: Path) -> tuple[Path, Path]:
    # The repositories side by side under tmp_path, and the host's queue in `.claude` beside them,
    # a repository of its own: the shape the fleet has (measured 2026-12-27: the host queue's git
    # top is its `.claude`, whose parent is the directory the repositories sit in). Returns the
    # mtools repo and the queue file.
    mtools = _repo(tmp_path / "mtools")
    _repo(tmp_path / ".claude")
    queue = tmp_path.joinpath(*_HOST_QUEUE)
    queue.write_text("{}\n", encoding="utf-8")
    return mtools, queue


def _run(queue: Path, text: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = cli.run_command(queue, text, writer.default_run, out, err)
    return code, out.getvalue(), err.getvalue()


def test_the_verb_with_one_state_flag_is_understood_in_both_spellings() -> None:
    """W4400: `--state PATH` and `--state=PATH` both name the queue file."""
    That(cli.state_of(["write", "--state", "q.json"])).equals(Path("q.json"))
    That(cli.state_of(["write", "--state=q.json"])).equals(Path("q.json"))


@pytest.mark.parametrize(
    ("args", "why"),
    [
        ([], "no verb given, the only verb is write"),
        (["write"], "--state is missing"),
        (["write", "--state"], "--state has no value"),
        (["write", "--state="], "the value of --state is empty"),
        (["write", "--state", ""], "the value of --state is empty"),
        (["read", "--state", "q.json"], "'read' is not a verb, the only verb is write"),
        (["--state", "q.json"], "'--state' is not a verb, the only verb is write"),
        (["write", "--state", "q.json", "extra"], "extra argument 'extra'"),
        (["write", "--state", "a.json", "--state", "b.json"], "extra argument '--state'"),
        (["write", "q.json"], "'q.json' is not --state"),
    ],
)
def test_anything_but_the_verb_and_one_state_flag_says_what_was_wrong(
    args: list[str], why: str
) -> None:
    """W4400: a malformed call is a Usage naming the one thing wrong, never a bare None."""
    That(cli.state_of(args)).equals(cli.Usage(why))


def test_a_usage_error_names_what_was_wrong_is_exit_two_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4400: usage is its own status, apart from NotWritten, with the reason and no ref."""
    mtools, _ = _world(tmp_path)
    That(cli.main(["write"])).equals(cli.EXIT_USAGE)
    seen = capsys.readouterr()
    That(seen.out).equals("")
    Having(seen.err).contains("mikemol-marks: --state is missing\n")
    Having(seen.err).contains("usage: mikemol-marks write --state")
    That(_git(mtools, "for-each-ref", "refs/host").strip()).equals("")


def test_a_record_is_written_to_the_repo_it_names_and_answered_with_the_ref_and_commit(
    tmp_path: Path,
) -> None:
    """W4400: exit 0, one line `Written <ref> <commit>`, and the ref holds that commit."""
    mtools, queue = _world(tmp_path)
    code, out, err = _run(queue, records.render(_RULING))
    That(code).equals(cli.EXIT_WRITTEN)
    That(err).equals("")
    ref, commit = out.removeprefix("Written ").strip().split(" ")
    That(ref).equals(writer.REF)
    That(_git(mtools, "rev-parse", ref).strip()).equals(commit)
    That(_git(mtools, "cat-file", "-p", f"{ref}:record.json")).equals(records.render(_RULING))


def test_the_host_repository_is_not_written_when_a_record_names_another_repo(
    tmp_path: Path,
) -> None:
    """W4400: the queue file names where the repos are, not where the mark goes."""
    _, queue = _world(tmp_path)
    host = tmp_path / ".claude"
    _run(queue, records.render(_RULING))
    That(_git(host, "for-each-ref", "refs/host").strip()).equals("")


def test_the_queue_file_names_the_repos_whatever_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4400: the command resolves the file's own directory, so a call from elsewhere agrees."""
    mtools, queue = _world(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    code, _, _ = _run(queue, records.render(_RULING))
    That(code).equals(cli.EXIT_WRITTEN)
    That(_git(mtools, "rev-list", "--count", writer.REF).strip()).equals("1")


def test_a_record_that_does_not_parse_is_not_written_and_says_which_field(tmp_path: Path) -> None:
    """W4400: a refused record is exit 1, `NotWritten`, and never reads as written."""
    mtools, queue = _world(tmp_path)
    code, out, err = _run(queue, "not json")
    That(code).equals(cli.EXIT_NOT_WRITTEN)
    That(out).equals("")
    Having(err).contains("NotWritten: the record is refused: ")
    That(_git(mtools, "for-each-ref", "refs/host").strip()).equals("")


def test_a_queue_file_in_no_repository_is_not_written(tmp_path: Path) -> None:
    """W4400: with no git top to read, the command names that and writes nothing."""
    loose = tmp_path / "loose"
    loose.mkdir()
    queue = loose / "paths-forward.json"
    queue.write_text("{}\n", encoding="utf-8")
    code, out, err = _run(queue, records.render(_RULING))
    That(code).equals(cli.EXIT_NOT_WRITTEN)
    That(out).equals("")
    Having(err).contains("is not inside a git repository")


def test_a_repo_that_is_not_there_is_not_written_and_creates_nothing(tmp_path: Path) -> None:
    """W4400: the writer's own refusal comes through as NotWritten, and no directory appears."""
    _, queue = _world(tmp_path)
    ghost = records.Ruling(repo="ghost", card="github:W454", text="no such repository")
    code, out, err = _run(queue, records.render(ghost))
    That(code).equals(cli.EXIT_NOT_WRITTEN)
    That(out).equals("")
    Having(err).contains("NotWritten: ")
    holds(not (tmp_path / "ghost").exists())


def test_the_exit_codes_are_three_distinct_answers() -> None:
    """W4400: a caller that checks only the status tells written, not written and misuse apart."""
    That(len({cli.EXIT_WRITTEN, cli.EXIT_NOT_WRITTEN, cli.EXIT_USAGE})).equals(3)
    That(cli.EXIT_WRITTEN).equals(0)


def test_main_reads_the_record_from_standard_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4400: the entry point takes the argument list and standard input the way a shell gives."""
    mtools, queue = _world(tmp_path)
    monkeypatch.setattr("sys.stdin", io.StringIO(records.render(_RULING)))
    That(cli.main(["write", "--state", str(queue)])).equals(cli.EXIT_WRITTEN)
    Having(capsys.readouterr().out).contains("Written refs/host/marks ")
    That(_git(mtools, "rev-list", "--count", writer.REF).strip()).equals("1")


def test_main_does_not_wait_on_standard_input_for_a_call_it_does_not_understand(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4400: a usage error returns before the first read, so a typo never hangs on its pipe."""
    stdin = io.StringIO(records.render(_RULING))
    monkeypatch.setattr("sys.stdin", stdin)
    That(cli.main(["write"])).equals(cli.EXIT_USAGE)
    That(stdin.tell()).equals(0)
    Having(capsys.readouterr().err).contains("usage: mikemol-marks write --state")


def test_the_entry_passes_the_process_arguments_without_the_program_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4400: the console script's entry hands main sys.argv after the program name."""
    mtools, queue = _world(tmp_path)
    monkeypatch.setattr("sys.argv", ["mikemol-marks", "write", "--state", str(queue)])
    monkeypatch.setattr("sys.stdin", io.StringIO(records.render(_RULING)))
    That(cli.entry()).equals(cli.EXIT_WRITTEN)
    Having(capsys.readouterr().out).contains("Written refs/host/marks ")
    That(_git(mtools, "rev-list", "--count", writer.REF).strip()).equals("1")
