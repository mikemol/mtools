# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A retro record is a node beside the waypoints, and a finding commits to something (W1918)."""

from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.pathsforward import cli, retros

if TYPE_CHECKING:
    from mikemol.pathsforward.model import Json

_HANDOFF: Json = {"instrument": "i", "channel": "c", "operator": "self"}
_CORPUS = Path(__file__).parent / "corpus"
_PINNED = {
    "retro-handoff-blocks.json": "4db8fff3e351ca1a00a4ac56c2faf4d91990980ffabc0ea8657a8e52ff3593e6",
    "retro-supersession.json": "7d459ad63ac0da215cb70da8271240186e3ba4e1426466b0c911dd3dc665e6c3",
}


def _fixture(name: str) -> Json:
    # A shared fixture, read only when it is the bytes nemik pinned (a copy that differs fails).
    raw = (_CORPUS / name).read_bytes()
    That(hashlib.sha256(raw).hexdigest()).equals(_PINNED[name], name)
    return cast("Json", json.loads(raw))


_CARD: Json = {
    "finding_card": "mtools:W1",
    "finding_owner": "mtools-ad",
    "due": "2026-10-31",
    "finding_witness": "input.git_ref",
}


def test_render_full_prints_every_field_and_finding_and_names_an_unknown_id() -> None:
    """W2088: a record with findings prints each finding; an unknown Rn is named, not guessed."""
    doc: Json = {"retros": []}
    retro: Json = {"title": "t", "root": "the root", "findings": [_CARD, {"certify_change": "ok"}]}
    ident = retros.add_retro(doc, "mtools", retro)
    lines, unknown = retros.render_full(doc, [])
    That(unknown).equals([])
    That(lines[0]).equals(ident)
    Having(lines).contains("  root: the root")
    Having(lines).contains("    finding_owner: mtools-ad")
    Having(lines).contains("    certify_change: ok")
    That(retros.render_full(doc, ["R1"])[0]).equals(lines)
    That(retros.render_full(doc, ["R9"])).equals(([], ["R9"]))


def test_a_card_finding_needs_its_owner_its_due_date_and_its_witness() -> None:
    """The G7 rule: a card without the other three is an intention, not a commitment."""
    That(retros.finding_refusals(_CARD)).equals([])
    for key in retros.CARD_FINDING_FIELDS:
        partial = {k: v for k, v in _CARD.items() if k != key}
        That(retros.finding_refusals(partial)).equals([f"a card-finding has no {key}"])


def test_a_certify_change_alone_stands_and_a_finding_with_neither_is_refused() -> None:
    """A verdict change needs no card; nothing at all is theater."""
    That(retros.finding_refusals({"certify_change": "re-ran the adversarial case"})).equals([])
    That(retros.finding_refusals({})).equals(
        ["a finding names neither a finding_card nor a certify_change"]
    )
    That(retros.finding_refusals({"finding_owner": "x"})).not_equals([])


def test_a_finding_key_the_printer_never_shows_is_refused_by_name_and_stores_nothing() -> None:
    """W3004: a plan filed under `finding` was stored and never printed; it is refused up front."""
    plan: Json = {**_CARD, "finding": "do the thing"}
    said = "a finding carries the unknown key {!r}, which --retros never prints"
    That(retros.finding_refusals(plan)).equals([said.format("finding")])
    That(retros.finding_refusals({"certify_change": "ok", "note": "x"})).equals(
        [said.format("note")]
    )
    # the control: every key the printer shows is accepted, and each is one the printer prints
    That(retros.finding_refusals(_CARD)).equals([])
    That(retros.finding_refusals({"certify_change": "ok"})).equals([])
    doc: Json = {"waypoints": []}
    with pytest.raises(ValueError, match="unknown key 'finding'"):
        retros.add_retro(doc, "mtools", {"trigger": "t", "findings": [plan]})
    Having(doc).lacks("retros")


