# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The marksctl command: start and finish a run, fence's policy for the p99 guard, exit codes."""

import inspect
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import pytest
from mikemol.expect import Having, That, holds, instance
from mikemol.fence.reading import Fetch
from mikemol.marks import grant, guards, reader, records, writer
from mikemol.procrun.proc import Completed, capture

from mikemol.marksctl import cli

_COMMIT = "mikemol-commit"
_ROW = (
    '[[guard]]\nname = "NAME"\nreading = "promql"\nendpoint = "vmsingle-http"\n'
    "query = 'up'\nabove = 4.0\nsamples = 6\ninterval_s = 30\nsignal = \"SIGINT\"\n"
    'target = "bazel"\n'
)
_LOW = 0.5
_LIMIT = 4.0
_HIGH = 9.0
_USAGE = 2
_REFUSED = 3


def _git(where: Path, *args: str) -> str:
    argv = ["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@invalid", *args]
    done = capture(argv)
    That(done.returncode).equals(0)
    return done.stdout.strip()


def _host(argv: Sequence[str], input_text: str) -> Completed:
    # The host's outside tools as told: no bazel, an empty gate; git runs for real.
    if argv[0] == "pgrep":
        return Completed(list(argv), 1, "", "")
    if argv[0] == _COMMIT:
        return Completed(list(argv), 0, "[]", "")
    return writer.default_run(argv, input_text)


def _fetcher(value: float) -> Fetch:
    answer = {"status": "success", "data": {"result": [{"value": [0, str(value)]}]}}

    def fetch(url: str, timeout: float) -> object:
        holds(url.startswith("http://127.0.0.1:1/api/v1/query?"), url)
        holds(timeout > 0, "a timeout is set")
        return answer

    return fetch


@dataclass(frozen=True)
class _World:
    root: Path
    base: str
    word: str
    policy: Path
    env: Mapping[str, str]


def _world(tmp_path: Path, name: str = "kine-latency", origin_remote: bool = True) -> _World:
    origin = tmp_path / "origin.git"
    origin.mkdir()
    _git(origin, "init", "--bare", "-b", "main")
    root = tmp_path / "root"
    repo = root / "mtools"
    repo.mkdir(parents=True)
    _git(repo, "init", "-b", "main")
    (repo / ".claude").mkdir()
    (repo / ".claude" / "paths-forward.json").write_text("{}")
    _git(repo, "commit", "--allow-empty", "-m", "base")
    _git(repo, "remote", "add", "origin", str(origin))
    _git(repo, "push", "origin", "main")
    base = _git(repo, "rev-parse", "HEAD")
    tree = _git(repo, "rev-parse", "refs/heads/main^{tree}")
    entries = (records.Entry("W4573", base),)
    draft = grant.Draft(
        "mtools", "W4573", "refs/heads/main", tree, "mtools", base, entries, ("pre_gate", "gate")
    )
    tools = guards.Tools(_COMMIT, lambda: _LOW, _LIMIT)
    granted = instance(grant.grant(root, draft, tools, _host), writer.Written)
    if not origin_remote:
        _git(repo, "remote", "remove", "origin")
    policy = tmp_path / "guards.toml"
    policy.write_text(_ROW.replace("NAME", name))
    endpoints = tmp_path / "endpoints.json"
    endpoints.write_text('{"vmsingle-http": "http://127.0.0.1:1"}')
    return _World(root, base, granted.commit, policy, {"MIKEMOL_ENDPOINTS": str(endpoints)})


def _start_argv(world: _World, run: str = "pre_gate", ref: str = "refs/heads/main") -> list[str]:
    return [
        "start",
        *("--root", str(world.root), "--repo", "mtools", "--run", run),
        *("--ref", ref, "--commit", _COMMIT),
        *("--entry", f"W4573={world.base}", "--policy", str(world.policy)),
    ]


def _finish_argv(world: _World, status: str, run: str = "pre_gate") -> list[str]:
    return [
        "finish",
        *("--root", str(world.root), "--repo", "mtools", "--run", run),
        *("--word", world.word, "--status", status),
    ]


def _words(line: str) -> list[str]:
    return line.split()


