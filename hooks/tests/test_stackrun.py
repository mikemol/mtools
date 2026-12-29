# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses of a whole stack run: one gate, every commit pushed, a verdict each, or nothing lands.

W1162. ⚑ THE HOOK COUNTS ITS OWN RUNS into the real checkout, so "one gate for N commits" is read
from a file the gate wrote, not from the module. ⚑ THE REMOTE IS READ BACK from a bare repository.
The refusing hook is the control: a stack that landed anyway shows as a moved HEAD or remote.
"""

from __future__ import annotations

import io
import json
import os
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, holds, instance, needed

from mikemol.hooks import commit_kata as ck
from mikemol.hooks import commit_verdict, scratch, stackrun

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


_EXECUTABLE = 0o755
_PASSING = '#!/bin/sh\necho run >> "$MIKEMOL_REAL_ROOT/runs"\n'
_REFUSING = '#!/bin/sh\necho run >> "$MIKEMOL_REAL_ROOT/runs"\necho "gate says no" >&2\nexit 1\n'
_PUSH = "#!/bin/sh\ngit push origin HEAD:main\n"
# A gate that passes, then moves the git directory away and leaves a `.git` file naming nothing.
_BREAKS_GIT_DIR = (
    '#!/bin/sh\necho run >> "$MIKEMOL_REAL_ROOT/runs"\n'
    'mv "$MIKEMOL_REAL_ROOT/.git" "$MIKEMOL_REAL_ROOT/../kept.git"\n'
    'echo "not a pointer" > "$MIKEMOL_REAL_ROOT/.git"\n'
)


def _git(root: Path, *args: str) -> str:
    """Run the real git and fail loudly.

    Returns:
        git's stdout.

    """
    code, out = scratch.git_out(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            *args,
        ]
    )
    That(code).equals(0, out)
    return out


def _repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pre_commit: str) -> tuple[Path, Path]:
    """Build a pushed repository with the given pre-commit, a pushing post-commit, edits to a, b.

    Returns:
        the working repository's root and the bare remote's path.

    """
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    for key, value in {
        "GIT_CEILING_DIRECTORIES": str(tmp_path),
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
        "GIT_CONFIG_NOSYSTEM": "1",
        "HOME": str(tmp_path),
    }.items():
        monkeypatch.setenv(key, value)
    remote = tmp_path / "origin.git"
    remote.mkdir()
    _git(remote, "init", "--quiet", "--bare", "-b", "main")
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "--quiet", "-b", "main")
    for name in ("a.txt", "b.txt"):
        (root / name).write_text("original\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "--quiet", "-m", "first")
    _git(root, "remote", "add", "origin", str(remote))
    _git(root, "push", "--quiet", "origin", "HEAD:main")
    for hook_name, text in (("pre-commit", pre_commit), ("post-commit", _PUSH)):
        hook = root / ".git" / "hooks" / hook_name
        hook.write_text(text, encoding="utf-8")
        hook.chmod(_EXECUTABLE)
    (root / "a.txt").write_text("edited a\n", encoding="utf-8")
    (root / "b.txt").write_text("edited b\n", encoding="utf-8")
    return root, remote


def _items() -> list[stackrun.Item]:
    """Name the two commits asked for.

    Returns:
        the items: a.txt under W1, then b.txt under W2.

    """
    return [
        stackrun.Item("W1", "first card", "", ("a.txt",)),
        stackrun.Item("W2", "second card", "", ("b.txt",)),
    ]


def _run(root: Path, tmp_path: Path, flaked: list[Path] | None = None) -> tuple[int, list[str]]:
    """Run the stack with the real git; `flaked`, when given, collects each flake's git directory.

    Returns:
        the exit code and the lines written.

    """
    out = io.StringIO()

    def on_flake(git_dir: Path) -> bool:
        if flaked is None:
            return False
        flaked.append(git_dir)
        return True

    seams = stackrun.Seams(
        run=ck.run_git_in,
        namespace=tmp_path / "gate",
        message_of=lambda item: f"{item.subject}\n\nWaypoint: {item.waypoint}\n",
        published=lambda _sha: "PUSHED",
        flaked=on_flake,
    )
    code = stackrun.run_stack(root, _items(), out, seams)
    return code, out.getvalue().splitlines()


def test_a_stack_lands_with_one_gate_run_one_verdict_per_commit_and_the_remote_at_the_tip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two COMMITTED lines in order, the hook ran once, HEAD and origin both read the second sha."""
    root, remote = _repo(tmp_path, monkeypatch, _PASSING)
    code, lines = _run(root, tmp_path)
    That(code).equals(0)
    tip = _git(root, "rev-parse", "HEAD").strip()
    first = _git(root, "rev-parse", "HEAD^").strip()
    verdicts = [line for line in lines if line.startswith("COMMITTED")]
    That(verdicts).equals(
        [
            f"COMMITTED repo {first[:7]} first card [PUSHED]",
            f"COMMITTED repo {tip[:7]} second card [PUSHED]",
        ]
    )
    That((root / "runs").read_text(encoding="utf-8")).equals("run\n")
    That(_git(remote, "rev-parse", "main").strip()).equals(tip)