def test_the_layer_and_the_handoff_operator_are_held_to_their_vocabularies() -> None:
    """The layers run memory to gate; the handoff operator is self or other."""
    cause: Json = {"trigger": "a gate stalled", "root": "a leaked descriptor", "findings": []}
    good: Json = {"enforcement_layer": "gate", "handoff": _HANDOFF, **cause}
    That(retros.retro_refusals(good)).equals([])
    odd: Json = {**_HANDOFF, "operator": "us"}
    both: Json = {"enforcement_layer": "vibes", "handoff": odd, **cause}
    That(len(retros.retro_refusals(both))).equals(len(["layer", "operator"]))


@pytest.mark.parametrize("handoff", ["the reviewer will read it", "", 3, ["self"], None])
def test_a_handoff_that_is_present_and_not_a_block_is_refused_by_name(handoff: object) -> None:
    """W4816: a text, empty, numeric, list or null handoff passed unrefused; it is named now."""
    cause: Json = {"trigger": "a gate stalled", "root": "a leaked descriptor", "findings": []}
    row: Json = {"handoff": handoff, **cause}
    said = retros.retro_refusals(row)
    That(said).equals([f"handoff is not a block: {retros.HANDOFF_SHAPE}"])


def test_a_retro_with_no_handoff_key_and_a_dict_handoff_are_still_accepted() -> None:
    """W4816 controls: an absent key stays accepted (524 on record), a dict goes by its shape."""
    cause: Json = {"trigger": "a gate stalled", "root": "a leaked descriptor", "findings": []}
    That(retros.retro_refusals(cause)).equals([])
    That(retros.retro_refusals({"handoff": _HANDOFF, **cause})).equals([])
    That(retros.retro_refusals({"handoff": {}, **cause})).equals(
        [
            "handoff has no instrument",
            "handoff has no channel",
            f"handoff operator is not one of {', '.join(retros.OPERATORS)}",
        ]
    )


def test_a_reviewed_retro_needs_a_trigger_and_a_root_that_differ() -> None:
    """W1935: a layer marks a finished review; it must name trigger and root, and not the same."""
    base: Json = {"enforcement_layer": "gate", "findings": []}
    That(len(retros.retro_refusals(base))).equals(len(["trigger", "root"]))
    host: Json = {**base, "cause": "x"}
    That(len(retros.retro_refusals(host))).equals(len(["cause is unknown", "trigger", "root"]))
    [blank] = retros.retro_refusals({**base, "trigger": "t", "root": "  "})
    Having(blank).contains("no root")
    [same] = retros.retro_refusals({**base, "trigger": "t", "root": "t"})
    Having(same).contains("root equals trigger")


def test_a_scaffold_with_no_layer_is_not_held_to_trigger_and_root() -> None:
    """The negative control: a scaffold (no enforcement_layer) still passes with neither."""
    That(retros.retro_refusals({"findings": []})).equals([])


def test_a_retro_with_no_findings_list_or_an_unknown_key_is_refused() -> None:
    """W2088: G7 that never ran, and a misspelled key, are refused; an empty list is a claim."""
    That(retros.retro_refusals({"trigger": "t", "findings": []})).equals([])
    [missing] = retros.retro_refusals({"trigger": "t"})
    Having(missing).contains("no findings list")
    [unknown] = retros.retro_refusals({"findings": [], "triger": "t", "extra": 1})
    Having(unknown).contains("extra, triger")


def test_the_record_form_fields_frozen_timeline_recurring_and_one_off_are_accepted() -> None:
    """W2268 (nemik-6f, W982 owner): mtools adds the doc's three fields; the flags are booleans."""
    doc_form: Json = {
        "trigger": "t",
        "frozen_timeline": "sha256:abc",
        "recurring": False,
        "one_off": False,
        "findings": [],
    }
    # W3365: a recurring record must name its layer or call itself a one-off, so this form
    # keeps the flags false; test_retro_enforcement holds the recurring cases.
    That(retros.retro_refusals(doc_form)).equals([])
    for key in ("frozen_timeline", "recurring", "one_off"):
        Having(retros.RETRO_FIELDS).contains(key)
    [string] = retros.retro_refusals({"findings": [], "recurring": "false"})
    Having(string).contains("recurring must be true or false")
    both = retros.retro_refusals({"findings": [], "recurring": 1, "one_off": "no"})
    That(len(both)).equals(len(["recurring", "one_off"]))


