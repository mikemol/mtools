# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The record of a host mark: its three variants, its refusals and its one canonical text."""

from __future__ import annotations

import json
from pathlib import Path

from mikemol.expect import Having, That, holds, instance

from mikemol.marks import records

_SHA = "63cf1ebcb695d6d8293d004740b1b292edd4c41d"
_TREE = "a9cc431237348145c4970ef3469ab8d68b325445"
_BASE = "777a9fc4677c1391bef4b34c452ad2f3996c8dbf"


def _review(verdict: str = "REVISE", **changed: object) -> dict[str, object]:
    fields: dict[str, object] = {
        "kind": "REVIEW",
        "repo": "mtools",
        "card": "W2965",
        "ref": "refs/wip/w2965-r1",
        "sha": _SHA,
        "tree": _TREE,
        "role": "host",
        "verdict": verdict,
        "required_rows": 2,
        "findings": [{"number": 1, "text": "a sentinel"}, {"number": 2, "text": "a cast"}],
    }
    return {**fields, **changed}


def _reviewed(**changed: object) -> dict[str, object]:
    fields: dict[str, object] = {
        **_review("REVISE", role="cold"),
        "kind": "REVIEWED",
        "retro": "mtools:R412",
        "file": "change-mtools-W2965-1-cold.json",
        "file_sha256": "ab" * 32,
    }
    return {**fields, **changed}


def _word(**changed: object) -> dict[str, object]:
    fields: dict[str, object] = {
        "kind": "WORD",
        "repo": "mtools",
        "card": "W2965",
        "ref": "refs/wip/w2965-r2",
        "tree": _TREE,
        "holder": "mtools",
        "base": _BASE,
        "entries": [{"card": "W4195", "sha": _BASE}, {"card": "W2965", "sha": _SHA}],
        "runs": ["pre_gate", "gate"],
        "guards": [{"name": name, "reading": "clear"} for name in records.GUARDS],
    }
    return {**fields, **changed}


def _ruling(**changed: object) -> dict[str, object]:
    fields: dict[str, object] = {
        "kind": "RULING",
        "repo": "mtools",
        "card": "github:W454",
        "text": "the marks code lives in its own dist",
    }
    return {**fields, **changed}


def _run(**changed: object) -> dict[str, object]:
    fields: dict[str, object] = {
        "kind": "RUN",
        "repo": "mtools",
        "word": _SHA,
        "run": "gate",
        "submit": [_BASE, _SHA],
        "status": "started",
    }
    return {**fields, **changed}


def _refused(doc: dict[str, object]) -> str:
    return instance(records.parse(json.dumps(doc)), records.Refused).why


def test_a_run_mark_parses_into_its_fields_and_renders_back_to_the_same_record() -> None:
    """W4563: a run states its word, name, commits and status, and render then parse is identity."""
    read = instance(records.parse(json.dumps(_run())), records.RunMark)
    That(read.word).equals(_SHA)
    That(read.run).equals("gate")
    That(read.submit).equals((_BASE, _SHA))
    That(read.status).equals("started")
    That(records.parse(records.render(read))).equals(read)


def test_a_run_status_is_one_of_three_and_nothing_else() -> None:
    """W4563: started, passed and failed are the states; a fourth word is a refusal naming it."""
    for status in ("started", "passed", "failed"):
        instance(records.parse(json.dumps(_run(status=status))), records.RunMark)
    Having(_refused(_run(status="running"))).contains("status is 'running'")
    Having(_refused(_run(status=""))).contains("status is blank")


def test_a_run_over_no_commit_or_a_short_one_is_refused() -> None:
    """W4563: the commits a run began over are full ids, and at least one."""
    Having(_refused(_run(submit=[]))).contains("submit is empty")
    Having(_refused(_run(submit=["abc"]))).contains("submit 1 is 'abc'")
    Having(_refused(_run(submit=[_SHA, 7]))).contains("submit 2 is 7")
    Having(_refused(_run(word="abc"))).contains("word is 'abc'")


def test_a_run_mark_with_an_unknown_field_or_a_missing_one_is_refused() -> None:
    """W4563: the run record is closed, so a stray field or a lacking one is named."""
    Having(_refused(_run(extra="x"))).contains("unknown fields: extra")
    without = {key: value for key, value in _run().items() if key != "run"}
    Having(_refused(without)).contains("run is missing")