def test_a_refused_tip_lands_nothing_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control: the gate refuses, HEAD and the remote are where they were, the line says why."""
    root, remote = _repo(tmp_path, monkeypatch, _REFUSING)
    start = _git(root, "rev-parse", "HEAD").strip()
    code, lines = _run(root, tmp_path)
    That(code).equals(1)
    needed(
        any(line.startswith("REFUSED repo (rc=1)") and "nothing landed" in line for line in lines)
    )
    Having(lines).contains("gate says no")
    That(_git(root, "rev-parse", "HEAD").strip()).equals(start)
    That(_git(remote, "rev-parse", "main").strip()).equals(start)
    holds(not [line for line in lines if line.startswith("COMMITTED")])


def test_a_pass_on_a_tree_that_was_refused_is_named_a_flake_and_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2007: the same files, a refusing hook then a passing one: the second run says FLAKE."""
    root, _remote = _repo(tmp_path, monkeypatch, _REFUSING)
    code, lines = _run(root, tmp_path)
    That(code).equals(1)
    holds(not [line for line in lines if line.startswith("FLAKE")])
    (root / ".git" / "hooks" / "pre-commit").write_text(_PASSING, encoding="utf-8")
    code, lines = _run(root, tmp_path)
    That(code).equals(0)
    flake = [line for line in lines if line.startswith("FLAKE repo:")]
    That(len(flake)).equals(1)
    Having(flake[0]).contains("refused before")
    kept = (root / ".git" / "mtools" / "gate-verdicts.jsonl").read_text(encoding="utf-8")
    kinds = [line for line in kept.splitlines() if '"kind"' in line]
    That(['"refused"' in kinds[0], '"passed"' in kinds[1], '"flake"' in kinds[2]]).equals(
        [True] * 3
    )


