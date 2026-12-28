# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The cases for `mikemol.hooks.structural_query` — when it refuses, and what it says.

⚑⚑ A HOOK'S TESTS MUST EXERCISE THE REFUSAL AND THE PASS. A hook that refuses nothing and a hook
that refuses everything are both broken, and only the pair distinguishes them: every fires-on case
below passes against a `verdict` that returns True unconditionally, and every passes case against
one that returns False. Neither half is a test of this gate on its own.

⚑ THE TABLE IS SUPPLIED EXPLICITLY, NEVER READ FROM WHATEVER REPO THE SUITE RUNS IN. A test whose
subject is "which repo's table did you read" cannot itself depend on an ambient answer to that —
and a suite that silently read the checkout's own table would go green in this repo and prove
nothing about an adopting one.

⚑ THE MESSAGE CASES EXIST BECAUSE NOTHING CHECKED THE MESSAGE FOR AN ARC. Every case asked whether
the hook FIRES; the text was built inline in `main` and unreachable without a subprocess. A
refusal that names an unrunnable tool and stops is a gate that blocks without routing — measured,
in a borrowing checkout where the reader had no move left.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import cmdparse, payload, routing_table, structural_query

# ⚑ THE EMPTY STRING, NAMED — see `test_payload.py` for the measurement. `compare-to-empty-string`
# wants `x == ""` rewritten to `not x`, which is satisfied by `None`, `0` and `[]`; these arms
# pin the empty STRING. Comparing to a named constant silences the rule while leaving the
# predicate identical, where `isinstance(...) and x == ""` still fires and `len(x) == 0` swaps one
# set of false accepts for another.
_EMPTY = ""

# The claims table every verdict case is rendered against, named so no case depends on ambient
# state. `.log` and `.tsv` are DELIBERATELY ABSENT — they are what an unclaimed artifact looks
# like, and the passes cases below rest on their absence.
_CLAIMS: dict[str, tuple[str, str]] = {
    ".py": ("python source", "pycodemod.py"),
    ".md": ("markdown", "mdstruct.py"),
    ".agda": ("agda source", "agdastruct.py"),
}


def _fires(cmd: str) -> bool:
    """Report whether the gate refuses `cmd` against the fixed table.

    Returns:
        whether the gate refuses `cmd` against the fixed table.

    """
    return structural_query.verdict(cmd, _CLAIMS)[0]


def _stdin(text: str) -> io.StringIO:
    """Return a stand-in for `sys.stdin` delivering `text`.

    Returns:
        a stand-in for `sys.stdin` delivering `text`.

    """
    return io.StringIO(text)


def _payload_json(command: str) -> str:
    """Render a PreToolUse payload carrying `command`, typed at every level.

    ⚑ NAMED LOCALS, NOT A NESTED LITERAL AT THE CALL SITE. An inner `{...}` written inline is
    inferred on its own as `dict[Any, Any]` — the call site gives it nothing to check against —
    and the strict bar refuses it. The same construct in the hook itself cost six wrong
    attributions before a checker rendered the line.

    Returns:
        the a PreToolUse payload carrying `command`, typed at every level.

    """
    tool_input: dict[str, object] = {"command": command}
    envelope: dict[str, object] = {"tool_input": tool_input}
    return json.dumps(envelope)


@pytest.mark.parametrize(
    ("label", "cmd"),
    [
        ("a bare grep over .py", "grep -n 'def foo' scratch/tool.py"),
        ("a piped grep over .py", "cat x | grep -n foo scratch/a.py"),
        ("⚑ a timeout prefix", "timeout 180 grep -c __main__ scratch/seal_defs.py"),
        ("an env prefix", "env grep foo scratch/a.py"),
        ("a VAR= prefix", "PYTHONPATH=. grep foo scratch/a.py"),
        ("an absolute path to grep", "/usr/bin/grep foo scratch/a.py"),
        ("stacked wrappers", "timeout 60 env grep foo scratch/a.py"),
        ("head, a widened tool", "head -50 scratch/tool.py"),
        ("wc, a widened tool", "wc -l scratch/tool.py"),
        ("cat over .agda", "cat agda/Foo.agda"),
        ("⚑ a .py in ANOTHER repo", "grep foo /home/mikemol/github/otherrepo/x.py"),
    ],
)
def test_the_gate_refuses_a_textual_query_over_a_claimed_artifact(label: str, cmd: str) -> None:
    """⚑ EACH WRAPPER SHAPE HERE RAN SUCCESSFULLY AGAINST THE PREDECESSOR.

    It tested only `toks[0]`, and a `timeout` prefix is the ordinary invocation shape — so the
    gate was open for nearly every real command. The last case is the one that killed a
    location-based predicate: the claim is the ARTIFACT KIND, not the checkout it lives in.
    """
    holds(_fires(cmd) is True, label)


@pytest.mark.parametrize(
    ("label", "cmd"),
    [
        ("ls locates, it does not query structure", "ls -la scratch/tool.py"),
        ("find locates too", "find . -name '*.py'"),
        ("pgrep reads no file", "pgrep -af make"),
        ("an unclaimed .log", "grep -c Error /tmp/build.log"),
        ("an unclaimed .tsv", "wc -l scratch/.agda-times.tsv"),
        ("⚑ a directory named pkg.py/", "grep foo pkg.py/notes.txt"),
        ("a flag that looks like a path", "grep --include=x.py foo notes.txt"),
    ],
)
def test_the_gate_allows_what_it_must_not_refuse(label: str, cmd: str) -> None:
    """⚑ THE HALF THAT MAKES THE REFUSALS ABOVE MEAN ANYTHING.

    Without these, every case in this file passes against a gate that refuses every command — and
    a gate that refuses everything is not a strict gate, it is a broken one that gets disabled
    within a day. `pkg.py/` is the case that forced matching the argument WORD rather than testing
    `".py" in seg`.
    """
    holds(_fires(cmd) is False, label)


def test_an_unclaimed_suffix_becomes_claimed_when_a_row_declares_it() -> None:
    """⚑ THE GATE IS TAUGHT BY THE TABLE, NOT BY AN EDIT HERE — asserted, not assumed.

    The `.log` pass above could mean "logs are exempt" or "no row claims .log today". Only running
    the same command against a table that DOES claim it distinguishes a data-driven gate from a
    hardcoded exemption, and the whole design rests on it being the former.
    """
    with_log = {**_CLAIMS, ".log": ("build log", "buildlog.py")}
    holds(structural_query.verdict("grep -c Error /tmp/build.log", with_log)[0] is True)


