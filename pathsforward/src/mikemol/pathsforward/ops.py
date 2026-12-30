# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The state's mutations, pure: each takes a State and a timestamp and edits it in place.

⚑⚑ TYPED FIELDS, NOT `key=value` (sre's `update`). el-openglo's `--set W24 status=bogus
blocked_on=mikemol` exited 0 and the mirror then read `| W24 | bogus |`. Here a status or a kind
outside its enum is refused, `blocked_on` is always a list, and an update that would leave a
waypoint blocked without a party is refused whole.

⚑ `ticks_blocked` RESETS WHEN THE BLOCK CHANGES (skill section 5). sre's never reset, so a
re-blocked item inherited the old count and skipped its first nudges.

⚑ VALIDATE BEFORE MINTING (el-openglo). A refused `add` leaves the counter untouched; a burned
symbol with a partial record is indistinguishable from an honest one.

⚑ `bump_blocked` DOES NOT TOUCH `heartbeat`. sre's rewrote it, so an idle tick that only counted
blocks looked like a tick that re-armed.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from itertools import starmap
from typing import cast

from mikemol.pathsforward import (
    addblocker,
    attach,
    lock,
    namespaces,
    realizable,
    recurrence,
    suppliers,
    timevalue,
    vector,
)
from mikemol.pathsforward.homepath import names_home
from mikemol.pathsforward.model import (
    BLOCKED_KINDS,
    STATUSES,
    Json,
    RefusedError,
    State,
    is_reference,
    relieve,
    strlist,
    strmap,
    symbol_number,
    text,
    ticks,
)

# RefusedError moved to model (W256) and is re-exported here for every existing importer.
__all__ = ["RefusedError"]
NAMES_HOME = names_home

NUDGE_TICKS: tuple[int, ...] = (1, 2, 4, 8)
ESCALATE_TICK = 16
_UNBLOCKING = ("ready", "done")
_COMMIT_TOKEN = re.compile(r"\b[0-9a-f]{7,40}\b")
NO_COMMIT_MARK = "no commit:"


def _attached(new: Json, upd: "Update") -> Json:
    """Shape the attachments an update gives: this path set, the others kept.

    Returns:
        the field to set on the waypoint, empty when the update attaches nothing.

    """
    if upd.attachment is None:
        return {}
    return {attach.KEY: attach.with_entry(new, *upd.attachment)}


def _bad_edges(edges: Iterable[str]) -> list[str]:
    """Name the edges that are neither a local `W<n>` nor another repo's `repo:W<n>`.

    ⚑ AN EDGE TO A DECLARED PREFIX IS REFUSED UNTIL ITS READERS ARE WIDENED (W2410 review): the
    blocker readers (foreign.split, blockerwatch, landedblock, openblock, delivered and
    external_blockers) parse W only, so an `A5` edge would sit unread, a landed A card would never
    free the card waiting on it, and `--bump-blocked` would nudge a party named A5.

    Returns:
        each malformed edge, in order.

    """
    return [e for e in edges if not is_reference(e)]


def _realizable_fields(upd: "Update") -> Json:
    """Shape the realizability fields an update gives; a cleared one is None, an unset one absent.

    Returns:
        the fields to set on the waypoint, empty when the update gives none.

    """
    out: Json = {}
    for key, value in (("reference_arm", upd.reference_arm), ("command", upd.command)):
        if value is not None:
            out[key] = realizable.one_line(key, value) if value else None
    if upd.population is not None:
        out["population"] = realizable.population(upd.population)
    if upd.deferred is not None:
        out["deferred"] = realizable.deferred(upd.deferred) or None
    return out


class Action(StrEnum):
    """What the idle tick owes a blocked waypoint this tick."""

    NUDGE = "NUDGE"
    ESCALATE = "ESCALATE"
    QUIET = "quiet"


@dataclass(frozen=True)
class Nudge:
    """One blocked waypoint's count after a bump, and what it is owed."""

    symbol: str
    ticks: int
    action: Action
    blocked_on: tuple[str, ...]
    kind: str


@dataclass(frozen=True)
class Update:
    """The typed fields `--update` may set; None means leave alone."""

    status: str | None = None
    blocked_on: tuple[str, ...] | None = None
    # ⚑ APPENDED, NOT SET (W2178): `--add-blocker` keeps the blockers there, remembers the
    # card's status and gives it back when the last blocker goes (`addblocker`).
    add_blocker: str | None = None
    blocked_kind: str | None = None
    next_step: str | None = None
    evidence_append: str | None = None
    ticks_blocked: int | None = None
    title: str | None = None
    # ⚑ SET, NOT MERGED: `--update --enables` states the whole edge list, so a comma-joined edge
    # (el-openglo W49, measured by nemik 2026-09-25) has a repair path.
    enables: tuple[str, ...] | None = None
    # ⚑ APPENDED, NOT SET (W880): a repair that adds one edge must not restate the rest, so
    # `--add-enables` keeps the edges there and skips any already present. Giving both is refused.
    add_enables: tuple[str, ...] | None = None
    # ⚑ AN ATTACHMENT IS PINNED BEFORE THE UPDATE (W931, nemik:W276): the caller resolves the file
    # under the project root (attach.resolve refuses a link, a directory, a missing file) and hands
    # in (path, sha256); a path already attached has its entry replaced.
    attachment: tuple[str, str] | None = None
    weight: int | None = None
    # ⚑ SET, NOT MERGED, like `enables` (nemik:W50, 2026-09-27): three comma-joined tags
    # ("adapter,cleanup") were accepted at --add and had no repair path until --update took it.
    touches: tuple[str, ...] | None = None
    # ⚑ A WITNESS IS DATA, NEVER RUN HERE (nemik:W59 rev 3, 2026-09-27): a single-line Rego query
    # over nemik-observed input. nemik's observers and `opa eval` decide it; this tool neither
    # parses nor validates the Rego, and only refuses a query that is empty or not one line.
    witness: str | None = None
    # ⚑ THE WITNESS LANGUAGE IS DECLARED, NOT SNIFFED (W1260): `rego` or `promql`, given WITH the
    # witness it describes, so a reader never guesses it from the text.
    witness_lang: str | None = None
    # ⚑ A VECTOR IS CHECKED, NEVER SCORED HERE (W248, W256): vector.parse refuses one outside the
    # WV:1 grammar; nemik reads the stored string and owns the band.
    vector: str | None = None
    vector_source: str | None = None
    # ⚑ A MIS-CITED CAUSE IS FIXED IN PLACE (W305, nemik:W136, 2026-10-01): caused_by could be set
    # only at --add, so a wrong repo prefix (nemik W105/W107 cited luthen:, not
    # luthen-observability:) could be repaired only by drop and re-add, which re-mints the symbol
    # and breaks every citation of it. "" clears the field.
    caused_by: str | None = None
    # ⚑ RFC 5545 TIME, STORED AS WRITTEN (W300, life:W23): DTSTART and DUE, each checked by
    # timevalue.parse, so a floating time is refused before it is stored. "" clears the field.
    dtstart: str | None = None
    due: str | None = None
    # ⚑ WHERE THE WORK HAPPENS (W1687, nemik:W721, life:W52): one single-line string, stored as
    # written and carried to a calendar's LOCATION. "" clears the field.
    location: str | None = None
    # ⚑ VALARM TRIGGERS, SET NOT MERGED (W279, life:W23, nemik:W129): `--alarm` states the whole
    # list, and `--alarm` with no values clears it. Stored and projected here. Firing them is
    # nemik-wake's job (nemik:W129), never this tool's.
    alarms: tuple[str, ...] | None = None
    # ⚑ RECURRENCE (W309, life:W23, nemik:W145): an RRULE ('' clears) and its EXDATEs (SET, not
    # merged; () clears), stored as written. Expanding them is the reader's job, never this tool's.
    rrule: str | None = None
    exdates: tuple[str, ...] | None = None
    # ⚑ ONE OCCURRENCE AT A TIME (W310, life's model, nemik:W145): completing stamps
    # occurrences[RECURRENCE-ID] with COMPLETED; reopening removes it. The waypoint stays live.
    complete_occurrence: str | None = None
    reopen_occurrence: str | None = None
    # ⚑ L2 FIELDS ARE TYPED LISTS, EACH APPENDED, NEVER FREE TEXT (W492): what the work left
    # unchanged, what it rejected, and who consumes it. Evidence stays free text; these three are
    # what --commit-message (W493) reads, so a missing one is named rather than guessed.
    unchanged: str | None = None
    rejected: str | None = None
    consumers: str | None = None
    # ⚑ THE FIELDS THE REALIZABILITY POLICY READS (W849, W848), each OPTIONAL AND CHECKED FOR FORM
    # ONLY: an absent one is "not declared", which the policy reads as residue, never as clean.
    # `reference_arm` and `command` are one-line text ('' clears). `population` is SOURCE [BOUND]
    # (a bare flag, `()`, clears). `deferred` is the WHOLE list of gate|arm|what|closes_by[|ref]
    # entries, SET not merged (`()` clears); there is deliberately no field marking a gate waived.
    reference_arm: str | None = None
    command: str | None = None
    population: tuple[str, ...] | None = None
    deferred: tuple[str, ...] | None = None
    # ⚑ THE MANIFEST IS SET, NOT MERGED, AND CHECKED BY THE CALLER (W1426): exact repo-relative
    # files (`manifest.check`, which needs the project root, so the CLI runs it before this), and
    # `()` clears. `size_class` is `small`, `medium` or `large` ('' clears).
    manifest: tuple[str, ...] | None = None
    size_class: str | None = None
    # ⚑ A FALLBACK, NEVER A SECOND BLOCK (W1511, nemik:W343): other acceptable suppliers of what a
    # waiting card wants, as citations (SET not merged; `()` clears), and a one-line `want`.
    acceptable_suppliers: tuple[str, ...] | None = None
    want: str | None = None
    # ⚑ DOES THE CHANGE SHIP AS A DEPLOYMENT (W1814, agreed with nemik:W702): true sends the card
    # to landed on landing, and to done only when its witness holds; false or absent goes to done.
    deploys: bool | None = None
    # ⚑ WITHHELD WHOLE OR NOT AT ALL (W1836, nemik:W516): true keeps the card out of this repo's
    # export, false (or absent) publishes it. A card is never scrubbed, so the flag is the only
    # control and the export carries a withheld card as a bare ref.
    withheld: bool | None = None
    # ⚑ A BULK WRITE IS NOT WORK ON ANY ONE CARD (W3364): `--update-many` applies one set of
    # fields to many cards, so stamping `last_worked` on each read one bulk release of 130
    # cards as 130 cards advanced (the note in `landed`). True leaves the stamp alone.
    bulk: bool = False


@dataclass(frozen=True)
class Draft:
    """A waypoint to mint."""

    title: str
    next_step: str = ""
    enables: tuple[str, ...] = ()
    touches: tuple[str, ...] = ()
    caused_by: str = ""
    witness: str = ""
    witness_lang: str = ""
    kind: str = "work"
    episode: str = ""


def minted_during(state: State, now: str) -> str:
    """Say whether a mint happens inside a tick or interrupts one, from the tick lock alone.

    ⚑ THE TOOL DERIVES IT, NOT THE CALLER (nemik, 2026-09-25): a caller asked to say which it is
    answers from recall. A lock held under LOCK_STALE_S is a tick; none, a stale one, or an
    unreadable stamp is an interrupt.

    Returns:
        "tick" or "interrupt".

    """
    held = lock.current(state)
    if held is None:
        return "interrupt"
    taken, at = lock.parse_time(held[1]), lock.parse_time(now)
    if taken is None or at is None:
        return "interrupt"
    return "tick" if (at - taken).total_seconds() < lock.LOCK_STALE_S else "interrupt"


def find(state: State, sym: str) -> Json:
    """Resolve a symbol to its live waypoint (skill section 2: waypoints first, then residue).

    Returns:
        the live waypoint.

    Raises:
        RefusedError: naming the residue reason, or saying the symbol was never issued.

    """
    for w in state.waypoints:
        if text(w, "symbol") == sym:
            return w
    for rec in state.residue:
        if text(rec, "symbol") == sym:
            msg = f"{sym} is residue ({text(rec, 'dropped_at')}): {text(rec, 'reason')}"
            raise RefusedError(msg)
    msg = f"{sym}: in neither waypoints nor residue (counter={state.counter})"
    raise RefusedError(msg)


def _refuse_enums(upd: Update) -> None:
    """Refuse a status or kind outside its enum, whoever called.

    Raises:
        RefusedError: on a value outside STATUSES or BLOCKED_KINDS, or a negative count.

    """
    if upd.status is not None and upd.status not in STATUSES:
        msg = f"status {upd.status!r} is not one of {', '.join(STATUSES)}"
        raise RefusedError(msg)
    if upd.blocked_kind is not None and upd.blocked_kind not in BLOCKED_KINDS:
        msg = f"blocked_kind {upd.blocked_kind!r} is not one of {', '.join(BLOCKED_KINDS)}"
        raise RefusedError(msg)
    if upd.ticks_blocked is not None and upd.ticks_blocked < 0:
        msg = f"ticks_blocked {upd.ticks_blocked} is negative"
        raise RefusedError(msg)
    bad = _bad_edges((upd.enables or ()) + (upd.add_enables or ()))
    if bad:
        msg = f"enables {bad} are not W<n> or repo:W<n> symbols"
        raise RefusedError(msg)
    if upd.enables is not None and upd.add_enables is not None:
        msg = "--enables sets the whole edge list and --add-enables appends to it: give one"
        raise RefusedError(msg)
    _refuse_title(upd.title)
    _refuse_witness(upd.witness)
    refuse_witness_lang(upd.witness, upd.witness_lang)
    _refuse_vector(upd.vector, upd.vector_source)


def _refuse_vector(vec: str | None, source: str | None) -> None:
    """Refuse a vector outside the WV:1 grammar, or one written without its provenance.

    ⚑ BOTH OR NEITHER (W256): a vector with no source is a score nobody can audit, and a
    source with no vector describes nothing.

    Raises:
        RefusedError: on a malformed vector or source, or only one of the pair.

    """
    if vec is None and source is None:
        return
    if vec is None or source is None:
        msg = "vector and vector_source are written together"
        raise RefusedError(msg)
    vector.parse(vec)
    vector.refuse_source(source)


def _refuse_witness(query: str | None) -> None:
    """Refuse a witness that is blank or spans lines; its Rego is never read here.

    Raises:
        RefusedError: on a blank query, or one carrying a line break.

    """
    if query is None:
        return
    if not query.strip():
        msg = "witness is empty"
        raise RefusedError(msg)
    if "\n" in query or "\r" in query:
        msg = f"witness {query!r} is not a single line"
        raise RefusedError(msg)


WITNESS_LANGS = ("rego", "promql")


def refuse_witness_lang(query: str | None, lang: str | None) -> None:
    """Refuse a witness without a declared language, or a language without its witness.

    ⚑ DECLARED, NEVER SNIFFED (W1260): nemik told Rego from PromQL by looking at the text
    (test_witness_promql.py), so a query that happened to parse as both was whatever the heuristic
    said. The language is now data given with the query, one of `WITNESS_LANGS`.

    Raises:
        RefusedError: on a witness with no language, a language with no witness, or an unknown
            language.

    """
    if query is None and lang is None:
        return
    if query is None:
        msg = "--witness-lang describes a witness: give --witness with it"
        raise RefusedError(msg)
    if lang is None:
        msg = f"a witness needs its language: --witness-lang {'|'.join(WITNESS_LANGS)}"
        raise RefusedError(msg)
    if lang not in WITNESS_LANGS:
        msg = f"witness language {lang!r} is not one of {', '.join(WITNESS_LANGS)}"
        raise RefusedError(msg)


def _refuse_title(title: str | None) -> None:
    """Refuse a title that is blank or spans lines; a waypoint's title is its one-line name.

    ⚑ A TITLE GOES STALE: mtools' W24 kept "substrate offers three hooks additions…" long after
    its work changed, and `--update` had no way to say so.

    Raises:
        RefusedError: on a blank title, or one carrying a line break.

    """
    if title is None:
        return
    if not title.strip():
        msg = "title is empty"
        raise RefusedError(msg)
    if "\n" in title or "\r" in title:
        msg = f"title {title!r} is not a single line"
        raise RefusedError(msg)
    refuse_bundled(title)


BUNDLED_LENGTH = 150
"""A title longer than this AND carrying a clause mark reads as several steps in one waypoint."""

CLAUSE_MARKS = (";", "—", " -- ")
"""The marks nemik's bundled-title warning names: a semicolon, an em dash, a spaced double dash."""


def refuse_bundled(title: str) -> None:
    """Refuse a title that names several steps: over BUNDLED_LENGTH characters AND a clause mark.

    ⚑ THE PREDICATE IS NEMIK'S, as its warning states it ("title over 150 chars AND names more than
    one clause (has a ';', '—' or ' -- ')"), so the queue refuses at mint time what nemik-check
    would flag later; the source of nemik's own check was not located, only its message. A long
    single-clause title passes, which is why this is not the host katas' length-only cap
    (mtools:W869, W796). The detail belongs in `--next` or evidence, and each step in its own
    waypoint joined by `--enables`.

    Raises:
        RefusedError: naming the length and the mark found.

    """
    marks = [mark for mark in CLAUSE_MARKS if mark in title]
    if len(title) > BUNDLED_LENGTH and marks:
        msg = (
            f"title is {len(title)} characters (limit {BUNDLED_LENGTH}) and carries {marks}: "
            "that is several steps bundled into one waypoint; shorten it, move the detail to "
            "--next or evidence, and split the steps into waypoints joined by --enables"
        )
        raise RefusedError(msg)


_ANCHOR = {"START": "dtstart", "END": "due"}


def _refuse_unanchored(sym: str, new: Json) -> None:
    """Refuse an alarm the resulting waypoint cannot place.

    ⚑ CHECKED ON THE RESULT, NOT THE REQUEST: a relative TRIGGER needs DTSTART (RELATED=START) or
    DUE (RELATED=END) on the waypoint as it will be saved, so clearing a time that an alarm still
    counts from is refused as well as adding the alarm without one.

    Raises:
        RefusedError: on a malformed TRIGGER, or a relative one whose anchor field is unset.

    """
    for alarm in strlist(new, "alarms"):
        try:
            trigger = timevalue.parse_trigger(alarm)
        except RefusedError as exc:
            msg = f"{sym}: alarm {exc}"
            raise RefusedError(msg) from None
        anchor = _ANCHOR.get(trigger.related or "")
        if anchor is not None and not text(new, anchor):
            msg = (
                f"{sym}: alarm {alarm!r} is relative to {anchor.upper()}, which is unset: "
                f"set --{anchor} first, or use VALUE=DATE-TIME:...Z"
            )
            raise RefusedError(msg)


def _apply_occurrence(sym: str, new: Json, upd: Update, now: str) -> None:
    """Complete or reopen one occurrence on the resulting waypoint (W310).

    ⚑ STAMPED ONCE, like COMPLETED (W301): completing an occurrence already complete keeps its
    first stamp. Reopening one that is not complete is refused, not ignored: it names the wrong id.

    Raises:
        RefusedError: for an id that cannot be an occurrence, or a reopen of one not complete.

    """
    done = strmap(new, "occurrences")
    rid = upd.complete_occurrence
    if rid is not None:
        try:
            recurrence.check_occurrence(
                rid, text(new, "dtstart"), text(new, "rrule"), strlist(new, "exdates")
            )
        except RefusedError as exc:
            msg = f"{sym}: {exc}"
            raise RefusedError(msg) from None
        done.setdefault(rid, now.replace("-", "").replace(":", ""))
    reopen = upd.reopen_occurrence
    if reopen is not None:
        if reopen not in done:
            msg = f"{sym}: occurrence {reopen!r} is not complete, so it cannot reopen"
            raise RefusedError(msg)
        del done[reopen]
    new["occurrences"] = dict(sorted(done.items())) or None


def _refuse_bad_recurrence(sym: str, new: Json) -> None:
    """Refuse a recurrence the resulting waypoint cannot expand (W309).

    ⚑ CHECKED ON THE RESULT, like the alarms: an RRULE counts from DTSTART (RFC 5545 3.8.5.3), so
    both an RRULE without one and clearing a DTSTART a rule still counts from are refused. EXDATE
    only removes occurrences, so it needs an RRULE to remove them from.

    Raises:
        RefusedError: on a malformed RRULE or EXDATE, an RRULE with no DTSTART, or an EXDATE with
            no RRULE.

    """
    rule = text(new, "rrule")
    reason = ""
    if rule and not text(new, "dtstart"):
        reason = "rrule needs a DTSTART to count from: set --dtstart first"
    elif strlist(new, "exdates") and not rule:
        reason = "exdate removes occurrences of an rrule, and there is none: set --rrule first"
    elif strmap(new, "occurrences") and not rule:
        reason = "completed occurrences need their rrule: reopen them before clearing it"
    if reason:
        msg = f"{sym}: {reason}"
        raise RefusedError(msg)
    try:
        if rule:
            recurrence.check(rule)
        for exdate in strlist(new, "exdates"):
            timevalue.parse(exdate)
    except RefusedError as exc:
        msg = f"{sym}: {exc}"
        raise RefusedError(msg) from None


def _append_edges(new: Json, upd: Update) -> None:
    """Append the `--add-enables` symbols to the edges the waypoint holds, skipping repeats."""
    edges = strlist(new, "enables")
    for edge in upd.add_enables or ():
        if edge not in edges:
            edges.append(edge)
    if upd.add_enables is not None:
        new["enables"] = edges


def _manifest_fields(upd: Update) -> dict[str, object | None]:
    """Name the manifest fields an update sets, an empty value clearing the field.

    Returns:
        `manifest` and `size_class`, each only when given.

    """
    out: dict[str, object | None] = {}
    if upd.manifest is not None:
        out["manifest"] = list(upd.manifest) or None
    if upd.size_class is not None:
        out["size_class"] = upd.size_class or None
    return out


def _set_given(new: Json, upd: Update) -> None:
    """Set each plain field the update gives, over whatever the status change implied."""
    given: dict[str, object | None] = {
        "blocked_on": None if upd.blocked_on is None else list(upd.blocked_on),
        "blocked_kind": upd.blocked_kind,
        "next_bounded_step": upd.next_step,
        "title": upd.title,
        "enables": None if upd.enables is None else list(upd.enables),
        "weight": upd.weight,
        "touches": None if upd.touches is None else list(upd.touches),
        "witness": upd.witness,
        "witness_lang": upd.witness_lang,
        "vector": upd.vector,
        "vector_source": upd.vector_source,
    }
    new.update({key: value for key, value in given.items() if value is not None})
    _append_edges(new, upd)
    new.update(_attached(new, upd))
    if upd.caused_by is not None:
        new["caused_by"] = upd.caused_by or None
    new.update(_realizable_fields(upd))
    for key, value in (("dtstart", upd.dtstart), ("due", upd.due), ("location", upd.location)):
        if value is not None:
            new[key] = value or None
    if upd.alarms is not None:
        new["alarms"] = list(upd.alarms) or None
    if upd.rrule is not None:
        new["rrule"] = upd.rrule or None
    if upd.exdates is not None:
        new["exdates"] = list(upd.exdates) or None
    new.update(_manifest_fields(upd))
    flags = (("deploys", upd.deploys), ("withheld", upd.withheld))
    new.update({key: flag for key, flag in flags if flag is not None})
    new.update(suppliers.fields(upd.acceptable_suppliers, upd.want))
    for key, item in (
        ("unchanged", upd.unchanged),
        ("rejected", upd.rejected),
        ("consumers", upd.consumers),
    ):
        if item is not None:
            new[key] = [*strlist(new, key), item]


def _held(new: Json, upd: Update, old: Json) -> None:
    """Apply `--add-blocker` to the card being built: append, remember the status, block."""
    if upd.add_blocker is not None:
        new.update(addblocker.fields(old, upd.add_blocker, upd.blocked_kind))


def _is_work(upd: Update) -> bool:
    """Say whether an update records WORK on the item, as opposed to metadata about it.

    ⚑ A METADATA WRITE IS NOT WORK (luthen via nemik, 2026-09-27): a per-tick `--weight` sync
    rewrote `last_worked` on 49 of 49 items, erasing the age-since-worked that the loop and the
    nudge backoff read. So `weight`, `title`, `enables`, `touches`, `witness` and `ticks_blocked`
    (bookkeeping the loop itself keeps) leave the stamp alone. Status, blockers, the next step
    and evidence are the fields a tick writes BECAUSE it worked the item. A bulk update
    (`bulk`, W3364) is no work on any one card, whatever fields it gives.

    Returns:
        True when any work field is given and the update is not a bulk one.

    """
    if upd.bulk:
        return False
    given = (
        upd.status,
        upd.blocked_on,
        upd.add_blocker,
        upd.blocked_kind,
        upd.next_step,
        upd.evidence_append,
    )
    return any(value is not None for value in given)


def _completed(w: Json, status: str, now: str) -> str | None:
    """Compute the COMPLETED stamp a status change leaves (RFC 5545 3.8.2.1, W301).

    ⚑ Stamped ONCE, at the transition to done, from the injected clock: a second done keeps the
    first stamp, and reopening clears it.

    Returns:
        the UTC DATE-TIME, or None for a waypoint that is not done.

    """
    if status != "done":
        return None
    return text(w, "completed") or now.replace("-", "").replace(":", "")


def _landed_at(w: Json, status: str, now: str) -> str | None:
    """Compute the LANDED_AT stamp a status change leaves (W1815, agreed with nemik:W702).

    ⚑ Stamped ONCE, at the transition to landed, and not read from `last_worked`, which every
    update rewrites: the stuck-deploy interval is measured from here. Going on to done keeps the
    stamp as the record of when the change shipped; reopening to ready, working or blocked
    clears it.

    Returns:
        the UTC DATE-TIME for a landed card, the kept stamp for a done one, else None.

    """
    if status == "landed":
        return text(w, "landed_at") or now.replace("-", "").replace(":", "")
    return text(w, "landed_at") or None if status == "done" else None


def lacks_commit(w: Json) -> bool:
    """Report whether a done card's evidence has no commit and does not say why (W2393).

    ⚑ A DONE CARD SHOULD POINT AT A COMMIT, OR SAY WHY ITS PROOF IS NOT ONE (linux-sources
    W509): the evidence holds a 7 to 40 hex token, or the phrase `no commit:` followed by the
    reason. Measured 2026-11-13: 596 of this queue's 1856 done cards hold neither, so the writer
    WARNS and does not refuse, until the report cards carry the escape.

    Returns:
        whether the card is done and holds neither.

    """
    evidence = text(w, "evidence")
    return (
        text(w, "status") == "done"
        and _COMMIT_TOKEN.search(evidence) is None
        and NO_COMMIT_MARK not in evidence.lower()
    )


def _named_blocker_blocks(new: Json, upd: Update) -> None:
    """Block a ready or working card that an update gave a blocker and no status (W2380).

    ⚑ A CARD THAT NAMES A BLOCKER MUST NOT READ PICKABLE (nemik-6f, nemik:W2100): `--blocked-on X`
    alone left the status `ready`, three times in a day, caught only by tick-open and triage. The
    kind stays what the card had, and is `agent` when it had none; `--status` still wins.
    """
    if upd.status is None and upd.blocked_on and text(new, "status") in {"ready", "working"}:
        new["status"] = "blocked"
        if text(new, "blocked_kind") not in BLOCKED_KINDS:
            new["blocked_kind"] = "agent"


def _applied(w: Json, upd: Update, now: str) -> Json:
    """Compute the waypoint an update produces, without touching the original.

    Returns:
        the new waypoint.

    """
    new = dict(w)
    if upd.status is not None:
        new["status"] = upd.status
        if upd.status in _UNBLOCKING:
            new["blocked_on"], new["blocked_kind"] = [], None
        if upd.status == "done":
            new["next_bounded_step"] = None
        new["completed"] = _completed(w, upd.status, now)
        stamp = _landed_at(w, upd.status, now)
        if stamp is not None or "landed_at" in new:
            new["landed_at"] = stamp
    _set_given(new, upd)
    _named_blocker_blocks(new, upd)
    _held(new, upd, w)
    # A blank --next is no next step: null, not "" (linux-sources' reconcile check refuses ""
    # on a done waypoint, and patched it by hand four times, W64 W69 W70 W71, 2026-09-26).
    if upd.next_step is not None and not upd.next_step.strip():
        new["next_bounded_step"] = None
    if upd.evidence_append is not None:
        old = text(w, "evidence")
        # ⚑ THE WRITER STAMPS THE FULL UTC TIME ITSELF (luthen:W1850): sessions typed HH:MMZ from
        # memory and some ran ahead of the real clock, so no session types one and the entry
        # carries the clock's own date-time, to the second.
        entry = f"{now}: {upd.evidence_append}"
        new["evidence"] = f"{old} | {entry}" if old else entry
    was_blocked = text(w, "status") == "blocked"
    if (text(new, "status") == "blocked") != was_blocked or (
        strlist(new, "blocked_on") != strlist(w, "blocked_on")
    ):
        new["ticks_blocked"] = 0
    if upd.ticks_blocked is not None:
        new["ticks_blocked"] = upd.ticks_blocked
    if _is_work(upd):
        new["last_worked"] = now
    return new


def _refuse_empty_next(sym: str, new: Json, upd: Update) -> None:
    """Refuse an update that leaves a ready or working card with no real next step (W2046).

    ⚑ A CARD WHOSE NEXT STEP IS ITS OWN SYMBOL, OR NOTHING, SERVES AS A NAMED BLOCK AND TEACHES
    NOBODY ANYTHING (github-8f 2026-10-26, the host: W2 sat `working` three weeks with a next
    step of literally `W2`, was cited as the named block in about 25 tick-closes, and W61 had an
    empty one). The check applies to an update that SETS the step, so an unrelated edit to an old
    card that already has none (a weight, a touches tag), a bulk release to ready and a reopening
    are not refused for a defect they did not make; a card moved to ready or working carries the
    step it had.

    Raises:
        RefusedError: when such an update leaves the step empty or equal to the card's own symbol.

    """
    if text(new, "status") not in {"ready", "working"} or upd.next_step is None:
        return
    step = text(new, "next_bounded_step").strip()
    if not step or step == sym:
        what = "empty" if not step else "its own symbol"
        msg = f"{sym}: a {text(new, 'status')} card needs a next step, and {what} is none"
        raise RefusedError(msg)


def update(state: State, sym: str, upd: Update, now: str) -> Json:
    """Apply typed fields to a live waypoint, all or nothing.

    Returns:
        the updated waypoint.

    Raises:
        RefusedError: on an enum violation, a caused_by that is not one token, or a result blocked
            without a party and a kind.

    """
    _refuse_enums(upd)
    # ⚑ NO HOME-DIRECTORY PATH IN A TRACKED QUEUE (github-8f, 2026-10-18, W1606): amr-skills' gate
    # refused a queue commit on its no-home-paths test, because an evidence string cited a
    # transcript by absolute path. The citation is the project, the session and the line.
    if upd.evidence_append is not None and NAMES_HOME(upd.evidence_append):
        msg = (
            f"{sym}: evidence names a home-directory path; cite the transcript as project, "
            "session uuid and line, or redact the path with --evidence-redact"
        )
        raise RefusedError(msg)
    suppliers.check(sym, upd.acceptable_suppliers, upd.want)
    if upd.caused_by is not None and any(ch.isspace() for ch in upd.caused_by):
        # The same one-token rule --add applies, so the two routes cannot disagree.
        msg = f"{sym}: caused_by {upd.caused_by!r} is not one token"
        raise RefusedError(msg)
    if upd.location and any(ch in upd.location for ch in "\r\n"):
        msg = f"{sym}: location {upd.location!r} spans more than one line"
        raise RefusedError(msg)
    for name, value in (("dtstart", upd.dtstart), ("due", upd.due)):
        if value:
            try:
                timevalue.parse(value)
            except RefusedError as exc:
                msg = f"{sym}: {name} {exc}"
                raise RefusedError(msg) from None
    w = find(state, sym)
    new = _applied(w, upd, now)
    _refuse_empty_next(sym, new, upd)
    if upd.complete_occurrence is not None or upd.reopen_occurrence is not None:
        _apply_occurrence(sym, new, upd, now)
    _refuse_unanchored(sym, new)
    _refuse_bad_recurrence(sym, new)
    if text(new, "status") == "blocked" and (
        not strlist(new, "blocked_on") or text(new, "blocked_kind") not in BLOCKED_KINDS
    ):
        # ⚑ THE UMBRELLA IS NAMED IN THE REFUSAL (W111, nemik): after an ATOMIZE split, the parent
        # waits on its own children, and "blocked on whom?" has an answer the refusal can give.
        msg = (
            f"{sym}: blocked needs --blocked-on and --blocked-kind agent|human"
            f" (an umbrella split into children: --blocked-on W<child> ... --blocked-kind agent)"
        )
        raise RefusedError(msg)
    w.clear()
    w.update(new)
    return w


def _pair(i: int, rec: object) -> tuple[str, int]:
    """Read one `{symbol, weight}` record of a weights file.

    Returns:
        the (symbol, weight) pair.

    Raises:
        RefusedError: naming the record's index, on any other shape.

    """
    if not isinstance(rec, dict):
        msg = f"weights[{i}] is not an object"
        raise RefusedError(msg)
    fields = cast("dict[str, object]", rec)
    sym, value = fields.get("symbol"), fields.get("weight")
    if not isinstance(sym, str) or not sym:
        msg = f"weights[{i}] has no string symbol"
        raise RefusedError(msg)
    if not isinstance(value, int) or isinstance(value, bool):
        msg = f"weights[{i}] {sym}: weight {value!r} is not an integer"
        raise RefusedError(msg)
    return sym, value


def weights_from(raw: object) -> list[tuple[str, int]]:
    """Parse a weights file's document: a list of `{symbol, weight}` objects.

    ⚑ A SYMBOL NAMED TWICE IS REFUSED: which of two weights the file meant is not ours to guess,
    and last-one-wins would make the file's order a silent input.

    Returns:
        the (symbol, weight) pairs in file order.

    Raises:
        RefusedError: on a non-list, a malformed record, or a repeated symbol.

    """
    if not isinstance(raw, list):
        msg = "a weights file is a JSON list of {symbol, weight} objects"
        raise RefusedError(msg)
    pairs = list(starmap(_pair, enumerate(cast("list[object]", raw))))
    syms = [sym for sym, _ in pairs]
    repeated = sorted({sym for sym in syms if syms.count(sym) > 1})
    if repeated:
        msg = f"weights name {', '.join(repeated)} more than once"
        raise RefusedError(msg)
    return pairs


def set_weights(state: State, pairs: list[tuple[str, int]], now: str) -> int:
    """Store every weight, or none: each symbol is resolved before the first write.

    ⚑ ALL OR NOTHING (nemik:W43): a sync that wrote half its weights and then hit an unknown
    symbol leaves a queue ordered by two different rankings at once, with nothing to say so.
    Weights are metadata, so `last_worked` is untouched (W117).

    Returns:
        how many waypoints were written.

    Raises:
        RefusedError: naming every symbol that is not live, before anything is written.

    """
    unknown: list[str] = []
    for sym, _ in pairs:
        try:
            find(state, sym)
        except RefusedError:
            unknown.append(sym)
    if unknown:
        msg = f"weights name {', '.join(unknown)}, which are not live waypoints; nothing written"
        raise RefusedError(msg)
    for sym, value in pairs:
        update(state, sym, Update(weight=value), now)
    return len(pairs)


def _vector_record(i: int, rec: object) -> tuple[str, str, str]:
    """Read one `{symbol, vector, vector_source}` record of a vectors file, checked.

    Returns:
        the (symbol, vector, source) triple.

    Raises:
        RefusedError: naming the record's index, on any other shape or a malformed vector.

    """
    if not isinstance(rec, dict):
        msg = f"vectors[{i}] is not an object"
        raise RefusedError(msg)
    fields = cast("dict[str, object]", rec)
    sym, vec, source = fields.get("symbol"), fields.get("vector"), fields.get("vector_source")
    if not isinstance(sym, str) or not sym:
        msg = f"vectors[{i}] has no string symbol"
        raise RefusedError(msg)
    if not isinstance(vec, str) or not isinstance(source, str):
        msg = f"vectors[{i}] {sym}: vector and vector_source are both strings, written together"
        raise RefusedError(msg)
    try:
        _refuse_vector(vec, source)
    except RefusedError as exc:
        msg = f"vectors[{i}] {sym}: {exc}"
        raise RefusedError(msg) from None
    return sym, vec, source


def vectors_from(raw: object) -> list[tuple[str, str, str]]:
    """Parse a vectors file's document: a list of `{symbol, vector, vector_source}` objects.

    ⚑ EVERY VECTOR IS CHECKED HERE, BEFORE THE LOCK (W354): a malformed vector anywhere in the
    file refuses the whole file, as a repeated symbol does (the same rule `weights_from` keeps).

    Returns:
        the (symbol, vector, source) triples in file order.

    Raises:
        RefusedError: on a non-list, a malformed record, or a repeated symbol.

    """
    if not isinstance(raw, list):
        msg = "a vectors file is a JSON list of {symbol, vector, vector_source} objects"
        raise RefusedError(msg)
    triples = list(starmap(_vector_record, enumerate(cast("list[object]", raw))))
    syms = [sym for sym, _, _ in triples]
    repeated = sorted({sym for sym in syms if syms.count(sym) > 1})
    if repeated:
        msg = f"vectors name {', '.join(repeated)} more than once"
        raise RefusedError(msg)
    return triples


def set_vectors(state: State, triples: list[tuple[str, str, str]], now: str) -> int:
    """Store every vector with its source, or none: each symbol is resolved before the first write.

    ⚑ ALL OR NOTHING (W354), as `set_weights`: a half-written sync would leave a queue scored by
    two vector sets at once.

    Returns:
        how many waypoints were written.

    Raises:
        RefusedError: naming every symbol that is not live, before anything is written.

    """
    unknown: list[str] = []
    for sym, _, _ in triples:
        try:
            find(state, sym)
        except RefusedError:
            unknown.append(sym)
    if unknown:
        msg = f"vectors name {', '.join(unknown)}, which are not live waypoints; nothing written"
        raise RefusedError(msg)
    for sym, vec, source in triples:
        update(state, sym, Update(vector=vec, vector_source=source), now)
    return len(triples)


def repair_counter(state: State) -> tuple[int, int]:
    """Raise a counter that lags a claimed symbol to the highest one claimed, and never lower it.

    ⚑⚑ RAISE-ONLY (W355): `add` refuses on a lagging counter (D8) and names it; this is the
    recorded repair that replaces the hand edit. Lowering would re-issue a burned symbol, so a
    counter that lags nothing is refused rather than "repaired" to anything.

    Returns:
        the (old, new) counter.

    Raises:
        RefusedError: when no claimed symbol is above the counter.

    """
    claimed = [
        n
        for rec in (*state.waypoints, *state.residue)
        if (n := symbol_number(text(rec, "symbol"))) is not None
    ]
    top = max(claimed, default=0)
    old = state.counter
    if top <= old:
        msg = f"repair refused, nothing written: counter={old} lags no claimed symbol"
        raise RefusedError(msg)
    state.doc["counter"] = top
    return old, top


def _next_symbol(state: State, kind: str) -> str:
    """Take the next symbol of the namespace declared for `kind` (W2410).

    ⚑ THE WORK COUNTER STAYS `State.counter`, the one `add` always read; any other namespace takes
    its number from its own counter in the document, so an occurrence never moves the work count.

    Returns:
        the symbol, prefix and number.

    Raises:
        RefusedError: when no namespace is declared for `kind` or its counter cannot be read;
            nothing is taken.

    """
    rows = {row.kind: row for row in namespaces.load()}
    row = rows.get(kind)
    if row is None:
        msg = f"add refused, nothing minted: no namespace is declared for kind {kind!r}"
        raise RefusedError(msg)
    if row.prefix == "W":
        counter = state.counter + 1
        state.doc["counter"] = counter
        return f"W{counter}"
    try:
        return namespaces.allocate(state.doc, row)
    except namespaces.NamespaceError as exc:
        msg = f"add refused, nothing minted: {exc}"
        raise RefusedError(msg) from exc


def _minted_for(state: State, draft: Draft) -> str:
    """Find the card an episode key already minted in the draft's own namespace (W2410).

    ⚑ THE KEY IS SCOPED BY KIND: one key under `--namespace occurrence` and under the work default
    is two cards, so a retry never returns the other namespace's symbol. A kind nobody declared has
    no namespace to search; `_next_symbol` refuses it by name.

    Returns:
        the symbol, or "" when no card of that namespace carries the key.

    """
    row = next((r for r in namespaces.load() if r.kind == draft.kind), None)
    if row is None:
        return ""
    for rec in (*state.waypoints, *state.residue):
        symbol = text(rec, "symbol")
        if text(rec, "episode") == draft.episode and symbol.startswith(row.prefix):
            return symbol
    return ""


def add(state: State, draft: Draft, now: str) -> str:
    """Mint the next symbol as a ready waypoint, validating first.

    ⚑ A DRAFT WITH AN EPISODE KEY MINTS ONCE (W2410): a retried mint of the same episode, live or
    in residue, returns that card's symbol and changes nothing, so a retry after a crash cannot
    issue a second A card for one occurrence.

    Returns:
        the minted symbol, or the existing card's symbol on a retried episode.

    Raises:
        RefusedError: on an empty title or a malformed edge; the counter is untouched.

    """
    if not draft.title.strip():
        msg = "add refused, nothing minted: the title is empty"
        raise RefusedError(msg)
    refuse_bundled(draft.title)
    bad = _bad_edges(draft.enables)
    if bad:
        msg = f"add refused, nothing minted: enables {bad} are not W<n> or repo:W<n> symbols"
        raise RefusedError(msg)
    # ⚑⚑ A SYMBOL IS NEVER ISSUED TWICE (skill section 2). A counter that lags a claimed symbol
    # would re-mint it: measured 2026-09-25 (nemik: rosettapkg W6), counter=5 with W6 in residue
    # minted a LIVE W6. Refused, not skipped past: a lagging counter is a finding for the file's
    # owner, which `--check` names; `add` never repairs it (D8), `--repair-counter` does (W355).
    claimed = [
        n
        for rec in (*state.waypoints, *state.residue)
        if (n := symbol_number(text(rec, "symbol"))) is not None and n > state.counter
    ]
    if claimed:
        msg = (
            f"add refused, nothing minted: counter={state.counter} lags claimed "
            f"W{max(claimed)}; run --check, then --repair-counter REASON"
        )
        raise RefusedError(msg)
    if any(ch.isspace() for ch in draft.caused_by):
        msg = f"add refused, nothing minted: caused_by {draft.caused_by!r} is not one token"
        raise RefusedError(msg)
    _refuse_witness(draft.witness or None)
    refuse_witness_lang(draft.witness or None, draft.witness_lang or None)
    if draft.episode and (known := _minted_for(state, draft)):
        return known
    sym = _next_symbol(state, draft.kind)
    state.waypoints.append(
        {
            "symbol": sym,
            "title": draft.title,
            "status": "ready",
            "enables": list(draft.enables),
            "touches": list(draft.touches),
            "blocked_on": [],
            "blocked_kind": None,
            "next_bounded_step": draft.next_step,
            "evidence": "",
            "issued_at": now,
            "minted_during": minted_during(state, now),
            "caused_by": draft.caused_by or None,
            "last_worked": None,
            "ticks_blocked": 0,
            **({"witness": draft.witness} if draft.witness else {}),
            **({"witness_lang": draft.witness_lang} if draft.witness_lang else {}),
            **({"episode": draft.episode} if draft.episode else {}),
        }
    )
    return sym


def atomize(
    state: State,
    parent: str,
    titles: Iterable[str],
    now: str,
    given: tuple[tuple[str, ...], str | None] = ((), None),
) -> list[str]:
    """Mint one child per title under `parent` and block the parent on them (W1089).

    ⚑ THE STANDING REMEDY FOR A CARD TOO COARSE TO LAND, AS ONE VERB: every child is ready, names
    the parent as the card it enables and as its cause, and the parent becomes a blocked umbrella
    whose `blocked_on` is its earlier blockers plus the new children (kind `agent`, since a child is
    this queue's own card). `given` is a blocker list and a kind for the CHILDREN (W2380,
    nemik:W2100): `--atomize` ignored `--blocked-on` and left them ready; now each child is
    blocked on it. A parent held on a human is refused: that hold is the operator's to lift
    (standing rule 5), and atomizing must not turn it into an agent block. Nothing is saved when
    any step refuses, so a bundled title leaves no half-minted set.

    Returns:
        the children's symbols, in title order.

    Raises:
        RefusedError: with no title, a parent that is not live or is held on a human, or any
            child title `add` refuses.

    """
    names = list(titles)
    if not names:
        msg = f"atomize {parent}: no child titles given, nothing minted"
        raise RefusedError(msg)
    held = find(state, parent)
    if text(held, "status") == "blocked" and text(held, "blocked_kind") == "human":
        msg = f"atomize {parent}: it is held on a human; only the operator lifts that hold"
        raise RefusedError(msg)
    # ⚑ `add` READS `State.counter`, a snapshot of the load, so a second mint from the same State
    # would re-issue the first symbol and be refused as lagging. Each mint gets a State that shares
    # the document and records the counter the previous mint reached.
    children: list[str] = []
    current = state
    for title in names:
        sym = add(current, Draft(title, enables=(parent,), caused_by=parent), now)
        children.append(sym)
        if given[0]:
            blocker = Update(blocked_on=given[0], blocked_kind=given[1] or "agent")
            update(current, sym, blocker, now)
        current = State(
            state.doc, state.waypoints, state.residue, symbol_number(sym) or 0, state.root
        )
    blockers = (*strlist(find(state, parent), "blocked_on"), *children)
    block = Update(status="blocked", blocked_kind="agent", blocked_on=blockers)
    update(state, parent, block, now)
    return children


def drop(state: State, sym: str, reason: str, now: str, died: dict[str, str] | None = None) -> None:
    """Move a live waypoint to residue (skill section 5); the reason is required.

    ⚑ `died` is the gate it died at and the arm it was judged against (W851), stored on the
    residue entry beside the reason when the caller gives it, so a dropped waypoint says where.

    Raises:
        RefusedError: on an empty reason, or a symbol that is not live.

    """
    if not reason.strip():
        msg = f"drop {sym}: a reason is required"
        raise RefusedError(msg)
    w = find(state, sym)
    state.waypoints.remove(w)
    # ⚑ A WITHHELD CARD STAYS WITHHELD WHEN DROPPED (W1840): residue is exported too, and an entry
    # that lost the flag would publish a card its repo withheld.
    kept = {"withheld": True} if w.get("withheld") is True else {}
    state.residue.append(
        {
            "symbol": sym,
            "title": text(w, "title"),
            "dropped_at": now,
            "reason": reason,
            "recoverable": True,
            **kept,
            **(died or {}),
        }
    )


def skip(state: State, sym: str, reason: str, now: str) -> None:
    """Record a symbol the counter issued that no waypoint or residue entry holds (W847).

    ⚑ A GAP IS A SYMBOL ISSUED AND NEVER STORED (gcalculus W30: the counter skipped it once, cause
    unknown), and `--check` fails on it forever because `--drop` only moves an existing waypoint,
    `--repair-counter` only raises a lagging counter, and `--add` mints the NEXT number. This is the
    one verb for it: it files the symbol in residue with the reason, marked `skipped`, so every
    symbol 1..counter still resolves and nothing is invented about what it once was.

    ⚑ IT REFUSES EVERYTHING BUT A REAL GAP: a symbol that already exists (that is `--drop`'s job),
    one above the counter (that is not issued, and recording it would let a later `--add` collide),
    or a malformed one. The reason is required.

    Raises:
        RefusedError: on a blank reason, a symbol that is not `W<n>`, one above the counter, or one
            already in waypoints or residue.

    """
    if not reason.strip():
        msg = f"skip {sym}: a reason is required"
        raise RefusedError(msg)
    number = symbol_number(sym)
    if number is None:
        msg = f"skip {sym!r}: not a W<n> symbol"
        raise RefusedError(msg)
    if number > state.counter:
        msg = f"skip {sym}: above the counter ({state.counter}), so it was never issued"
        raise RefusedError(msg)
    if any(text(r, "symbol") == sym for r in (*state.waypoints, *state.residue)):
        msg = f"skip {sym}: already in waypoints or residue; use --drop for a live waypoint"
        raise RefusedError(msg)
    state.residue.append(
        {
            "symbol": sym,
            "title": "(skipped symbol)",
            "dropped_at": now,
            "reason": reason,
            "recoverable": False,
            "skipped": True,
        }
    )


def action_for(count: int) -> Action:
    """Map a blocked-tick count to what it is owed: backoff at 1, 2, 4, 8, escalate once at 16.

    Returns:
        the action.

    """
    if count == ESCALATE_TICK:
        return Action.ESCALATE
    return Action.NUDGE if count in NUDGE_TICKS else Action.QUIET


def prune_done(state: State) -> list[str]:
    """Drop blockers that are this queue's own waypoints and are now done.

    ⚑ A PARENT BLOCKED ON FINISHED CHILDREN READS AS STUCK (nemik:W55, 2026-09-27): after an
    atomize, nemik W17 stayed blocked on [W45 done, W46 done, W47]. Only a LOCAL symbol can be
    checked here, so a foreign `repo:W<n>` or an agent name is kept. A list that empties returns
    the item to ready; a list that only shrinks restarts its blocked count, as `--update` does.

    ⚑ EVERY OPEN CARD, NOT ONLY A BLOCKED ONE (W1381): a ready or working card whose `blocked_on`
    still names a done card loses that entry too (see `model.relieve`); a done or dropped card is
    history and is left alone.

    Returns:
        the symbols returned to ready, in queue order.

    """
    done = {text(w, "symbol") for w in state.waypoints if text(w, "status") == "done"}
    freed: list[str] = []
    for w in state.waypoints:
        on = strlist(w, "blocked_on")
        kept = [b for b in on if b not in done]
        if text(w, "status") in {"done", "dropped"} or kept == on:
            continue
        if relieve(w, kept):
            freed.append(text(w, "symbol"))
    return freed


def bump_blocked(state: State, exclude: frozenset[str]) -> list[Nudge]:
    """Count one more blocked tick on every blocked waypoint not excluded.

    Returns:
        one Nudge per bumped waypoint, in queue order.

    """
    out: list[Nudge] = []
    for w in state.waypoints:
        sym = text(w, "symbol")
        if text(w, "status") != "blocked" or sym in exclude:
            continue
        count = ticks(w) + 1
        w["ticks_blocked"] = count
        out.append(
            Nudge(
                sym,
                count,
                action_for(count),
                tuple(strlist(w, "blocked_on")),
                text(w, "blocked_kind"),
            )
        )
    return out


def external_blockers(nudge: Nudge) -> tuple[str, ...]:
    """Name the blockers of a card that are not this queue's own waypoints.

    Returns:
        the blockers that are a `repo:W<n>`, an operator ask or any other party; empty for a card
        waiting only on local work.

    """
    return tuple(b for b in nudge.blocked_on if not (b[:1] == "W" and b[1:].isdigit()))


def nudge_summary(nudges: Iterable[Nudge]) -> list[str]:
    """Render the default report of `--bump-blocked`: counts, and rows for parties only.

    ⚑ NUDGING IS FOR PARTIES (mtools:W961, substrate:W318). A card blocked only on a LOCAL waypoint
    is waiting on work, not on a person, so it can owe no nudge; one row per blocked card cost
    substrate about 300 lines a quiet tick and defeated the back-off rule, since at
    `ticks_blocked=1` every card is due. The report is a count line, then one row per distinct
    EXTERNAL blocker that has a card due, with the cards behind it, most cards first. The
    per-card listing is `--verbose`; `ticks_blocked` counting is untouched.

    Returns:
        the count line, then the rows.

    """
    bumped = list(nudges)
    groups: dict[tuple[str, ...], list[Nudge]] = {}
    for nudge in bumped:
        key = external_blockers(nudge)
        if key:
            groups.setdefault(key, []).append(nudge)
    due = {k: c for k, c in groups.items() if any(n.action is not Action.QUIET for n in c)}
    rows = []
    for _negative, key in sorted((-len(cards), key) for key, cards in due.items()):
        cards = due[key]
        worst = Action.ESCALATE if any(c.action is Action.ESCALATE for c in cards) else Action.NUDGE
        names = ",".join(c.symbol for c in cards)
        rows.append(f"{worst} {'; '.join(key)[:100]} ({len(cards)} cards behind it: {names})")
    return [f"bumped {len(bumped)} cards, {len(due)} nudges due", *rows]


def arm(state: State, job_id: str, now: str) -> None:
    """Record the verified job and the heartbeat (skill section 4.3).

    ⚑ THE OUTGOING `job_id` BECOMES `predecessor_job_id` BEFORE IT IS OVERWRITTEN: it is the job
    the re-arm must delete. Re-recording the same id keeps the predecessor it already had.

    Raises:
        RefusedError: on an empty job id.

    """
    if not job_id.strip():
        msg = "armed: the job id is empty"
        raise RefusedError(msg)
    previous = text(state.doc, "job_id")
    if previous and previous != job_id:
        state.doc["predecessor_job_id"] = previous
    state.doc["job_id"] = job_id
    state.doc["heartbeat"] = now


def set_preamble(state: State, lines: list[str]) -> None:
    """Store the standing rules the payload emits verbatim.

    Raises:
        RefusedError: when every line is blank (clear it instead).

    """
    if not any(line.strip() for line in lines):
        msg = "preamble has 0 non-blank lines; use --preamble-clear"
        raise RefusedError(msg)
    state.doc["preamble"] = lines


def set_standing(state: State, lines: list[str]) -> int:
    """Store the standing list the payload emits verbatim, one rule per non-blank line (W862).

    ⚑ THE LIST HAD NO WRITER: `preamble` has `--preamble-set` and `--preamble-clear`, but the
    `standing` list could only be edited by hand in the JSON, which breaks the one-writer rule and
    left a stale rule ('run .claude/gen_warrants.py', retired 2026-10-03) in every payload since.
    It is SET whole, like `enables`: a rule left out of the file is a rule retired, a visible edit.

    Returns:
        how many rules were stored.

    Raises:
        RefusedError: when no line is non-blank (a list with nothing in it is a clear, and a
            payload with no standing rules is a decision, not a side effect of an empty file).

    """
    rules = [line.strip() for line in lines if line.strip()]
    if not rules:
        msg = "standing has 0 non-blank lines; an empty list is refused, not stored"
        raise RefusedError(msg)
    state.doc["standing"] = rules
    return len(rules)


def clear_preamble(state: State) -> int:
    """Remove the stored preamble.

    Returns:
        how many lines were removed.

    """
    count = len(strlist(state.doc, "preamble"))
    state.doc.pop("preamble", None)
    return count