def test_a_flake_tells_the_metric_seam_and_a_plain_pass_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2009: the seam is called once, with the repository's git directory, only on a flake.

    The controls are the first run (refused) and a clean pass on a tree never refused.
    """
    root, _remote = _repo(tmp_path, monkeypatch, _REFUSING)
    seen: list[Path] = []
    code, _lines = _run(root, tmp_path, seen)
    That((code, seen)).equals((1, []))
    (root / ".git" / "hooks" / "pre-commit").write_text(_PASSING, encoding="utf-8")
    code, _lines = _run(root, tmp_path, seen)
    That(code).equals(0)
    That(seen).equals([root / ".git"])
    (tmp_path / "clean").mkdir()
    clean, _other = _repo(tmp_path / "clean", monkeypatch, _PASSING)
    code, _lines = _run(clean, tmp_path / "clean", seen)
    That((code, len(seen))).equals((0, 1))


def test_a_tip_whose_declared_mutants_do_not_plant_is_refused_before_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lint's problems are printed, nothing lands, and the gate never runs (W1704)."""
    root, remote = _repo(tmp_path, monkeypatch, _PASSING)
    start = _git(root, "rev-parse", "HEAD").strip()
    seen: list[list[str]] = []

    def lint(snapshot: Path, dists: Sequence[str]) -> list[str]:
        seen.append([snapshot.name, *dists])
        return ["dist: M1: the pattern matches nothing in its scope"]

    out = io.StringIO()
    seams = stackrun.Seams(
        run=ck.run_git_in,
        namespace=tmp_path / "gate",
        message_of=lambda item: f"{item.subject}\n\nWaypoint: {item.waypoint}\n",
        published=lambda _sha: "PUSHED",
        lint=lint,
    )
    (root / "pkg").mkdir()
    (root / "pkg" / "a.txt").write_text("a\n", encoding="utf-8")
    items = [
        stackrun.Item("W1", "first card", "", ("pkg/a.txt",)),
        stackrun.Item("W2", "second card", "", ("b.txt",)),
    ]
    That(stackrun.run_stack(root, items, out, seams)).equals(1)
    lines = out.getvalue().splitlines()
    Having(lines).contains("dist: M1: the pattern matches nothing in its scope")
    needed(any(line.startswith("REFUSED repo (rc=1)") and "W1704" in line for line in lines))
    That([found[1:] for found in seen]).equals([["pkg"]])
    holds(not (root / "runs").exists())
    That(_git(root, "rev-parse", "HEAD").strip()).equals(start)
    That(_git(remote, "rev-parse", "main").strip()).equals(start)


def _refused_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, problems: list[str]) -> str:
    # The REFUSED line of a one-entry stack whose pre-gate lint says `problems`.
    root, _remote = _repo(tmp_path, monkeypatch, _PASSING)
    out = io.StringIO()
    seams = stackrun.Seams(
        run=ck.run_git_in,
        namespace=tmp_path / "gate",
        message_of=lambda item: f"{item.subject}\n\nWaypoint: {item.waypoint}\n",
        published=lambda _sha: "PUSHED",
        lint=lambda _snapshot, _dists: problems,
    )
    (root / "pkg").mkdir()
    (root / "pkg" / "a.txt").write_text("a\n", encoding="utf-8")
    items = [stackrun.Item("W1", "card", "", ("pkg/a.txt",))]
    That(stackrun.run_stack(root, items, out, seams)).equals(1)
    (line,) = (ln for ln in out.getvalue().splitlines() if ln.startswith("REFUSED"))
    return line


@pytest.mark.parametrize(
    ("problems", "by"),
    [
        (["types: expect: /checkout/expect/.venv/bin/mypy is missing"], "by types;"),
        (["mutants: pkg: M1: the pattern matches nothing"], "by mutants;"),
        (["mutants: p: M1", "types: p: bad", "mutants: p: M2"], "by mutants, types;"),
        (["pkg: a line no check named"], "by a check that names no kind;"),
    ],
    ids=["types", "mutants", "both-once-each", "unnamed"],
)
def test_the_refusal_names_the_check_that_refused_not_a_fixed_kind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, problems: list[str], by: str
) -> None:
    """W4111: a types refusal is not told as a mutants one, which misled stack64's reading."""
    line = _refused_line(tmp_path, monkeypatch, problems)
    Having(line).contains("was refused before the gate (W1704) " + by)
    Having(line).lacks("declares mutants")


def test_a_stack_file_is_read_and_a_malformed_one_is_named(tmp_path: Path) -> None:
    """A good file gives its items; a non-list and an entry without paths each say what is wrong."""
    good = tmp_path / "good.json"
    entries = [{"waypoint": "W1", "subject": "s", "body": "b", "paths": ["a"]}]
    good.write_text(json.dumps(entries), encoding="utf-8")
    That(stackrun.items_of(good)).equals([stackrun.Item("W1", "s", "b", ("a",))])
    bad = tmp_path / "bad.json"
    bad.write_text('{"waypoint": "W1"}', encoding="utf-8")
    Having(str(stackrun.items_of(bad))).contains("non-empty JSON list")
    bad.write_text('[{"waypoint": "W1", "subject": "s", "paths": []}]', encoding="utf-8")
    Having(str(stackrun.items_of(bad))).contains("entry 1 needs")