def _answer(capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    seen: object = json.loads(capsys.readouterr().out)
    return cast("dict[str, object]", seen)


def _refusal(capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
    return cast("dict[str, dict[str, str]]", _answer(capsys))["refused"]


def _run_marks(world: _World) -> list[records.RunMark]:
    read = instance(reader.read(world.root, "mtools", 64), reader.Listed)
    found = [mark.record for mark in read.marks if isinstance(mark, reader.Mark)]
    return [m for m in found if isinstance(m, records.RunMark)]


def _runs(world: _World) -> list[tuple[str, str]]:
    return [(m.run, m.status) for m in _run_marks(world)]


def _main(argv: Sequence[str], world: _World, value: float = _LOW) -> int:
    return cli.main(argv, world.env, _fetcher(value), _host)


def test_start_writes_the_started_mark_and_prints_it_as_one_json_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4573: every check clear writes started for the word and run, answered as JSON, exit 0."""
    world = _world(tmp_path)
    That(_main(_start_argv(world), world)).equals(0)
    That(_answer(capsys)).equals(
        {
            "started": {
                "repo": "mtools",
                "run": "pre_gate",
                "submit": [world.base],
                "word": world.word,
            }
        }
    )
    That(_runs(world)).equals([("pre_gate", "started")])


def test_the_tree_and_base_are_read_from_git_so_a_wrong_ref_or_a_missing_origin_refuses(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4573: a ref with no tree and a repository with no origin are refusals naming submit."""
    world = _world(tmp_path)
    That(_main(_start_argv(world, ref="refs/heads/nothing"), world)).equals(_REFUSED)
    refused = _refusal(capsys)
    That(refused["field"]).equals("submit")
    Having(refused["why"]).contains("has no tree to read")
    (tmp_path / "again").mkdir()
    other = _world(tmp_path / "again", origin_remote=False)
    That(_main(_start_argv(other), other)).equals(_REFUSED)
    Having(_refusal(capsys)["why"]).contains("origin main could not be read")
    That(_runs(world) + _runs(other)).equals([])


def test_a_policy_that_is_absent_wrong_or_without_a_kine_row_refuses_naming_policy(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4573: the p99 guard is never off: three bad policies are refused and nothing is written."""
    world = _world(tmp_path)
    world.policy.write_text(_ROW.replace("NAME", "disk-latency"))
    That(_main(_start_argv(world), world)).equals(_REFUSED)
    Having(_refusal(capsys)["why"]).contains("has no kine-latency row")
    world.policy.write_text("this is [not toml")
    That(_main(_start_argv(world), world)).equals(_REFUSED)
    Having(_refusal(capsys)["why"]).contains("the guard policy is wrong")
    world.policy.unlink()
    That(_main(_start_argv(world), world)).equals(_REFUSED)
    That(_refusal(capsys)).equals(
        {"field": "policy", "why": "the guard policy file does not exist"}
    )
    That(_runs(world)).equals([])


def test_the_policy_comes_from_the_flag_or_else_the_environment(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4573: with no --policy the file named by the guard environment variable is read."""
    world = _world(tmp_path)
    flagless = _start_argv(world)[:-2]
    missing = {**world.env, "MIKEMOL_GUARDS": str(tmp_path / "nowhere.toml")}
    That(cli.main(flagless, missing, _fetcher(_LOW), _host)).equals(_REFUSED)
    Having(_refusal(capsys)["why"]).contains("does not exist")
    named = {**world.env, "MIKEMOL_GUARDS": str(world.policy)}
    That(cli.main(flagless, named, _fetcher(_LOW), _host)).equals(0)


def test_the_policy_flag_beats_the_host_default_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4573: the flag file says 4.0 and the home default says 1.0; a p99 of 2.0 starts."""
    world = _world(tmp_path)
    home = tmp_path / "home"
    (home / ".config" / "mikemol").mkdir(parents=True)
    (home / ".config" / "mikemol" / "guards.toml").write_text(
        _ROW.replace("NAME", "kine-latency").replace("4.0", "1.0")
    )
    monkeypatch.setenv("HOME", str(home))
    flagless = _start_argv(world)[:-2]
    That(_main(flagless, world, _LOW * 4)).equals(_REFUSED)
    Having(_refusal(capsys)["why"]).contains("limit 1.00s")
    That(_main(_start_argv(world), world, _LOW * 4)).equals(0)


def test_the_limit_is_the_policy_row_above_and_a_p99_at_it_holds_the_start(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4573: the policy says 4.0; a p99 of 9.0 or exactly 4.0 refuses, just under starts."""
    world = _world(tmp_path)
    for value in (_HIGH, _LIMIT):
        That(_main(_start_argv(world), world, value)).equals(_REFUSED)
        refused = _refusal(capsys)
        That(refused["field"]).equals("guard kine_p99")
    That(_runs(world)).equals([])
    That(_main(_start_argv(world), world, _LIMIT - 0.01)).equals(0)


def test_a_policy_row_with_another_limit_moves_the_limit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4573: the limit is read from the row, never typed here: above = 1.0 refuses 2.0."""
    world = _world(tmp_path)
    world.policy.write_text(_ROW.replace("NAME", "kine-latency").replace("4.0", "1.0"))
    That(_main(_start_argv(world), world, _LOW * 2 + 1)).equals(_REFUSED)
    Having(_refusal(capsys)["why"]).contains("limit 1.00s")


def test_finish_writes_passed_and_a_second_finish_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4573: finish prints the written commit, and a run already finished is refused."""
    world = _world(tmp_path)
    That(_main(_start_argv(world), world)).equals(0)
    capsys.readouterr()
    That(_main(_finish_argv(world, "passed"), world)).equals(0)
    written = _answer(capsys)["written"]
    holds(isinstance(written, str) and len(written) == len(world.word), "a full commit id")
    That(_runs(world)).equals([("pre_gate", "passed"), ("pre_gate", "started")])
    That([m.submit for m in _run_marks(world)]).equals([(world.base,), (world.base,)])
    That(_main(_finish_argv(world, "failed"), world)).equals(_REFUSED)
    That(_refusal(capsys)["field"]).equals("run")


def test_a_finish_with_a_bad_status_or_no_start_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4573: only passed or failed, and only for a started run, both as refusals with exit 3."""
    world = _world(tmp_path)
    That(_main(_finish_argv(world, "passed"), world)).equals(_REFUSED)
    Having(_refusal(capsys)["why"]).contains("not started")
    That(_main(_finish_argv(world, "started"), world)).equals(_REFUSED)
    That(_refusal(capsys)["field"]).equals("status")


def test_a_bad_command_line_is_a_message_on_stderr_and_exit_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4573: no verb, a wrong verb, an unknown option, a missing value or flag, a bad entry."""
    world = _world(tmp_path)
    full = _start_argv(world)
    cases = [
        ("the verbs are start and finish", []),
        ("not 'stop'", ["stop"]),
        ("unknown option --nope", ["start", "--nope", "1"]),
        ("--repo has no value", ["start", "--repo"]),
        ("start needs --root", ["start", "--repo", "mtools"]),
        ("--entry is CARD=SHA", [*full, "--entry", "W1"]),
        ("--entry is CARD=SHA, not 'W1='", [*full, "--entry", "W1="]),
        ("--entry is CARD=SHA, not '=abc'", [*full, "--entry", "=abc"]),
        ("finish needs --status", _finish_argv(world, "passed")[:-2]),
        ("unknown option --submit", [*_finish_argv(world, "passed"), "--submit", world.base]),
    ]
    for message, argv in cases:
        That(_main(argv, world)).equals(_USAGE)
        Having(capsys.readouterr().err).contains(message)
    That(_runs(world)).equals([])


def test_a_start_names_every_missing_flag() -> None:
    """W4573: the message lists each missing required flag and the missing entry together."""
    parsed = cli.parse_start(["--root", "r"])
    Having(instance(parsed, str)).contains("--repo, --run, --ref, --commit, --entry")
    ok = cli.parse_start(_words("--root r --repo a --run b --ref c --commit d --entry W1=x"))
    That(instance(ok, cli.StartArgs).policy).equals("")
    That(instance(ok, cli.StartArgs).entries).equals((records.Entry("W1", "x"),))
    two = cli.parse_start(
        _words("--root r --repo a --run b --ref c --commit d --entry W1=x --entry W2=y")
    )
    That([e.card for e in instance(two, cli.StartArgs).entries]).equals(["W1", "W2"])
    both = cli.parse_finish(_words("--root r --repo a --run b --word w --status passed"))
    That(instance(both, cli.FinishArgs).word).equals("w")
    also = cli.parse_finish(["--root", "r"])
    Having(instance(also, str)).contains("--repo, --run, --word, --status")
    That(sorted(inspect.signature(cli.FinishArgs).parameters)).equals(
        ["repo", "root", "run", "status", "word"]
    )