def test_a_review_parses_into_its_fields_and_renders_back_to_the_same_record() -> None:
    """W4383: every field is read, findings keep their order, and render then parse is identity."""
    read = instance(records.parse(json.dumps(_review())), records.Review)
    That(read.repo).equals("mtools")
    That(read.card).equals("W2965")
    That(read.verdict).equals("REVISE")
    That([f.text for f in read.findings]).equals(["a sentinel", "a cast"])
    That(records.parse(records.render(read))).equals(read)


def test_a_pass_may_carry_no_findings_and_a_revise_may_not() -> None:
    """W4383: a PASS with none is a record; a REVISE with none says nothing to revise."""
    doc = _review("PASS", required_rows=0, findings=[])
    passed = instance(records.parse(json.dumps(doc)), records.Review)
    That(passed.findings).equals(())
    Having(_refused(_review("REVISE", findings=[]))).contains("at least one finding")


def test_a_word_parses_with_every_guard_in_order_and_renders_back() -> None:
    """W4383: the lease fields are read and the guard readings keep the order of GUARDS."""
    read = instance(records.parse(json.dumps(_word())), records.Word)
    That(read.holder).equals("mtools")
    That(read.base).equals(_BASE)
    That([g.name for g in read.guards]).equals(list(records.GUARDS))
    That(records.parse(records.render(read))).equals(read)


def test_a_word_names_its_stack_and_the_tip_is_the_last_entry() -> None:
    """W4383: the entries keep their order and the freeze is the last, so no tip field exists."""
    read = instance(records.parse(json.dumps(_word())), records.Word)
    That([(e.card, e.sha) for e in read.entries]).equals([("W4195", _BASE), ("W2965", _SHA)])
    That(read.tip).equals(records.Entry("W2965", _SHA))


def test_a_word_names_its_runs_in_order_each_admitted_only_after_the_one_before_passed() -> None:
    """W4398: the runs are names in order and carry no condition text, so a lease reads a status."""
    read = instance(records.parse(json.dumps(_word())), records.Word)
    That(read.runs).equals(("pre_gate", "gate"))
    alone = instance(records.parse(json.dumps(_word(runs=["gate_fast"]))), records.Word)
    That(alone.runs).equals(("gate_fast",))
    chain = ["gate_fast", "submit", "land"]
    longer = instance(records.parse(json.dumps(_word(runs=chain))), records.Word)
    That(longer.runs).equals(("gate_fast", "submit", "land"))
    That(records.parse(records.render(longer))).equals(longer)


def test_a_word_without_entries_or_runs_or_with_a_malformed_one_is_refused() -> None:
    """W4383: a lease naming no commit or no run grants nothing a submit can be checked on."""
    Having(_refused(_word(entries=[]))).contains("entries is empty")
    Having(_refused(_word(runs=[]))).contains("runs is empty")
    Having(_refused(_word(entries=[{"card": "W1", "sha": _SHA[:7]}]))).contains("entry 1 sha is")
    Having(_refused(_word(entries=[{"card": "one", "sha": _SHA}]))).contains("entry 1 card is")
    Having(_refused(_word(entries=[{"card": "W1", "sha": _SHA, "x": 1}]))).contains(
        "entry 1 has unknown"
    )
    Having(_refused(_word(entries=["W1"]))).contains("entry 1 is not an object")


def test_a_run_that_is_not_one_line_of_text_is_refused_naming_its_place() -> None:
    """W4398: the old object form, a blank name and a two-line name are each refused by place."""
    old = [{"name": "pre_gate"}, {"name": "gate", "if_previous": "passes"}]
    Having(_refused(_word(runs=old))).contains("run 1 is not text")
    Having(_refused(_word(runs=["pre_gate", " "]))).contains("run 2 is blank")
    Having(_refused(_word(runs=["pre_gate", "a\nb"]))).contains("run 2 spans more than one line")


def test_the_old_tip_fields_are_unknown_to_a_word() -> None:
    """W4383: sha and freeze_ref are the last entry now, so a word carrying them is refused."""
    Having(_refused(_word(sha=_SHA))).contains("unknown fields: sha")
    Having(_refused(_word(freeze_ref=_SHA))).contains("unknown fields: freeze_ref")


def test_a_word_that_lacks_repeats_reorders_or_adds_a_guard_is_refused() -> None:
    """W4383: a lease is never read from a partial or a padded reading."""
    full = [{"name": name, "reading": "clear"} for name in records.GUARDS]
    for guards in (full[:-1], [*full, full[0]], [*full[1:], full[0]]):
        Having(_refused(_word(guards=guards))).contains("a word carries exactly")