def test_an_entry_carries_its_cards_as_a_list_and_the_single_waypoint_still_parses(
    tmp_path: Path,
) -> None:
    """W4899: a folded entry lists its cards; a file without the key reads as the empty list."""
    path = tmp_path / "stack.json"
    base: dict[str, object] = {"waypoint": "W1", "subject": "s", "paths": ["a"]}

    def read(**extra: object) -> list[stackrun.Item] | str:
        entries: list[dict[str, object]] = [{**base, **extra}]
        path.write_text(json.dumps(entries), encoding="utf-8")
        return stackrun.items_of(path)

    listed = read(cards=["W2", "W3"])
    plain = read()
    instance(listed, list)
    instance(plain, list)
    That([item.cards for item in listed] if isinstance(listed, list) else []).equals([("W2", "W3")])
    That([item.cards for item in plain] if isinstance(plain, list) else []).equals([()])
    Having(str(read(cards="W2"))).contains("a list of string cards")
    Having(str(read(cards=[2]))).contains("a list of string cards")


def test_an_entry_whose_body_carries_a_tool_trailer_is_named_with_its_place(
    tmp_path: Path,
) -> None:
    """W1273: entry 2's body has a Waypoint: line, so the whole file is refused naming entry 2."""
    entries = [
        {"waypoint": "W1", "subject": "s", "body": "fine", "paths": ["a"]},
        {"waypoint": "W2", "subject": "s", "body": "text\nWaypoint: W2", "paths": ["b"]},
    ]
    path = tmp_path / "stack.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    reason = str(stackrun.items_of(path))
    Having(reason).contains("entry 2: the body's line 2 is a Waypoint trailer")
    entries[1]["body"] = "plain"
    path.write_text(json.dumps(entries), encoding="utf-8")
    instance(stackrun.items_of(path), list)


def test_an_entry_whose_subject_carries_a_tool_trailer_is_named_with_its_place(
    tmp_path: Path,
) -> None:
    """W2301: a subject of `Admission: r/1`, or one with a line break, refuses the whole file."""
    entries = [
        {"waypoint": "W1", "subject": "s", "paths": ["a"]},
        {"waypoint": "W2", "subject": "Admission: r/1", "paths": ["b"]},
    ]
    path = tmp_path / "stack.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    Having(str(stackrun.items_of(path))).contains("entry 2: the subject is an Admission trailer")
    entries[1]["subject"] = "title\nAdmission: r/1"
    path.write_text(json.dumps(entries), encoding="utf-8")
    Having(str(stackrun.items_of(path))).contains("entry 2: the subject is one line")
    entries[1]["subject"] = "plain"
    path.write_text(json.dumps(entries), encoding="utf-8")
    instance(stackrun.items_of(path), list)


def test_an_entry_whose_waypoint_forges_a_trailer_is_named_with_its_place(
    tmp_path: Path,
) -> None:
    """W2301 block 1: a waypoint with a line break and an Admission line is refused."""
    entries = [{"waypoint": "W1\nAdmission: forged/row", "subject": "s", "paths": ["a"]}]
    path = tmp_path / "stack.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    Having(str(stackrun.items_of(path))).contains("entry 1: the waypoint")


def _seams(tmp_path: Path, row: str | None) -> stackrun.Seams:
    """Build seams whose message is the subject and whose admission answers `row`.

    Returns:
        the seams.

    """
    return stackrun.Seams(
        run=ck.run_git_in,
        namespace=tmp_path,
        message_of=lambda item: f"{item.subject}\n\nWaypoint: {item.waypoint}\n",
        published=lambda _sha: "x",
        admission=lambda _items: row,
    )


_QUEUE = ".claude/paths-forward.json"