def test_adding_a_retro_mints_the_next_id_and_a_refused_one_changes_nothing() -> None:
    """The counter only rises; an old document with no list or counter starts at R1."""
    doc: Json = {"waypoints": []}
    first = retros.add_retro(doc, "mtools", {"trigger": "t", "findings": [_CARD]})
    second = retros.add_retro(doc, "mtools", {"trigger": "u", "findings": []})
    That((first, second)).equals(("mtools:R1", "mtools:R2"))
    That(doc["retro_counter"]).equals(len(["R1", "R2"]))
    before = dict(doc)
    with pytest.raises(ValueError, match="neither"):
        retros.add_retro(doc, "mtools", {"findings": [{}]})
    That(doc).equals(before)


def test_a_superseding_row_names_a_retro_of_its_own_repo_and_leaves_it_untouched() -> None:
    """W2888: supersedes adds a row and never relabels one: the older row is byte for byte."""
    doc: Json = {"waypoints": []}
    first = retros.add_retro(doc, "mtools", {"trigger": "t", "findings": [_CARD]})
    old = json.dumps(doc["retros"], sort_keys=True)
    row: Json = {"supersedes": first, "handoff": _HANDOFF, "findings": []}
    That(retros.add_retro(doc, "mtools", row)).equals("mtools:R2")
    rows = cast("list[Json]", doc["retros"])
    That(rows[1]["supersedes"]).equals(first)
    That(json.dumps(rows[:1], sort_keys=True)).equals(old)


def test_a_supersedes_naming_an_unknown_foreign_or_already_superseded_retro_is_refused() -> None:
    """W2888: one live row per chain, in the same repository, naming a retro that exists."""
    doc: Json = {"waypoints": []}
    first = retros.add_retro(doc, "mtools", {"trigger": "t", "findings": []})
    retros.add_retro(doc, "mtools", {"supersedes": first, "handoff": _HANDOFF, "findings": []})
    before = json.dumps(doc, sort_keys=True)
    for named, why in (
        ("mtools:R99", "no such retro"),
        ("nemik:R1", "is not a retro id of mtools"),
        (first, "already superseded by mtools:R2"),
    ):
        row: Json = {"supersedes": named, "handoff": _HANDOFF, "findings": []}
        with pytest.raises(ValueError, match=why):
            retros.add_retro(doc, "mtools", row)
    That(json.dumps(doc, sort_keys=True)).equals(before)


def test_every_case_of_the_shared_handoff_fixture_gets_the_verdict_nemik_pins() -> None:
    """W2888: nemik:W2488's cases, byte for byte: valid exactly when nothing is refused."""
    cases = cast("list[Json]", _fixture("retro-handoff-blocks.json")["cases"])
    That({case["valid"] for case in cases}).equals({True, False})
    for case in cases:
        refused = retros.handoff_refusals(cast("Json", case["handoff"]))
        holds((not refused) is case["valid"], str(case["name"]))


_OTHER: Json = {
    **_HANDOFF,
    "operator": "other",
    "self_probe": "executed-and-failed",
}
_RECORD = "urn:claude:transcript:-proj/sess#1f2e3d4c"


@pytest.mark.parametrize(
    ("citation", "why"),
    [
        (None, "needs probe_citation"),
        ("a string", "needs probe_citation"),
        ({"record": "/home/u/s.jsonl#1f2e", "line": 3}, "record is not a urn:claude:transcript:"),
        ({"record": "urn:claude:transcript:-proj/sess", "line": 3}, "record is not a urn"),
        ({"record": f"{_RECORD}/tail", "line": 3}, "record is not a urn"),
        ({"record": 5, "line": 3}, "record is not a urn"),
        ({"record": _RECORD, "line": 0}, "line is not a positive integer"),
        ({"record": _RECORD, "line": True}, "line is not a positive integer"),
        ({"record": _RECORD, "line": 3, "note": "x"}, "the key 'note'"),
        ({"line": 3}, "record is not a urn"),
    ],
)
def test_a_failed_self_probe_without_a_well_formed_citation_is_refused_with_the_reason(
    citation: object, why: str
) -> None:
    """W4430: executed-and-failed names the record of the failed run, or the handoff is refused."""
    handoff = {**_OTHER} if citation is None else {**_OTHER, "probe_citation": citation}
    needed(any(why in said for said in retros.handoff_refusals(handoff)))