def test_a_ruling_parses_and_renders_back() -> None:
    """W4383: the third variant carries a repo, a card and the ruled text."""
    read = instance(records.parse(json.dumps(_ruling())), records.Ruling)
    That(read.card).equals("github:W454")
    That(records.parse(records.render(read))).equals(read)


def test_render_is_canonical_one_line_sorted_with_one_trailing_newline() -> None:
    """W4383: one record has one text, byte for byte."""
    ruling = instance(records.parse(json.dumps(_ruling())), records.Ruling)
    That(records.render(ruling)).equals(
        '{"card":"github:W454","kind":"RULING","repo":"mtools",'
        '"text":"the marks code lives in its own dist"}\n'
    )


def test_a_backtick_in_any_text_field_is_refused_naming_the_field() -> None:
    """W4383: the writer's evidence rule, applied to a finding, a ruling and a holder."""
    findings = [{"number": 1, "text": "call `x` instead"}]
    Having(_refused(_review(findings=findings))).contains("finding 1 text holds a backtick")
    Having(_refused(_ruling(text="use `y`"))).contains("text holds a backtick")
    Having(_refused(_word(holder="the `host`"))).contains("holder holds a backtick")


def test_a_path_under_the_home_directories_is_refused_and_a_plain_name_is_not() -> None:
    """W4383: a mark is read in another checkout, so no home path; a bare name is the control."""
    home = f"{Path.home().parent}/someone/file"
    Having(_refused(_ruling(text=f"see {home}"))).contains(
        "names a path under the home directories"
    )
    holds(
        isinstance(
            records.parse(json.dumps(_ruling(text="see the scratchpad name"))), records.Ruling
        )
    )


def test_a_text_field_must_be_one_non_blank_line() -> None:
    """W4383: a blank or a multi-line value is refused naming the field."""
    Having(_refused(_ruling(text="   "))).contains("text is blank")
    Having(_refused(_ruling(text="one\ntwo"))).contains("text spans more than one line")


def test_an_id_that_is_not_a_full_lowercase_hex_is_refused_naming_the_field() -> None:
    """W4383: a short sha, a tree in capitals and a missing base are each named."""
    Having(_refused(_review(sha=_SHA[:7]))).contains("sha is")
    Having(_refused(_review(tree=_TREE.upper()))).contains("tree is")
    without = {key: value for key, value in _word().items() if key != "base"}
    That(_refused(without)).equals("base is missing")


def test_a_repo_a_card_and_a_ref_must_have_the_shape_of_their_kind() -> None:
    """W4383: a repo is one directory name, a card is W<n> or repo:W<n>, a ref is under refs/."""
    Having(_refused(_review(repo="a/b"))).contains("repo is")
    Having(_refused(_review(card="2965"))).contains("card is")
    Having(_refused(_review(ref="main"))).contains("ref is")
    holds(isinstance(records.parse(json.dumps(_review(card="mtools:W2965"))), records.Review))


def test_a_repo_name_is_one_directory_name_and_nothing_a_ref_would_split() -> None:
    """W4386: a path is built from the name, so a path, an empty text or a dot lead is no name."""
    holds(records.names_a_repo("luthen-observability"))
    holds(records.names_a_repo("repo.v2_x"))
    for text in ("", "a/b", "../x", ".hidden", "a b"):
        holds(not records.names_a_repo(text))


def test_a_commit_id_is_forty_lowercase_hex_digits_and_nothing_git_would_resolve() -> None:
    """W4386: a revision range is built from it, so a name, an option or a short id is no id."""
    full = "63cf1ebcb695d6d8293d004740b1b292edd4c41d"
    holds(records.names_a_commit(full))
    shouted = full.upper()
    for text in ("", "main", "--all", "63cf1eb", "HEAD~1", shouted, f"{full}0", f"{full} --all"):
        holds(not records.names_a_commit(text))


def test_findings_must_run_one_to_n_in_order_and_a_verdict_must_be_known() -> None:
    """W4383: a gap, a repeat and a boolean number are refused; so is a verdict outside the set."""
    gap = [{"number": 1, "text": "a"}, {"number": 3, "text": "b"}]
    Having(_refused(_review(findings=gap))).contains("finding 2 is numbered 3")
    flag = [{"number": True, "text": "a"}]
    Having(_refused(_review(findings=flag))).contains("finding 1 is numbered True")
    Having(_refused(_review(verdict="MAYBE"))).contains("verdict is 'MAYBE'")