def test_an_admitted_stack_carries_the_trailer_once_on_the_first_entry_with_a_real_path(
    tmp_path: Path,
) -> None:
    """W2312: one exact line, not on a queue-only entry, not repeated on the later entries."""
    items = [
        stackrun.Item("W1", "queue first", "", (_QUEUE,)),
        stackrun.Item("W1", "the change", "", ("a.txt",)),
        stackrun.Item("W1", "and more", "", ("b.txt",)),
    ]
    entries = stackrun.entries_for(items, _seams(tmp_path, "nemik/W1660"))
    messages = [entry.message for entry in entries]
    Having(messages[0]).lacks("Admission:")
    needed(messages[1].endswith("Waypoint: W1\nAdmission: nemik/W1660\n"))
    Having(messages[2]).lacks("Admission:")


def test_a_stack_no_row_admits_gets_no_trailer_and_keeps_its_messages(tmp_path: Path) -> None:
    """The default and a None answer write nothing: the messages are exactly the tool's."""
    items = [stackrun.Item("W1", "the change", "", ("a.txt",))]
    plain = stackrun.entries_for(items, _seams(tmp_path, None))
    That(plain[0].message).equals("the change\n\nWaypoint: W1\n")
    That(plain[0].paths).equals(("a.txt",))


def test_an_admitted_stack_of_queue_files_alone_carries_no_trailer(tmp_path: Path) -> None:
    """With no entry that has a real path there is nothing to spend a row on."""
    items = [stackrun.Item("W1", "queue", "", (_QUEUE,))]
    entries = stackrun.entries_for(items, _seams(tmp_path, "nemik/W1660"))
    Having(entries[0].message).lacks("Admission:")


_NAMING = '#!/bin/sh\necho "lint: b.txt line 3 is wrong" >&2\nexit 1\n'


def test_the_refused_line_names_the_entry_whose_path_the_gate_printed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate names b.txt, so the second entry is blamed and the first is not."""
    root, _remote = _repo(tmp_path, monkeypatch, _NAMING)
    code, lines = _run(root, tmp_path)
    That(code).equals(1)
    refused = [line for line in lines if line.startswith("REFUSED")]
    That(len(refused)).equals(1)
    needed(refused[0].endswith("culprit: entry 2/2 (W2)"))


def test_a_gate_that_names_no_path_of_the_stack_is_unattributed_not_guessed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control: a refusal with no path in it blames nobody, and says so."""
    root, _remote = _repo(tmp_path, monkeypatch, _REFUSING)
    _code, lines = _run(root, tmp_path)
    refused = [line for line in lines if line.startswith("REFUSED")]
    needed(
        refused[0].endswith("culprit: unattributed (the failing check names no path in this stack)")
    )


def test_a_path_matches_exactly_as_a_trailing_path_or_inside_a_directory() -> None:
    """The three shapes count; a longer name that merely contains the path does not."""
    items = [
        stackrun.Item("W1", "s", "", ("src/a.py",)),
        stackrun.Item("W2", "s", "", ("docs/",)),
        stackrun.Item("W3", "s", "", ("c.txt",)),
    ]
    That(stackrun.culprits("error in src/a.py:3", items)).equals([0])
    That(stackrun.culprits("/gate/tree/src/a.py:9: failed", items)).equals([0])
    That(stackrun.culprits("docs/guide.md is empty", items)).equals([1])
    That(stackrun.culprits("see abc.txt and xc.txt", items)).equals([])
    That(stackrun.culprits("c.txt and src/a.py", items)).equals([0, 2])


_COUNT_LINES = 40
_SECTION = 12


def _output_with_a_section(counts: int, section: int) -> str:
    """Build gate output: per-dist counts, then the said-marker and a numbered section.

    Returns:
        the output text.

    """
    head = [f"/staged/dist{i}: {i} test functions, 0 finding(s)" for i in range(counts)]
    tail = [f"      failing line {i}" for i in range(section)]
    return "\n".join([*head, f"pre-commit: {stackrun.SAID}", "  --- the check", *tail])