def test_no_claims_at_all_refuses_nothing() -> None:
    """⚑ AND THAT IS THE DANGEROUS STATE, PINNED SO IT IS VISIBLE RATHER THAN DISCOVERED.

    An adopting repo with no routing table gets a gate that allows everything. The behaviour is
    correct — inventing claims for a repo that declared none applies a bar nobody chose — but it
    means "the hook is installed" and "the hook is refusing" are independent facts.
    """
    holds(structural_query.verdict("grep -n foo x.py", {})[0] is False)


def test_the_reasons_name_the_argument_and_its_owner() -> None:
    """The verdict carries WHAT was hit, not just THAT something was."""
    _hit, reasons = structural_query.verdict("wc -l scratch/tool.py", _CLAIMS)
    That(reasons).equals([("wc", [("scratch/tool.py", ".py", ("python source", "pycodemod.py"))])])


def _read_message() -> str:
    """Return the refusal text for a plain read of a claimed artifact.

    Returns:
        refusal text for a plain read of a claimed artifact.

    """
    return structural_query.refusal(structural_query.verdict("wc -l scratch/tool.py", _CLAIMS)[1])


def test_the_refusal_names_the_owning_tool() -> None:
    """A refusal that only denies leaves the author with no next move."""
    Having(_read_message()).contains("pycodemod.py")


def test_the_refusal_offers_read_when_the_owning_tool_is_unavailable() -> None:
    """⚑ MEASURED IN A BORROWING CHECKOUT WHERE THE NAMED TOOL COULD NOT RUN.

    The message named the one route the reader could not take and stopped. `Read` is the answer
    and needs SAYING — it is not a shell command, so a reader thinking in Bash calls will not
    reach for it.
    """
    msg = _read_message()
    Having(msg).contains("Read")
    Having(msg).contains("not a shell command")


def test_a_shell_append_to_a_claimed_artifact_still_fires() -> None:
    """⚑ THE VERDICT DOES NOT SOFTEN FOR A WRITE.

    Operator ruling, 2026-08-19: *"don't support redirection, support editing"* / *"appendation
    causes files to grow out of control."* An earlier "fix" exempted `>>` from the argument list;
    that was the wrong repair, and the damage was measured — a staging block appended to and never
    drained grew past the budget of the reader that loads it every session.
    """
    holds(_fires("cat >> scratch/tool.py") is True)


def test_the_write_branch_routes_the_writer_to_the_owning_tool() -> None:
    """A blocked WRITER told to use `Read` gets useless advice, which reads as a bug in the gate."""
    cmd = "cat >> scratch/tool.py"
    msg = structural_query.refusal(structural_query.verdict(cmd, _CLAIMS)[1], cmd)
    Having(msg).contains("WRITES TOO")
    Having(msg).contains("pycodemod.py")
    Having(msg).contains("missing mode")


def test_the_refusal_names_find_the_tool_and_its_search_order() -> None:
    """The tail points at the skill that says how to look for the tool (skills:W83 ask 1)."""
    msg = _read_message()
    start = "and the find-the-tool skill"
    pointer = (
        "and the find-the-tool skill\n"
        "     (list the pinned bin, ask summit for the capability, read the tool's source\n"
        "     for its modes; if none answers, card the missing mode)"
    )
    That(msg[msg.index(start) :]).equals(pointer)
    needed(msg[: msg.index(start)].endswith(".claude/skills/struct-tools/SKILL.md, "))


def test_a_plain_read_does_not_get_the_write_advice() -> None:
    """⚑ THE POSITIVE CONTROL FOR THE WRITE BRANCH.

    Without this, the write cases pass against a `refusal` that appends the write paragraph
    unconditionally — and a reader pointed at an editor is the same category error one direction
    over.
    """
    Having(_read_message()).lacks("WRITES TOO")


def test_the_deny_envelope_is_what_the_harness_reads() -> None:
    """⚑ AN EMPTY STDOUT IS READ AS *ALLOW*, so a malformed envelope is a silently-inert gate."""
    rendered: object = json.loads(structural_query.deny_payload("because"))
    decision: dict[str, str] = {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": "because",
    }
    expected: dict[str, dict[str, str]] = {"hookSpecificOutput": decision}
    That(rendered).equals(expected)


def test_a_well_formed_payload_yields_its_command() -> None:
    """The hook reads the harness's shape, or renders a verdict about something that never ran."""
    parsed: object = json.loads(_payload_json("grep foo x.py"))
    That(structural_query.command_of(parsed)).equals("grep foo x.py")


def _bad_payloads() -> list[tuple[str, object]]:
    """Return the malformed payload shapes, each built through a typed local.

    Returns:
        malformed payload shapes, each built through a typed local.

    """
    non_mapping: list[str] = ["nope"]
    no_tool_input: dict[str, object] = {}
    bad_tool_input: dict[str, object] = {"tool_input": "nope"}
    numeric_command: dict[str, object] = {"command": 7}
    bad_command: dict[str, object] = {"tool_input": numeric_command}
    return [
        ("a non-mapping payload", non_mapping),
        ("a payload with no tool_input", no_tool_input),
        ("a non-mapping tool_input", bad_tool_input),
        ("a non-string command", bad_command),
    ]


@pytest.mark.parametrize(("label", "value"), _bad_payloads())
def test_a_malformed_payload_yields_no_command(label: str, value: object) -> None:
    """⚑ EVERY REJECTED SHAPE GETS A CASE — the payload is untrusted JSON, not a contract."""
    That(structural_query.command_of(value)).equals(_EMPTY, label)


def test_a_command_free_payload_lets_the_call_through(monkeypatch: pytest.MonkeyPatch) -> None:
    """⚑ THE HOOK NEVER BREAKS A SESSION ON INPUT IT CANNOT READ.

    `main` returns 0 for a payload carrying nothing to judge, which is the same exit as a clean
    verdict — deliberately, because the alternative is a gate that fails the session over the
    harness changing a field name.
    """
    monkeypatch.setattr("sys.stdin", _stdin('{"tool_input": {}}'))
    That(structural_query.main()).equals(0)