def test_an_unknown_kind_an_unknown_field_and_text_that_is_not_an_object_are_refused() -> None:
    """W4383: the schema is closed, so a stray field or kind is a refusal and never ignored."""
    Having(_refused(_ruling(kind="NOTE"))).contains("kind is 'NOTE'")
    Having(_refused(_ruling(extra="x"))).contains("unknown fields: extra")
    That(instance(records.parse("not json"), records.Refused).why).equals("the text is not JSON")
    That(instance(records.parse("[1]"), records.Refused).why).equals(
        "the text is not a JSON object"
    )


def test_each_role_may_say_only_its_own_words() -> None:
    """W3283: a warm-merge may say LAND and a host may not; every role may say REVISE."""
    landed = _review("LAND", role="warm-merge", required_rows=0, findings=[])
    That(instance(records.parse(json.dumps(landed)), records.Review).verdict).equals("LAND")
    Having(_refused(_review("LAND", role="host", required_rows=0, findings=[]))).contains(
        "not one of PASS, REVISE for a host"
    )
    Having(_refused(_review("PASS", role="warm-merge", required_rows=0, findings=[]))).contains(
        "not one of LAND, REVISE for a warm-merge"
    )
    for role in records.ROLES:
        got = records.parse(json.dumps(_review("REVISE", role=role)))
        That(instance(got, records.Review).role).equals(role)


def test_an_unknown_role_is_refused_naming_it_and_the_known_ones() -> None:
    """W3283: the role set is closed, so a spelling the table does not know says so."""
    Having(_refused(_review(role="reviewer"))).contains("role is 'reviewer'")
    Having(_refused(_review(role="reviewer"))).contains("host, warm, cold, warm-merge")
    Having(_refused({k: v for k, v in _review().items() if k != "role"})).contains(
        "role is missing"
    )


def test_required_rows_is_a_count_a_revise_needs_and_no_other_word_carries() -> None:
    """W3283: a REVISE needs 1 to its findings; PASS and LAND carry none; a bool is no count."""
    Having(_refused(_review("REVISE", required_rows=0))).contains("from 1 to its 2 findings, not 0")
    Having(_refused(_review("REVISE", required_rows=3))).contains("from 1 to its 2 findings, not 3")
    Having(_refused(_review("PASS", required_rows=1, findings=[]))).contains(
        "PASS carries no required rows, not 1"
    )
    Having(_refused(_review("REVISE", required_rows=True))).contains("not a whole number")
    Having(_refused({k: v for k, v in _review().items() if k != "required_rows"})).contains(
        "required_rows is missing"
    )
    one = instance(records.parse(json.dumps(_review("REVISE", required_rows=1))), records.Review)
    That(one.required_rows).equals(1)


def test_a_reviewed_is_a_review_plus_where_the_reviewers_file_is_and_renders_back() -> None:
    """W3283: one object with the retro id, the file and its sha256, none of them optional."""
    got = instance(records.parse(json.dumps(_reviewed())), records.Reviewed)
    That(got.review.role).equals("cold")
    That((got.retro, got.file, got.repo, got.card)).equals(
        ("mtools:R412", "change-mtools-W2965-1-cold.json", "mtools", "W2965")
    )
    That(got.file_sha256).equals("ab" * 32)
    That(records.parse(records.render(got))).equals(got)


def test_a_reviewed_that_lacks_or_misshapes_its_filing_is_refused_naming_the_field() -> None:
    """W3283: a retro id, a relative .json name and 64 lowercase hex digits, each named."""
    for field in ("retro", "file", "file_sha256"):
        Having(_refused({k: v for k, v in _reviewed().items() if k != field})).contains(
            f"{field} is missing"
        )
    Having(_refused(_reviewed(retro="R412"))).contains("retro is 'R412', not <repo>:R<n>")
    Having(_refused(_reviewed(file="/abs/change.json"))).contains("not one relative .json name")
    Having(_refused(_reviewed(file="change.txt"))).contains("not one relative .json name")
    Having(_refused(_reviewed(file_sha256="AB" * 32))).contains("not 64 lowercase hex digits")
    Having(_refused(_review(role="cold", retro="mtools:R1"))).contains("unknown fields: retro")
    Having(_refused(_reviewed(extra="x"))).contains("unknown fields: extra")