def test_a_failed_self_probe_with_a_session_or_a_subagent_record_is_accepted() -> None:
    """The controls: the two record forms nemik rules (nemik:W3107) pass, each with a line."""
    sub = "urn:claude:transcript:-proj/sess/subagents/agent-aff5c#1f2e3d4c"
    for record in (_RECORD, sub):
        handoff = {**_OTHER, "probe_citation": {"record": record, "line": 9}}
        That(retros.handoff_refusals(handoff)).equals([])


def test_a_citation_on_a_self_handoff_is_ignored_even_when_malformed() -> None:
    """The operator self carries no probe, so nothing about a stray citation is judged."""
    handoff = {**_HANDOFF, "probe_citation": {"record": "x", "line": -1, "extra": 1}}
    That(retros.handoff_refusals(handoff)).equals([])


_BARE: Json = {"findings": []}
_CITED: Json = {**_OTHER, "probe_citation": {"record": _RECORD, "line": 9}}


def test_a_new_retro_whose_handoff_is_other_without_a_failed_probe_is_refused_by_field() -> None:
    """W4920 arm 1: operator other needs self_probe executed-and-failed, and the refusal says so."""
    weak = {**_HANDOFF, "operator": "other"}
    [said] = retros.retro_refusals({**_BARE, "handoff": weak})
    Having(said).contains("self_probe")
    tried = {**weak, "self_probe": "not tried"}
    [again] = retros.retro_refusals({**_BARE, "handoff": tried})
    Having(again).contains("self_probe")


def test_a_new_retro_whose_handoff_is_other_with_a_cited_failed_probe_is_accepted() -> None:
    """W4920 arm 2: the probe and the record of its failed run are what admit an other handoff."""
    That(retros.retro_refusals({**_BARE, "handoff": _CITED})).equals([])
    [uncited] = retros.retro_refusals({**_BARE, "handoff": _OTHER})
    Having(uncited).contains("probe_citation")


def test_a_new_retro_whose_handoff_is_self_needs_no_probe_but_its_instrument_and_channel() -> None:
    """W4920 arm 3: self carries no self_probe, and an instrument and a channel are still slots."""
    That(retros.retro_refusals({**_BARE, "handoff": _HANDOFF})).equals([])
    no_channel = {key: value for key, value in _HANDOFF.items() if key != "channel"}
    That(retros.retro_refusals({**_BARE, "handoff": no_channel})).equals(["handoff has no channel"])
    no_instrument = {key: value for key, value in _HANDOFF.items() if key != "instrument"}
    That(retros.retro_refusals({**_BARE, "handoff": no_instrument})).equals(
        ["handoff has no instrument"]
    )


def _said(doc: Json, row: Json) -> str:
    # What adding `row` to `doc` says: the empty string when it is admitted.
    try:
        retros.add_retro(doc, "mtools", row)
    except ValueError as refused:
        return str(refused)
    return ""


def test_a_new_retro_and_a_supersede_with_the_same_handoff_get_the_same_verdict() -> None:
    """W4920: one admission, one predicate, over every case of nemik's shared handoff fixture."""
    cases = cast("list[Json]", _fixture("retro-handoff-blocks.json")["cases"])
    base: Json = {"waypoints": []}
    first = retros.add_retro(base, "mtools", {"trigger": "t", "findings": []})
    for case in cases:
        handoff = cast("Json", case["handoff"])
        wanted = "; ".join(retros.handoff_refusals(handoff))
        fresh = copy.deepcopy(base)
        That(_said(fresh, {**_BARE, "handoff": handoff})).equals(wanted, str(case["name"]))
        later = copy.deepcopy(base)
        row = {**_BARE, "supersedes": first, "handoff": handoff}
        That(_said(later, row)).equals(wanted, str(case["name"]))