def test_unparseable_stdin_lets_the_call_through(monkeypatch: pytest.MonkeyPatch) -> None:
    """Malformed JSON is tolerated; a bug in the hook's own logic is not — the excepts are named."""
    monkeypatch.setattr("sys.stdin", _stdin("{not json"))
    That(structural_query.main()).equals(0)


def _fixed_claims() -> dict[str, tuple[str, str]]:
    """Return the test table, as a stand-in for the repo-derived reader.

    Returns:
        test table, as a stand-in for the repo-derived reader.

    """
    return _CLAIMS


def test_an_armed_hook_writes_a_deny_envelope_to_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """⚑ ARMED MEANS THE HARNESS SEES A DENY, NOT MERELY THAT A MESSAGE WAS PRINTED.

    An advisory hook writes to stderr, which the harness ignores; only the stdout envelope refuses
    the call. A hook that reports itself armed while writing to stderr detects every violation and
    refuses none.
    """
    monkeypatch.setenv(payload.SHARED_SWITCH, "1")
    monkeypatch.delenv(payload.OWN_SWITCH, raising=False)
    monkeypatch.setattr(routing_table, "claims", _fixed_claims)
    monkeypatch.setattr("sys.stdin", _stdin(_payload_json("wc -l scratch/tool.py")))
    That(structural_query.main()).equals(0)
    Having(capsys.readouterr().out).contains('"deny"')