def test_the_refusal_ends_on_the_failing_checks_own_lines_not_the_counts_above_them() -> None:
    """Forty count lines above a twelve-line section: the tail is the section alone."""
    shown = _output_with_a_section(_COUNT_LINES, _SECTION)
    tail = stackrun.refusal_tail(shown).splitlines()
    That(tail[0]).equals("  --- the check")
    That(tail[-1]).equals(f"      failing line {_SECTION - 1}")
    holds(not [line for line in tail if "test functions" in line])


def test_a_section_longer_than_the_measured_bound_keeps_its_last_lines() -> None:
    """The bound is a ceiling: a longer section is cut from the top, never from the end."""
    shown = _output_with_a_section(0, stackrun.SECTION_LINES + _SECTION)
    tail = stackrun.refusal_tail(shown).splitlines()
    That(len(tail)).equals(stackrun.SECTION_LINES)
    That(tail[-1]).equals(f"      failing line {stackrun.SECTION_LINES + _SECTION - 1}")


_SAYING = (
    "#!/bin/sh\n"
    'echo "pre-commit: the failing check(s) said:" >&2\n'
    'echo "  --- the check" >&2\n'
    'echo "      the cause" >&2\n'
    "exit 1\n"
)


def test_a_refused_stack_ends_on_the_failing_checks_lines_after_the_refused_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W1662: the REFUSED line is followed by the check's own section, so the verdict ends on it."""
    root, _remote = _repo(tmp_path, monkeypatch, _SAYING)
    code, lines = _run(root, tmp_path)
    That(code).equals(1)
    place = next(i for i, line in enumerate(lines) if line.startswith("REFUSED"))
    That(lines[place + 1 :]).equals(["  --- the check", "      the cause"])


def test_output_with_no_failing_section_adds_nothing() -> None:
    """The control: a refusal that printed no section gets no reprint."""
    holds(not stackrun.refusal_tail("gate says no\n"))
    holds(not stackrun.refusal_tail(""))


_FIRST = "11111111-2222-3333-4444-555555555555"
_LAST = "66666666-7777-8888-9999-aaaaaaaaaaaa"
_STREAMING = "Streaming build results to: http://127.0.0.1:31080/invocation/"
_BUILDING = (
    "#!/bin/sh\n"
    f'echo "INFO: {_STREAMING}{_FIRST}" >&2\n'
    f'echo "INFO: {_STREAMING}{_LAST}" >&2\n'
    'echo "gate says no" >&2\n'
    "exit 1\n"
)


def test_a_refused_stack_names_the_invocation_its_gate_stopped_at_beside_the_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4867: the last id the gate printed is on the REFUSED line and on a line of its own."""
    root, _remote = _repo(tmp_path, monkeypatch, _BUILDING)
    _code, lines = _run(root, tmp_path)
    (refused,) = (line for line in lines if line.startswith("REFUSED"))
    Having(refused).contains(f"BuildBuddy invocation {_LAST} (read it: mikemol-buildlog {_LAST}")
    Having(lines).contains(
        f"gate: BuildBuddy invocation {_LAST} (read it: mikemol-buildlog {_LAST} --failures)"
    )
    holds(_FIRST not in refused)


def test_a_refused_stack_whose_gate_printed_no_id_says_there_is_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control: no `invocation/<uuid>` line in the output is stated, not left to silence."""
    root, _remote = _repo(tmp_path, monkeypatch, _REFUSING)
    _code, lines = _run(root, tmp_path)
    (refused,) = (line for line in lines if line.startswith("REFUSED"))
    Having(refused).contains(stackrun.NO_INVOCATION)
    Having(lines).contains(f"gate: {stackrun.NO_INVOCATION}")