def test_a_superseding_rows_handoff_refusal_is_said_once_by_the_one_predicate() -> None:
    """W4920: the handoff shape is judged in retro_refusals alone, so a supersede names it once."""
    doc: Json = {"waypoints": []}
    first = retros.add_retro(doc, "mtools", {"trigger": "t", "findings": []})
    row = {**_BARE, "supersedes": first, "handoff": {**_HANDOFF, "operator": "other"}}
    said = _said(doc, row)
    That(said.count("needs self_probe")).equals(1)


def test_a_superseding_row_failing_the_handoff_shape_is_refused_and_changes_nothing() -> None:
    """W2888: the superseding row must carry the complete handoff the older row lacked."""
    doc: Json = {"waypoints": []}
    first = retros.add_retro(doc, "mtools", {"trigger": "t", "findings": []})
    before = json.dumps(doc, sort_keys=True)
    bare: Json = {"supersedes": first, "findings": []}
    with pytest.raises(ValueError, match="no handoff block"):
        retros.add_retro(doc, "mtools", bare)
    weak: Json = {"supersedes": first, "handoff": {**_HANDOFF, "operator": "other"}, "findings": []}
    with pytest.raises(ValueError, match="needs self_probe"):
        retros.add_retro(doc, "mtools", weak)
    That(json.dumps(doc, sort_keys=True)).equals(before)


def test_the_shared_supersession_pair_replays_through_the_writer() -> None:
    """W2888: nemik R3 lacks instrument and channel, R9 supersedes it with the complete handoff."""
    old, new = cast("list[Json]", _fixture("retro-supersession.json")["retros"])
    doc: Json = {"retros": [old], "retro_counter": 8}
    row = {**{key: value for key, value in new.items() if key != "id"}, "findings": []}
    That(retros.add_retro(doc, "nemik", row)).equals(str(new["id"]))
    That(cast("list[Json]", doc["retros"])[0]).equals(old)


def _project(tmp_path: Path) -> Path:
    queue = tmp_path / ".claude" / "paths-forward.json"
    queue.parent.mkdir()
    empty: Json = {"counter": 0, "residue": [], "waypoints": []}
    queue.write_text(json.dumps(empty), encoding="utf-8")
    return queue


def _saved(queue: Path) -> Json:
    return cast("Json", json.loads(queue.read_text(encoding="utf-8")))


def _file(tmp_path: Path, name: str, record: Json) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def test_the_command_adds_a_retro_from_a_file_and_refuses_a_bad_finding(tmp_path: Path) -> None:
    """--add-retro FILE stores the record under its new id; a refusal leaves the queue as it was."""
    queue = _project(tmp_path)
    good = _file(tmp_path, "good.json", {"trigger": "t", "findings": [_CARD]})
    That(cli.main(["--state", str(queue), "--add-retro", str(good)])).equals(cli.EXIT_OK)
    saved = _saved(queue)
    That(saved["retro_counter"]).equals(1)
    [stored] = cast("list[Json]", saved["retros"])
    That(stored["id"]).equals(f"{tmp_path.name}:R1")
    bad = _file(tmp_path, "bad.json", {"findings": [{"finding_card": "x"}]})
    That(cli.main(["--state", str(queue), "--add-retro", str(bad)])).equals(cli.EXIT_REFUSED)
    That(_saved(queue)).equals(saved)