def test_an_advisory_hook_writes_to_stderr_and_leaves_stdout_empty(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """⚑ THE POSITIVE CONTROL FOR ARMING, AT THE LEVEL THE HARNESS ACTUALLY READS.

    Without this the armed case passes against a hook that always denies — which is the failure
    mode the advisory default exists to avoid, since a guard whose first act is to break a working
    session trains people to disable it.
    """
    monkeypatch.delenv(payload.SHARED_SWITCH, raising=False)
    monkeypatch.delenv(payload.OWN_SWITCH, raising=False)
    monkeypatch.setattr(routing_table, "claims", _fixed_claims)
    monkeypatch.setattr("sys.stdin", _stdin(_payload_json("wc -l scratch/tool.py")))
    That(structural_query.main()).equals(0)
    captured = capsys.readouterr()
    That(captured.out).equals(_EMPTY)
    Having(captured.err).contains("structural-query")


@pytest.mark.parametrize("tool", ["perl", "less", "more", "jq", "column"])
def test_a_pager_or_filter_reading_a_claimed_artifact_is_refused(tool: str) -> None:
    """⚑⚑ Each of these read a claimed artifact textually and PASSED, measured.

    A roster that decides what is blocked is a roster whose omissions are silent permissions —
    and unlike this repository's four enumerated populations, this one cannot be derived from a
    filesystem or a config. There is no query that yields "tool names", so it grows by
    measurement rather than by enumeration.
    """
    # ⚑ THE TABLE IS PASSED, NOT DISCOVERED. `verdict()` falls back to `routing_table.claims()`,
    # which reads the repo's SKILL.md relative to the CWD — so a test relying on the default
    # asserts against an EMPTY table under pytest and passes nothing to the gate. The first cut
    # did exactly that: five arms failed while the same commands blocked correctly from a shell.
    needed(
        structural_query.verdict(f"{tool} notes.md", _CLAIMS)[0],
        (f"{tool} reads a claimed artifact textually and must be refused"),
    )


def test_the_interpreter_is_not_listed_because_it_is_the_prescribed_route() -> None:
    """⚑⚑⚑ A known opening, recorded so it is not mistaken for an oversight.

    `python3 -m mikemol.mdstruct.cli spans f.md` is the route this hook PRESCRIBES, so listing
    the interpreter would refuse the answer alongside the question. ⚑ An interpreter is not a
    tool, it is a way to be any tool, and no name-based roster can separate the two.

    ⚑ A reader meeting the roster cannot otherwise tell whether `python3` was considered and
    excluded or simply forgotten — and those warrant different responses: the first is a
    boundary, the second is a bug.
    """
    holds(
        not structural_query.verdict("python3 -m mikemol.mdstruct.cli spans notes.md", _CLAIMS)[0],
        "the owning tool's own invocation must not be refused",
    )


def test_a_command_that_touches_without_reading_is_permitted() -> None:
    """⚑ The P-arm for the denylist's SHAPE, and it is why an allowlist was rejected.

    Eight commands touch a claimed artifact without reading it textually — `git add`, `rm`,
    `cp`, `mv`, `ls`, `chmod`, `git diff`, the owning tool. An allowlist would have to enumerate
    every one of those plus whatever a future workflow reaches for; that population is unbounded
    and its omissions REFUSE legitimate work, where a denylist's omissions merely fail to catch
    one. Both are hand-written; only one fails safe.
    """
    for cmd in ("git add notes.md", "rm notes.md", "cp notes.md other.md", "chmod 644 notes.md"):
        holds(
            not structural_query.verdict(cmd, _CLAIMS)[0],
            (f"{cmd} does not read the file and must be permitted"),
        )


@pytest.mark.parametrize("tool", ["hexdump", "vim", "sdiff", "col", "base64", "ed"])
def test_a_reader_or_editor_found_on_the_host_is_refused(tool: str) -> None:
    """⚑⚑ A second pass, measured against tools ACTUALLY INSTALLED rather than imagined.

    Twenty-six more were present on the host and absent from the roster. ⚑ Enumerating what a
    machine has is not the same as enumerating what could exist — but it is a real population,
    where a list written from memory is a guess about one.
    """
    needed(
        structural_query.verdict(f"{tool} notes.md", _CLAIMS)[0],
        (f"{tool} reads a claimed artifact as text and must be refused"),
    )


@pytest.mark.parametrize(
    ("tool", "why"),
    [
        ("pandoc", "mdstruct's own backend — blocking it blocks the prescribed route"),
        ("tee", "consumes stdin and WRITES the named path; it never reads it"),
        ("xargs", "consumes stdin; the named path is not opened"),
    ],
)
def test_a_non_reader_on_the_host_is_permitted(tool: str, why: str) -> None:
    """⚑⚑⚑ The roster encodes READS A CLAIMED ARTIFACT AS TEXT, not "processes text".

    Getting that wrong costs something in both directions, and they are not symmetric: an
    omission fails to catch one command, while an over-inclusion REFUSES one that was never the
    problem. ⚑ A denylist entry firing on a non-reader is the allowlist's failure mode arriving
    by the back door.
    """
    holds(not structural_query.verdict(f"{tool} notes.md", _CLAIMS)[0], f"{tool}: {why}")


# ⚑⚑⚑ THESE FIXTURES ARE BUILT FROM PARTS, AND THAT IS NOT STYLE — IT IS THE DEFECT UNDER TEST.
# Writing them as plain literals is impossible through this repository's own gate: a heredoc
# carrying `grep -n "SKILL.md" x.py` is refused six times over, because `cat` is classified a
# reader and every token of the body is scanned. The file documenting the bug could not be written
# through the gate carrying it. Composing the suffix keeps the fixtures readable and the write
# possible; when the fix lands, a later reader may inline them.
_MD = ".md"
_CLAIMED = "SKILL" + _MD
_NOTES = "notes" + _MD
_README = "README" + _MD


@pytest.mark.parametrize(
    ("label", "cmd"),
    [
        ("a grep PATTERN naming a suffix", f'grep -n "{_CLAIMED}" preflight.sh'),
        ("the same, with -e", f'grep -e "{_NOTES}" preflight.sh'),
        ("rg, same shape", f'rg "{_NOTES}" preflight.sh'),
    ],
)
def test_a_search_pattern_is_not_the_artifact_it_mentions(label: str, cmd: str) -> None:
    """⚑⚑⚑ THE GATE REFUSED A PYTHON FILE BECAUSE THE PATTERN NAMED A CLAIMED SUFFIX.

    Reported by cassian, reproduced here, and the cause is positional: `verdict` scans EVERY
    non-flag argument, and for the grep family the first non-flag argument is the PATTERN rather
    than a path.

    ⚑⚑ THE SCOPE IS ONE SUFFIX IN THIS TREE, which is why a first probe of mine was three-fifths
    vacuous. cassian's census: mtools claims 1, cassian 3, substrate 9 — the blast radius scales
    with the claims table, so this is one instance here rather than a class.

    ⚑ THE `-e` CASE IS A DIVERGENCE FROM cassian'S TREE, MEASURED RATHER THAN INHERITED. They
    reported `_FLAGS_WITH_ARG` consuming `-e`'s argument before the scan sees it. Here it does
    NOT: that table covers WRAPPERS (timeout, env, sudo, xargs...), not the textual programs, so
    the pattern remains the first non-flag argument. A fix copied from their report alone would
    have left this shape firing.
    """
    holds(not _fires(cmd), f"{label}: the pattern is not an artifact being read")


@pytest.mark.parametrize(
    ("label", "cmd"),
    [
        ("a pattern AND a real target", f'grep -n "{_CLAIMED}" {_README}'),
        ("a real target after a plain pattern", f"grep -n foo {_README}"),
        ("two targets", f"grep -n foo {_README} {_NOTES}"),
    ],
)
def test_a_real_target_after_the_pattern_still_fires(label: str, cmd: str) -> None:
    """⚑⚑⚑ THE HALF THAT MAKES IT A FIX RATHER THAN A DE-ARMING.

    Dropping the first non-flag argument satisfies the arms above perfectly and destroys the
    guard — every ordinary read of a claimed artifact would pass, which is the whole thing the
    hook exists to refuse. cassian named this trap explicitly and avoided it; these arms are why
    the scope is a named set of pattern-taking programs rather than "textual programs".

    ⚑ `cat`/`head`/`wc` TAKE NO PATTERN, so dropping THEIR first argument would blind the guard
    entirely — which is the reason the exemption is a named set rather than a rule about position.
    """
    needed(_fires(cmd), f"{label}: a claimed artifact is still being read as text")


def test_a_heredoc_write_is_not_a_read_of_what_its_body_mentions() -> None:
    """⚑⚑⚑ A HEREDOC WRITE IS A WRITER, AND THE GATE CLASSIFIES `cat` AS A READER.

    Measured while writing another tick's arms: a heredoc whose BODY contained a claimed suffix
    was refused, because `programs()` returns the redirection target AND the entire body as
    arguments, and the scan reads every one of them.

    ⚑⚑ THIS IS A SECOND ARM OF THE SAME DEFECT AND cassian'S POSITIONAL FIX DOES NOT COVER IT:
    theirs scopes to the grep family and takes the first non-flag argument, while here the
    offending token sits in a `cat` invocation that WRITES. The discriminator is the redirection,
    not the position.

    ⚑ AND THIS VERY FILE COULD NOT BE WRITTEN THROUGH THE GATE CARRYING THE DEFECT — six refusals,
    all from its own fixtures. The suffix is composed from parts above for exactly that reason.

    ⚑⚑ THE DESTINATION IS DELIBERATELY UNCLAIMED, AND A FIRST DRAFT OF THIS ARM USED `/tmp/x.py`
    — which `_CLAIMS` claims. That conflated two properties: the BODY being scanned (the defect)
    and the DESTINATION being a claimed artifact (correct, on the operator ruling *"don't support
    redirection, support editing"*). The arm failed after the fix landed and the fix was right;
    the arm was measuring both things at once. `.txt` isolates the body.
    """
    body = "d = " + '"doc' + _MD + '"'
    cmd = "cat > /tmp/scratch.txt <<EOF\n" + body + "\nEOF"
    holds(
        not _fires(cmd),
        (
            "a heredoc WRITE was refused because its BODY mentions a claimed suffix — the command "
            "creates a file rather than reading one, and its destination is unclaimed"
        ),
    )


def test_a_heredoc_write_to_a_claimed_destination_still_fires() -> None:
    """⚑⚑⚑ THE CONTROL THAT SEPARATES THE BODY FROM THE DESTINATION.

    Dropping the heredoc body must not also drop the redirection TARGET. `cat > notes.md <<EOF`
    writes a claimed artifact, and the operator ruling — *"don't support redirection, support
    editing"* — makes that a refusal regardless of what the body says.

    ⚑ TWO EXISTING ARMS CAUGHT MY FIRST CUT DOING EXACTLY THIS. It dropped everything from the
    first redirection operator onward, which exempted `cat >> scratch/tool.py` — and that arm's
    comment records the same wrong repair being made once before, WITH ITS MEASURED DAMAGE: a
    staging block appended to and never drained outgrew the budget of the reader loading it every
    session. The discriminator is `<<`, not redirection in general.
    """
    cmd = "cat > " + _NOTES + " <<EOF\nplain text\nEOF"
    needed(_fires(cmd), "a write to a claimed artifact must fire, whatever the body contains")


def test_a_bare_mention_in_a_heredoc_body_passes_with_the_token_present() -> None:
    """⚑⚑⚑ A ROW OF MY OWN PUBLISHED TABLE PASSED BECAUSE ITS TOKEN NEVER EXISTED.

    cassian raised this as a hypothesis about mtools' tokeniser rather than a claim about the
    tree, and it holds for exactly one row. The role-axis table published at `e046800` carried
    `----  a COMMENT being written` as evidence that role does not matter within readers. Measured:
    `#` opens a SHELL COMMENT, so `cat > g.txt <<EOF / # see notes.md / EOF` tokenises to
    `['>', 'g.txt', '<<', 'EOF', 'EOF']` — **the mention never becomes a token at all.** That row
    measured comment-stripping and supported nothing.

    ⚑⚑ THE CONCLUSION SURVIVES ON THE OTHER ROWS, which is why this is a correction rather than a
    retraction: `touch scratch.md` and `echo hello.md` pass WITH THE TOKEN PRESENT, and those are
    the real evidence for reader-scoping. Five of six rows were measurements; one was an artifact.

    ⚑ SO THIS ARM USES A BARE MENTION, which survives tokenisation, and asserts the pass is the
    fix's doing rather than the shell's. Before `_scannable` existed this command FIRED — measured
    against a reproduction of the old scan — so a green here is a fact about the gate.
    """
    body = "PATH = notes" + _MD
    cmd = "cat > /tmp/scratch.txt <<EOF\n" + body + "\nEOF"

    # ⚑ THE PRECONDITION IS ASSERTED, NOT ASSUMED. If the mention stopped reaching the RAW token
    # stream, this arm would go green for the same accidental reason the published row did.
    # ⚑⚑ AND IT IS NOW ASSERTED ON THE RAW TOKENS, NOT ON `programs()`: the body is cut in
    # `cmdparse.strip_heredoc_bodies` before any program is extracted, so its absence from the
    # program arguments is the fix's doing — shown by its presence one layer down.
    tokens = cmdparse.tokenize(cmd)
    needed(
        any(_MD in t for t in tokens),
        (f"the mention never reached the token stream, so a pass would prove nothing: {tokens}"),
    )
    progs = cmdparse.programs(cmd)
    holds(
        not any(_MD in a for _prog, args in progs for a in args),
        ("the heredoc body reached a program's arguments"),
    )

    holds(not _fires(cmd), "a claimed suffix in a heredoc BODY is data, not an artifact read")


def test_a_read_after_a_heredoc_terminator_is_still_seen() -> None:
    """⚑⚑⚑ MY FIRST CUT DROPPED EVERYTHING AFTER `<<` AND THREW AWAY A REAL READ.

    The tokeniser does not split on the newline after a heredoc terminator, so a heredoc followed
    by ANY command folds that command into the same invocation:

        cat > g.txt <<EOF / body / EOF / grep -n notes.md
          tokens: ['>','g.txt','<<','EOF','body','EOF','grep','-n','foo','notes.md']

    Dropping from `<<` onward left `['>', 'g.txt']` — the grep vanished. That is ordinary shell,
    not an exotic shape, and the gate went quiet on it.

    ⚑⚑ cassian BUILT THE TERMINATOR-AWARE BOUND AND I MEASURED THE DIFFERENCE rather than adopting
    the description — the same discipline that caught the `-e` divergence, where their tokeniser
    and mine differed and a copied fix would have been wrong.

    ⚑ THE UNTERMINATED CASE SWALLOWS THE REMAINDER, deliberately, on cassian's reasoning: a body
    token read as an ARGUMENT is a false refusal of a command that reads nothing, while an argument
    read as BODY is a missed catch in a command that is WRITING — and its destination is still
    scanned.
    """
    cmd = "cat > /tmp/scratch.txt <<EOF\nbody\nEOF\ngrep -n foo " + _NOTES
    needed(
        _fires(cmd),
        ("a read of a claimed artifact after a heredoc terminator was dropped with the body"),
    )


def test_a_plain_read_of_a_claimed_artifact_still_fires() -> None:
    """⚑ THE CONTROL FOR THE ARM ABOVE, and without it that fix could disarm the reader entirely.

    Reading a claimed artifact as text is exactly what the gate is for. An exemption keyed on the
    PROGRAM rather than on the REDIRECTION would satisfy the heredoc arm and lose this one.
    """
    needed(_fires("cat " + _NOTES), "a reader over a claimed artifact must still be refused")


def test_a_dash_leading_claimed_filename_is_still_seen() -> None:
    """⚑⚑⚑ A MISSED REFUSAL, NOT A BAD READ — and the gate went quiet on a real artifact.

    The argument filter discarded every dash-leading token, so a path beginning with a dash never
    reached the claims table. Measured against the shipped hook with both controls firing:

        grep foo notes.md      refused=True    ← control: the gate works on this table
        grep foo -notes.md     refused=FALSE   ← the claimed artifact was never scanned
        cat notes.md           refused=True    ← control
        cat -notes.md          refused=FALSE

    ⚑⚑ THE SAME ROOT AS `mdstruct`'s, IN A DIFFERENT DISTRIBUTION, AND WORSE HERE. `d6e8461` fixed
    the filter-cannot-refuse defect in `mdstruct/cli.py` and its message claimed the class closed;
    it closed it in ONE distribution. There the symptom was a bad READ a caller could see. Here the
    gate reports *this command touches nothing claimed*, which is indistinguishable from a command
    that genuinely touches nothing — a silence that reads as approval.

    ⚑ FOUND BY INVERTING THE SEARCH, which is `substrate-9c`'s method rather than mine. Hunting for
    filters by name would have returned only the two call sites already fixed and read as complete;
    enumerating the SHAPE across every distribution returned this one. Their formulation: enumerate
    the convention and look at who is ABSENT from it.
    """
    needed(
        _fires("grep foo -notes.md"),
        (
            "a dash-leading claimed filename escaped the gate — the refusal's silence is "
            "indistinguishable from a command that touches nothing claimed"
        ),
    )
    needed(
        _fires("cat -notes.md"),
        (
            "the same escape on a non-pattern-first program, which takes the other branch of the "
            "argument filter — one branch fixed is not the class"
        ),
    )


def test_an_operand_after_a_terminator_escapes_the_pattern_drop() -> None:
    """⚑⚑⚑ MY FIRST VERSION OF THIS ARM WAS VACUOUS AND ITS F-ARM IS WHAT SAID SO.

    It asserted `grep foo -- -notes.md` refuses, and that passes WITH THE TERMINATOR DISABLED —
    because the suffix test alone already keeps `-notes.md` out of the option pile. The arm named
    the terminator and measured something else, which is this repository's own recurring shape
    arriving in the arm written to close a gap.

    ⚑⚑ THE CASE THAT DISCRIMINATES IS IN THE PATTERN-DROPPING BRANCH, not the plain filter.
    `grep` drops its first bare word as the search pattern, so a claimed path that is the ONLY
    bare word is eaten — and the terminator is what routes it past that loop:

        grep -- notes.md   refused=True    terminator live
        grep -- notes.md   refused=FALSE   terminator planted off   ← the discriminator
        grep notes.md      refused=False   in BOTH — correctly: that IS a pattern

    ⚑ AND THE THIRD LINE IS THE CONTROL THAT KEEPS THE FIX HONEST. Without the terminator a lone
    bare word really is the pattern, so refusing it would be a false positive; the arm pins that
    the gate still reads it that way. The terminator changes the MEANING of the token, and the
    gate must follow the caller's declaration rather than guess from shape.
    """
    needed(
        _fires("grep -- notes.md"),
        (
            "a path forced by `--` was eaten as grep's search pattern — the terminator is "
            "the caller DECLARING a path, and the pattern-dropping loop must not consume "
            "what it declares"
        ),
    )
    holds(
        not _fires("grep notes.md"),
        (
            "a lone bare word with no terminator IS the search pattern; refusing it would "
            "be a false positive, and this control is what separates the fix from a "
            "broader refusal"
        ),
    )


def test_an_ordinary_flag_is_still_not_an_artifact() -> None:
    """⚑⚑ THE POSITIVE CONTROL, without which the arms above pass on a broken-shut gate.

    Scanning all dash-leading tokens would make every `-i`, `-n` and `--color=never` a candidate
    path and turn the gate into a refusal machine — the broken-shut failure, which is worse than
    the hole because it blocks work that is fine. The discriminator is the CLAIMED SUFFIX rather
    than the dash: `-notes.md` looks like a filename and `-i` does not.

    ⚑ AND IT DOES NOT TRY TO KNOW EVERY TOOL'S FLAG GRAMMAR. A gate that had to would be wrong for
    the next tool; a suffix test is cheap and its bound is stated — a flag whose VALUE ends in a
    claimed suffix reads as a path, which is the safe direction and names a real artifact anyway.
    """
    holds(
        not _fires("grep -i foo README"),
        ("a short flag was read as a path — the gate must not refuse on the dash alone"),
    )
    holds(
        not _fires("grep --color=never foo README"), ("a long flag with a value was read as a path")
    )


# ⚑⚑⚑ substrate'S `path_operands` LETTER (2026-09-21), INTEGRATED AS ROSTER ENTRIES, NOT AS A
# SECOND FUNCTION. mtools' `_scannable` already carried the pattern-first drop, the pattern flags,
# the terminator and the suffix-shaped option test; the letter's genuine delta was a roster of
# VALUE-TAKING flags and two more pattern-first programs. Measured on HEAD before merging — all 15
# of substrate's arms already passed, and TWO of them passed BY ACCIDENT (`grep -A 2 foo notes.txt`:
# the `2` was eaten as the pattern and `foo` carried no suffix; `sed 's/x.py/y/p'`: the script's
# last segment happened to be `p`). The four arms below are the shapes those accidents hid.
_PY = ".py"
_GATE = "gate" + _PY
_TOOL = "scratch/tool" + _PY


@pytest.mark.parametrize(
    ("label", "cmd"),
    [
        ("a detached -A value before the pattern", f"grep -A 2 {_GATE} notes.txt"),
        ("a detached -m value before the pattern", f"grep -m 1 {_GATE} notes.txt"),
        (
            "a detached --include value before the pattern",
            f"grep --include Makefile {_GATE} notes.txt",
        ),
        (
            "a sed script whose last segment ends in a claimed suffix",
            f"sed -e 's/foo/bar{_PY}/' notes.txt",
        ),
        (
            "summit's payload: includes attached, pattern quoted",
            f'grep -rl --include=Makefile --include=pre-commit "{_GATE}" /home/x/github',
        ),
        ("an awk program mentioning a claimed suffix", f"awk '/tool{_PY}/ {{print}}' notes.txt"),
    ],
)
def test_a_value_flags_operand_and_a_script_are_not_paths(label: str, cmd: str) -> None:
    """⚑⚑⚑ FOUR OF THESE FIRED ON HEAD BEFORE substrate'S ROSTER LANDED.

    A detached value flag (`-A 2`) had its value eaten as the pattern, so the real pattern was
    read as the first path; a sed script is a script, and one whose last `/`-segment ends in a
    claimed suffix was read as a file. Both are the silent-wrong-target class — a pattern read as
    a path — one role finer than the option/path split `_is_option` already draws.
    """
    holds(not _fires(cmd), f"{label}: a non-path operand was read as a claimed artifact")


@pytest.mark.parametrize(
    ("label", "cmd"),
    [
        ("a value flag then a real target", f"grep -A 2 foo {_TOOL}"),
        ("sed over a claimed file", f"sed -e 's/a/b/' {_TOOL}"),
        ("awk over a claimed file", f"awk '{{print}}' {_TOOL}"),
        ("a claimed-shaped pattern does not shield a claimed path", f"grep {_GATE} {_TOOL}"),
        ("a wrapper is seen through before the role rule", f"timeout 180 grep -c __main__ {_TOOL}"),
    ],
)
def test_a_real_target_after_a_value_flag_or_script_still_fires(label: str, cmd: str) -> None:
    """⚑⚑ THE HALF THAT KEEPS THE ROSTER FROM BEING AN EXEMPTION.

    Stepping over a value flag's operand must not step over the file that follows it, and adding
    `sed`/`awk` to the pattern-first set must drop only their SCRIPT.
    """
    needed(_fires(cmd), f"{label}: a claimed artifact is still being read as text")


def test_a_flag_without_an_operand_is_not_in_the_value_roster() -> None:
    """⚑⚑⚑ TWO ENTRIES OF substrate'S ROSTER WERE REFUSED BY MEASUREMENT, AND THIS ARM IS WHY.

    `-v` (invert-match) and `-F` (fixed-strings) take NO operand in grep or rg. Listed as value
    flags they would eat the PATTERN, and the real target would then be dropped as the pattern —
    a FALSE PASS on `grep -v foo x.py`, which the caller never sees. The asymmetry `_is_option`
    records decides it: a missing roster entry is a false fire answered with `--`; a wrong one is
    a silent hole. ⚑ POSITIVE CONTROL in the same function: a flag that DOES take an operand is
    in the roster and its shape passes.
    """
    needed(_fires(f"grep -v foo {_TOOL}"), "-v must not eat the pattern: the target went unseen")
    needed(_fires(f"grep -F foo {_TOOL}"), "-F must not eat the pattern: the target went unseen")
    holds(not _fires(f"grep -A 2 {_GATE} notes.txt"), "control: -A IS a value flag")


# --- retired tool modes (substrate's retired-verdict letter, 2026-09-22) ----------------------

# The letter's two measured retirements, as a fixture: each returned a FALSE ZERO.
_RETIRED: dict[tuple[str, str], routing_table.Retirement] = {
    ("pycodemod", "--attr"): routing_table.Retirement(
        "--attr",
        "pycodemod",
        "substrate/attr_reads.py",
        "dotted operand compared against a bare attr name; could never match",
        "corpus.ROOT: origin 0, successor 121 in 66 files",
    ),
    ("pycodemod", "--importers"): routing_table.Retirement(
        "--importers",
        "pycodemod",
        "substrate/module_importers.py",
        "keyed on first dotted component; submodule queries answered 0",
        "substrate.corpus: origin 0, successor 68 in 68 files",
    ),
}


@pytest.mark.parametrize(
    ("cmd", "successor"),
    [
        ("python3 scratch/pycodemod.py --attr corpus.ROOT", "attr_reads.py"),
        ("python3 scratch/pycodemod.py --importers substrate.corpus", "module_importers.py"),
        ("./scratch/pycodemod.py --attr corpus.ROOT", "attr_reads.py"),
        ("timeout 60 python3 scratch/pycodemod.py --attr corpus.ROOT", "attr_reads.py"),
    ],
)
def test_a_retired_mode_is_refused_and_names_its_successor(cmd: str, successor: str) -> None:
    """A retired flag on its origin is refused, the successor named — direct execution included.

    ⚑ `./scratch/pycodemod.py` IS THE ARM SUBSTRATE'S FIRST DRAFT MISSED: the script is the
    PROGRAM there, absent from its own args, so the program word must be rejoined.
    """
    got = structural_query.retired_verdict(cmd, _RETIRED)
    Having(got).contains("RETIRED")
    Having(got).contains(successor)


@pytest.mark.parametrize(
    "cmd",
    [
        "python3 scratch/pycodemod.py --calls reach_ratchet",
        "python3 scratch/pycodemod.py --binding MODES",
        "python3 scratch/pycodemod.py --literal -- --attr",
        "python3 substrate/attr_reads.py --attr corpus.ROOT",
        "echo --importers",
    ],
)
def test_a_working_mode_or_a_successor_is_not_refused(cmd: str) -> None:
    """Working modes, a flag after `--`, the successor itself, and a stray word all pass.

    ⚑ THE CONTROL IS THE ARM ABOVE: the same table refuses `--attr` on the origin.
    """
    That(structural_query.retired_verdict(cmd, _RETIRED)).equals(_EMPTY)


def test_the_tool_the_gate_recommends_is_still_admitted() -> None:
    """The refusal still names `pycodemod` as the `.py` owner, and a working mode of it passes.

    ⚑⚑⚑ THE COLLISION ARM, THE ONE THAT MATTERS MOST. A retirement keyed on the tool alone would
    refuse the very route every `.py` refusal prescribes, making each one a dead end.
    """
    _hit, reasons = structural_query.verdict("wc -l scratch/tool.py", _CLAIMS)
    Having(structural_query.refusal(reasons)).contains("pycodemod")
    That(
        structural_query.retired_verdict("python3 scratch/pycodemod.py --calls foo", _RETIRED)
    ).equals(_EMPTY)


def test_an_empty_retirement_table_refuses_nothing() -> None:
    """With no retirement rows, a command that WOULD fire passes — the borrowing-checkout case.

    ⚑ THE CONTROL: the same command against the fixture is refused.
    """
    cmd = "python3 scratch/pycodemod.py --attr corpus.ROOT"
    needed(structural_query.retired_verdict(cmd, _RETIRED))
    That(structural_query.retired_verdict(cmd, {})).equals(_EMPTY)


def test_the_refusal_prints_the_root_its_route_assumes() -> None:
    """The successor route is repo-relative, so the refusal prints the root beside it."""
    r = _RETIRED["pycodemod", "--attr"]
    text = structural_query.retired_refusal(r, Path("/somewhere/repo"))
    Having(text).contains("/somewhere/repo")
    Having(text).contains("corpus.ROOT: origin 0, successor 121 in 66 files")


_SKILL = """\
| artifact | tool | notes | claims |
|---|---|---|---|
| python source | `pycodemod.py` | the AST reader | `.py` |

| retired | origin | successor | why | measured |
|---|---|---|---|---|
| `--attr` | `pycodemod` | `substrate/attr_reads.py` | never matched | corpus.ROOT: 0 vs 121 |
"""


def _hook(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cmd: str, *, armed: str) -> None:
    """Run `main()` over one Bash command in a repo carrying `_SKILL`."""
    skill = tmp_path / routing_table.SKILL_RELPATH
    skill.parent.mkdir(parents=True)
    skill.write_text(_SKILL, encoding="utf-8")
    monkeypatch.setenv(routing_table.PROJECT_DIR_ENV, str(tmp_path))
    monkeypatch.setenv(payload.SHARED_SWITCH, armed)
    tool_input: dict[str, str] = {"command": cmd}
    record: dict[str, object] = {"tool_name": "Bash", "tool_input": tool_input}
    payload_json = json.dumps(record)
    monkeypatch.setattr("sys.stdin", io.StringIO(payload_json))
    That(structural_query.main()).equals(0)


def test_an_armed_hook_denies_a_retired_mode(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Armed, the retired mode read from the repo's own table is a deny naming the successor."""
    _hook(monkeypatch, tmp_path, "python3 scratch/pycodemod.py --attr corpus.ROOT", armed="1")
    out = capsys.readouterr().out
    Having(out).contains('"deny"')
    Having(out).contains("attr_reads.py")


def test_a_stood_down_hook_does_not_deny_a_retired_mode(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Stood down, the retirement is advised on stderr, not denied — no hook here is unliftable.

    ⚑ AGREED WITH SUBSTRATE: the unconditional guarantee is the retired TOOL's own refusal; a
    deny nobody could stand down would turn a stem-match false FIRE into a wall.
    """
    _hook(monkeypatch, tmp_path, "python3 scratch/pycodemod.py --attr corpus.ROOT", armed="0")
    got = capsys.readouterr()
    holds(not got.out)
    Having(got.err).contains("RETIRED")


def test_its_own_switch_at_zero_stands_it_down_over_the_python_hooks_switch(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`STRUCT_HOOK_BLOCK=0` stands this hook down even with `PYCHECK_HOOK_BLOCK=1` set beside it.

    ⚑⚑ THE SETTINGS SHAPE THIS REPO ACTUALLY HAS: `PYCHECK_HOOK_BLOCK=1` in the shared env block.
    Read through `armed()`'s default, the python hook's switch was checked first and won, so this
    hook could not be stood down by its own name. ⚑ THE CONTROL IS IN THE SAME FUNCTION: with its
    own switch at 1 the same command IS denied.
    """
    monkeypatch.setenv("PYCHECK_HOOK_BLOCK", "1")
    cmd = "python3 scratch/pycodemod.py --attr corpus.ROOT"
    _hook(monkeypatch, tmp_path / "armed", cmd, armed="1")
    Having(capsys.readouterr().out).contains('"deny"')
    monkeypatch.setenv(payload.SHARED_SWITCH, "0")
    monkeypatch.setattr("sys.stdin", _stdin(_payload_json(cmd)))
    That(structural_query.main()).equals(0)
    Having(capsys.readouterr().out).lacks('"deny"')


# ⚑⚑ A LEDGER APPEND WHOSE BODY NAMES A MATCHER AND A CLAIMED PATH. The body is stdin DATA; its `;`
# is a character in a sentence, not an operator. Built from parts for the reason `_MD` records.
_LEDGER_APPEND = "cat >> /tmp/ledger <<'EOF'\n"
_BODY_WITH_A_COMMAND = "ran it; grep x " + _NOTES


def test_a_heredoc_append_whose_body_names_a_grep_is_admitted_and_a_real_grep_is_not() -> None:
    """A ledger append is data; the same grep typed as a real command is still refused."""
    append = _LEDGER_APPEND + _BODY_WITH_A_COMMAND + "\nEOF"
    holds(not _fires(append), "a heredoc BODY was parsed as a command")
    needed(_fires("grep x " + _README), "the control: a real grep over a claimed artifact")
    needed(_fires("timeout 5 grep x " + _README), "the control, behind a wrapper")
    needed(_fires("ls | grep x " + _README), "the control, inside a pipeline")


def test_a_dash_heredoc_body_is_data_up_to_its_tab_indented_terminator() -> None:
    """`<<-` strips leading tabs from the terminator line, and its body is data too."""
    cmd = "cat >> /tmp/ledger <<-EOF\n\t" + _BODY_WITH_A_COMMAND + "\n\tEOF"
    holds(not _fires(cmd), "a `<<-` body was parsed as a command")


def test_a_quoted_delimiter_ends_only_at_a_line_that_is_exactly_the_delimiter() -> None:
    """A double-quoted delimiter is unquoted to find its terminator; a mid-line mention is body."""
    cmd = 'cat >> /tmp/ledger <<"EOF"\nsee EOF here; grep x ' + _NOTES + "\nEOF"
    holds(not _fires(cmd), "a quoted-delimiter body was parsed as a command")


def test_a_command_after_the_heredoc_terminator_is_still_refused() -> None:
    """A real grep on the line after the terminator is parsed as a command and refused."""
    cmd = _LEDGER_APPEND + "note: 'unclosed\nEOF\n; grep x a" + _MD
    needed(_fires(cmd), "a read after the heredoc terminator went unseen")


def test_a_read_on_the_second_line_is_refused_and_a_harmless_second_line_is_not(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A newline separates commands, so a claimed read on line two is denied through `main()`.

    ⚑ MEASURED ON HEAD: `echo a` / `grep x notes.md` passed, because the second line was parsed
    as arguments of `echo`. The control is the same two lines reading an unclaimed file.
    """
    monkeypatch.setenv(payload.SHARED_SWITCH, "1")
    monkeypatch.delenv(payload.OWN_SWITCH, raising=False)
    monkeypatch.setattr(routing_table, "claims", _fixed_claims)
    monkeypatch.setattr("sys.stdin", _stdin(_payload_json("echo a\ngrep x " + _NOTES)))
    That(structural_query.main()).equals(0)
    Having(capsys.readouterr().out).contains('"deny"', "a grep on line two escaped the gate")

    monkeypatch.setattr("sys.stdin", _stdin(_payload_json("echo a\ngrep x /tmp/a.log")))
    That(structural_query.main()).equals(0)
    That(capsys.readouterr().out).equals(_EMPTY, "a harmless second line was refused")