def test_a_passing_gate_prints_its_invocation_line_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4867: every gate run the lander starts names its invocation, landed or not."""
    passing = f'#!/bin/sh\necho "INFO: {_STREAMING}{_FIRST}" >&2\n'
    root, _remote = _repo(tmp_path, monkeypatch, passing)
    code, lines = _run(root, tmp_path)
    That(code).equals(0)
    Having(lines).contains(
        f"gate: BuildBuddy invocation {_FIRST} (read it: mikemol-buildlog {_FIRST} --failures)"
    )


def test_invocation_note_reads_the_last_id_and_names_none_for_none() -> None:
    """The pure reading: the last id wins; a text with no id gets the stated absence."""
    text = f"{_STREAMING}{_FIRST}\nthen {_STREAMING}{_LAST}\n"
    Having(stackrun.invocation_note(text)).contains(_LAST)
    holds(_FIRST not in stackrun.invocation_note(text))
    That(stackrun.invocation_note("no build here\n")).equals(stackrun.NO_INVOCATION)


def test_a_stack_the_landing_refuses_never_becomes_a_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2330 B1: the pace judged again at the landing refuses; HEAD does not move; rc is 1."""
    root, _remote = _repo(tmp_path, monkeypatch, _PASSING)
    before = _git(root, "rev-parse", "HEAD").strip()
    seams = stackrun.Seams(
        run=ck.run_git_in,
        namespace=tmp_path / "gate",
        message_of=lambda item: f"{item.subject}\n\nWaypoint: {item.waypoint}\n",
        published=lambda _sha: "PUSHED",
        landing_refusal=lambda _items: "behind its ratchet paydown",
    )
    out = io.StringIO()
    That(stackrun.run_stack(root, _items(), out, seams)).equals(1)
    Having(out.getvalue()).contains("refused at the landing: behind its ratchet paydown")
    That(_git(root, "rev-parse", "HEAD").strip()).equals(before)


def test_a_landing_refused_for_want_of_a_git_directory_is_not_committed_and_never_raced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """github:R1356: the gate leaves an unparseable `.git`; HEAD did not move and nothing raced.

    A RACED line tells a session to gate again, and the next gate meets the same refusal. The
    line is NOT COMMITTED with the cause, the exit is the one NOT COMMITTED uses everywhere, and
    the verdict log reads it as not committed.
    """
    root, remote = _repo(tmp_path, monkeypatch, _BREAKS_GIT_DIR)
    start = _git(root, "rev-parse", "HEAD").strip()
    code, lines = _run(root, tmp_path)
    kept = tmp_path / "kept.git"
    That(code).equals(ck.EXIT_NOT_COMMITTED)
    named = [line for line in lines if line.startswith("NOT COMMITTED repo:")]
    That(len(named)).equals(1)
    Having(named[0]).contains("cannot be found")
    Having(named[0]).contains(f"nothing landed, HEAD is still {start[:7]}")
    holds(not [line for line in lines if line.startswith(("RACED", "COMMITTED"))])
    That(commit_verdict.kind_of(named[0], code)).equals("NOT_COMMITTED")
    That(_git(kept, "rev-parse", "HEAD").strip()).equals(start)
    That(_git(remote, "rev-parse", "main").strip()).equals(start)


def test_the_stack_runs_exit_codes_are_the_ones_commit_kata_names() -> None:
    """github:R1357: NOT COMMITTED and RACED exit with the codes every other committer uses."""
    That(stackrun.EXIT_NOT_COMMITTED).equals(ck.EXIT_NOT_COMMITTED)
    That(stackrun.EXIT_RACED).equals(ck.EXIT_RACED)


def test_entries_for_builds_what_it_is_given_and_leaves_the_pace_to_its_callers(
    tmp_path: Path,
) -> None:
    """The pace is judged by run_stack and, per group, by the train, not by the builder."""
    seams = stackrun.Seams(
        run=ck.run_git_in,
        namespace=tmp_path,
        message_of=lambda item: item.subject,
        published=lambda _sha: "x",
        admission=lambda _items: "nemik/W1660",
        landing_refusal=lambda _items: "still refused",
    )
    entries = stackrun.entries_for([stackrun.Item("W1", "s", "", ("a.txt",))], seams)
    needed(entries[0].message.endswith("Admission: nemik/W1660\n"))