def test_the_retros_command_prints_all_or_the_named_and_refuses_an_unknown_id(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W2088: --retros prints a stored record in full; an unknown Rn is refused and named."""
    queue = _project(tmp_path)
    good = _file(tmp_path, "good.json", {"trigger": "t", "findings": [_CARD]})
    That(cli.main(["--state", str(queue), "--add-retro", str(good)])).equals(cli.EXIT_OK)
    capsys.readouterr()
    That(cli.main(["--state", str(queue), "--retros"])).equals(cli.EXIT_OK)
    Having(capsys.readouterr().out).contains("    finding_owner: mtools-ad")
    That(cli.main(["--state", str(queue), "--retros", "R1"])).equals(cli.EXIT_OK)
    capsys.readouterr()
    That(cli.main(["--state", str(queue), "--retros", "R7"])).equals(cli.EXIT_REFUSED)
    Having(capsys.readouterr().err).contains("R7: no retro with that id")


def test_the_in_place_cause_to_root_rename_is_gone_not_left_callable() -> None:
    """W2888: the operator ruled a pure rename a meaning change, so nothing may still call it."""
    holds(not any(hasattr(retros, name) for name in ("migrate", "_migrated", "UNSPLIT")))


def _flat(ident: str) -> Json:
    # An older row whose handoff values sit as flat keys beside its real content: the handoff moves
    # into the block, the content is carried verbatim, and nothing is derived.
    return {
        "id": ident,
        "trigger": "the proximate cause",
        "root": "the root",
        "precommit": "what was expected",
        "delta": "what happened",
        "findings": [_CARD],
        "instrument": "i",
        "channel": "c",
        "operator": "self",
    }


def test_the_superseding_row_is_the_older_row_with_only_id_supersedes_and_handoff_changed() -> None:
    """W2888: superseding must not erase the retro's content from a reader of the live row."""
    old = _flat("r:R2")
    [(ident, row, refused)] = retros.scaffolds({"retros": [old]}, "r")
    That((ident, refused)).equals(("r:R2", []))
    flat = {"instrument", "channel", "operator"}
    That({k: v for k, v in row.items() if k not in {"supersedes", "handoff"}}).equals(
        {k: v for k, v in old.items() if k not in {"id", *flat}}
    )
    That(row["supersedes"]).equals("r:R2")
    That(row["handoff"]).equals(_HANDOFF)


def test_a_stored_row_with_an_unprinted_finding_key_is_scaffolded_with_a_refusal() -> None:
    """W3004: the scaffold mode runs the finding refusals over a stored row, so it is listed.

    The control is the same row without the key: its scaffold has no refusal and `--write` adds it.
    """
    clean = _flat("r:R2")
    planned = {**_flat("r:R3"), "findings": [{**_CARD, "finding": "do the thing"}]}
    doc: Json = {"retros": [clean, planned]}
    found = {old: refused for old, _row, refused in retros.scaffolds(doc, "r")}
    That(found["r:R2"]).equals([])
    That(found["r:R3"]).equals(
        ["finding 1: a finding carries the unknown key 'finding', which --retros never prints"]
    )


def test_an_older_row_with_no_findings_list_is_not_given_an_empty_one() -> None:
    """W2888: absent means G7 never ran, so the scaffold invents no [] and lists a reviewer."""
    old = {key: value for key, value in _flat("r:R2").items() if key != "findings"}
    [(_, row, refused)] = retros.scaffolds({"retros": [old]}, "r")
    Having(row).lacks("findings")
    needed(any("no findings list" in line for line in refused))


def test_a_scaffold_copies_only_stated_handoff_values_and_never_derives_a_cause() -> None:
    """W2888: a complete copy is writable, a gap stays empty and listed, nothing is derived."""
    shaped: Json = {"id": "r:R1", "handoff": _HANDOFF, "findings": []}
    partial: Json = {"id": "r:R3", "handoff": {"operator": "other"}, "findings": []}
    bare: Json = {"id": "r:R4", "cause": "why", "findings": []}
    done: Json = {"id": "r:R5", "handoff": {"operator": "other"}, "findings": []}
    later: Json = {"id": "r:R6", "supersedes": "r:R5", "handoff": _HANDOFF, "findings": []}
    doc: Json = {"retros": [shaped, _flat("r:R2"), partial, bare, done, later]}
    found = {old: (row, refused) for old, row, refused in retros.scaffolds(doc, "r")}
    That(sorted(found)).equals(["r:R2", "r:R3", "r:R4"])
    holds(not found["r:R2"][1])
    needed(found["r:R3"][1])
    needed(found["r:R4"][1])
    That(found["r:R4"][0]["handoff"]).equals({})
    That(found["r:R4"][0]["cause"]).equals("why")


def test_migrate_retros_lists_then_writes_exactly_the_set_it_listed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W2888: WOULD WRITE equals what --write writes; a row add_retro would refuse is listed."""
    queue = _project(tmp_path)
    repo = tmp_path.name
    doc = _saved(queue)
    refuse: Json = {"id": f"{repo}:R3", "cause": "why", "findings": []}
    doc["retros"] = [_flat(f"{repo}:R1"), _flat(f"{repo}:R2"), refuse]
    doc["retro_counter"] = 3
    queue.write_text(json.dumps(doc), encoding="utf-8")
    before = _saved(queue)
    That(cli.main(["--state", str(queue), "--migrate-retros"])).equals(cli.EXIT_OK)
    listed = capsys.readouterr().out
    Having(listed).contains(f"WOULD WRITE {repo}:R1")
    Having(listed).contains(f"WOULD WRITE {repo}:R2")
    Having(listed).contains(f"NEEDS A REVIEWER {repo}:R3")
    That(_saved(queue)).equals(before)
    That(cli.main(["--state", str(queue), "--migrate-retros", "--write"])).equals(cli.EXIT_OK)
    wrote = capsys.readouterr().out
    Having(wrote).contains(f"WROTE {repo}:R4 superseding {repo}:R1")
    Having(wrote).contains(f"WROTE {repo}:R5 superseding {repo}:R2")
    Having(wrote).lacks(f"superseding {repo}:R3")
    after = cast("list[Json]", _saved(queue)["retros"])
    holds(after[:3] == before["retros"])
    That([row.get("supersedes") for row in after[3:]]).equals([f"{repo}:R1", f"{repo}:R2"])


def test_self_reproach_in_delta_or_cause_is_refused_naming_field_and_phrase() -> None:
    """W2162: 'should have caught' and 'my mistake' are affect, not a cause; each hit is named."""
    shaped: Json = {"findings": []}
    [delta] = retros.retro_refusals({**shaped, "delta": "I should have caught the stale lock"})
    Having(delta).contains("delta")
    Having(delta).contains("should have caught")
    [root] = retros.retro_refusals({**shaped, "root": "That was MY MISTAKE, the lock was stale"})
    Having(root).contains("root")
    Having(root).contains("my mistake")
    both = retros.retro_refusals({**shaped, "delta": "my fault", "root": "i forgot to look"})
    That(len(both)).equals(len(["delta", "root"]))


def test_a_causal_statement_without_blame_is_accepted() -> None:
    """The negative control: the same facts stated as what let it happen pass."""
    cause = "the lock file was left by a process that exited without releasing it"
    fine: Json = {"findings": [], "delta": "the close now releases the lock", "root": cause}
    That(retros.retro_refusals(fine)).equals([])


_STAMP_NS = 1_000_000_000


def _identity(path: Path) -> tuple[str, int, int]:
    # What a watcher of the queue file can see: its sha256, inode and mtime in nanoseconds.
    seen = path.stat()
    return hashlib.sha256(path.read_bytes()).hexdigest(), seen.st_ino, seen.st_mtime_ns


def _stamped_project(tmp_path: Path) -> Path:
    queue = _project(tmp_path)
    os.utime(queue, ns=(_STAMP_NS, _STAMP_NS))
    return queue


def test_add_retro_dry_run_says_the_id_it_would_mint_and_leaves_the_queue_identical(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W2866: sha256, inode and mtime stay; the said id is the one the real add then mints.

    The control is the same file added for real: it moves all three and stores the said id.
    """
    queue = _stamped_project(tmp_path)
    good = _file(tmp_path, "good.json", {"trigger": "t", "findings": [_CARD]})
    before = _identity(queue)
    That(cli.main(["--state", str(queue), "--add-retro", str(good), "--dry-run"])).equals(
        cli.EXIT_OK
    )
    said = capsys.readouterr().out
    would = f"{tmp_path.name}:R1"
    Having(said).contains(f"would add {would}; nothing saved")
    That(_identity(queue)).equals(before)
    That(cli.main(["--state", str(queue), "--add-retro", str(good)])).equals(cli.EXIT_OK)
    That([a != b for a, b in zip(_identity(queue), before, strict=True)]).equals([True, True, True])
    [stored] = cast("list[Json]", _saved(queue)["retros"])
    That(stored["id"]).equals(would)


def test_add_retro_dry_run_after_an_add_says_the_next_id_not_the_first(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W2866: the id comes from the queue's own counter, so a second draft is said as R2."""
    queue = _stamped_project(tmp_path)
    good = _file(tmp_path, "good.json", {"trigger": "t", "findings": [_CARD]})
    That(cli.main(["--state", str(queue), "--add-retro", str(good)])).equals(cli.EXIT_OK)
    capsys.readouterr()
    before = _identity(queue)
    That(cli.main(["--state", str(queue), "--add-retro", str(good), "--dry-run"])).equals(
        cli.EXIT_OK
    )
    Having(capsys.readouterr().out).contains(f"would add {tmp_path.name}:R2; nothing saved")
    That(_identity(queue)).equals(before)


def _two_deep(tmp_path: Path) -> Path:
    # A queue holding R1 and R2, where R2 supersedes R1, so R1 is spent and R2 is the live row.
    queue = _stamped_project(tmp_path)
    repo = tmp_path.name
    first = _file(tmp_path, "r1.json", {"trigger": "t", "findings": []})
    That(cli.main(["--state", str(queue), "--add-retro", str(first)])).equals(cli.EXIT_OK)
    row: Json = {"supersedes": f"{repo}:R1", "handoff": _HANDOFF, "findings": []}
    second = _file(tmp_path, "r2.json", row)
    That(cli.main(["--state", str(queue), "--add-retro", str(second)])).equals(cli.EXIT_OK)
    os.utime(queue, ns=(_STAMP_NS, _STAMP_NS))
    return queue


@pytest.mark.parametrize(
    ("record", "why"),
    [
        ({"findings": [{"finding_card": "x"}]}, "a card-finding has no"),
        ({"supersedes": "{repo}:R9", "handoff": _HANDOFF, "findings": []}, "no such retro"),
        ({"supersedes": "{repo}:R1", "handoff": _HANDOFF, "findings": []}, "already superseded"),
        ({"supersedes": "nemik:R1", "handoff": _HANDOFF, "findings": []}, "is not a retro id of"),
        ({"supersedes": "{repo}:R2", "findings": []}, "no handoff block"),
    ],
    ids=["bad-finding", "no-such-retro", "already-superseded", "foreign-retro", "no-handoff"],
)
def test_add_retro_dry_run_refuses_what_the_add_refuses_with_the_same_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], record: Json, why: str
) -> None:
    """W2866: the supersede checks run in a dry run; the refusal text equals the add's own.

    The queue is unchanged by either run, and the refusal names the repo the add would use.
    """
    queue = _two_deep(tmp_path)
    repo = tmp_path.name
    text = json.dumps(record).replace("{repo}", repo)
    draft = tmp_path / "draft.json"
    draft.write_text(text, encoding="utf-8")
    before = _identity(queue)
    capsys.readouterr()
    That(cli.main(["--state", str(queue), "--add-retro", str(draft), "--dry-run"])).equals(
        cli.EXIT_REFUSED
    )
    dry = capsys.readouterr().err
    Having(dry).contains(why)
    That(_identity(queue)).equals(before)
    That(cli.main(["--state", str(queue), "--add-retro", str(draft)])).equals(cli.EXIT_REFUSED)
    That(capsys.readouterr().err).equals(dry)
    That(_identity(queue)).equals(before)


def test_add_retro_dry_run_takes_the_repo_from_the_state_file_it_was_given(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W2866: a queue under another directory name judges a supersede for that name, as the add.

    The same draft naming the first directory's repo is refused in the second, dry or not.
    """
    here, there = tmp_path / "here", tmp_path / "there"
    here.mkdir()
    there.mkdir()
    queue = _two_deep(here)
    other = _project(there)
    spent: Json = {"supersedes": "here:R1", "handoff": _HANDOFF, "findings": []}
    draft = _file(tmp_path, "draft.json", spent)
    capsys.readouterr()
    for state in (queue, other):
        before = _identity(state)
        code = cli.main(["--state", str(state), "--add-retro", str(draft), "--dry-run"])
        That(code).equals(cli.EXIT_REFUSED)
        That(_identity(state)).equals(before)
    said = capsys.readouterr().err.splitlines()
    Having(said[0]).contains("already superseded by here:R2")
    Having(said[1]).contains("is not a retro id of there")
