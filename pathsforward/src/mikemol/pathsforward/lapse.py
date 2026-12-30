# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Return a working card to ready when nothing backs its mark past the learned bound (W4935).

⚑ A MARK NOTHING BACKS MISDIRECTS EVERY READER (operator, 2026-12-29; the writer's own reading,
2026-12-30: luthen-observability 389 stale marks, mtools 188), and four times it was relieved by
hand and never by a mechanism (W2195, nemik:W2681, W3309, W4935). The lapse is that mechanism, at
tick-open only: it NEVER refuses a mark, because the Stop hook asks for the mark before any ref can
exist, so the mark is made and the grace runs.

⚑ A CARD IS LAPSED ONLY IF THE RECONCILER JUDGES IT STALE, which is to say neither gating, nor
kept by `keptworking.backed`, nor landed, and only once its mark is older than
`keptworking.bound`. A card with an open blocker goes to blocked, as the reconciler proposes. Each
lapse writes one `lapse` ledger line (the writer's own `status` line for the move is written by
the mutation as for any status change); the count of those lines per repository is the series
nemik:W3327 reads. The first time a ref backs a mark, one `kept` line records it: that line
is the sample the bound is learned from.

⚑ ARMED BY A CONSTANT, AFTER THE HOST READ THE FIRST DRY LISTING (2026-12-30: 190 working, 12
kept, 6 landed, 162 would lapse): it goes live when this lands. While `ARMED` is False the
tick-open prints what it would do and writes nothing, and a test sets it so.
"""

import os
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from mikemol.pathsforward import inflight, keptworking, landed, reconcile
from mikemol.pathsforward.ledger import Entry, Parsed
from mikemol.pathsforward.model import Json, RefusedError, State, text

ARMED = True
_UNKNOWN = float("inf")
DAY = 86400.0
MECHANISM = "lapse"
READ_REFS = "work refs could not be read (is git on PATH?)"


@dataclass(frozen=True)
class Reads:
    """The three readings of what backs a card, each a seam so a test hands in its own."""

    refs: Callable[[Path, Collection[str]], dict[str, keptworking.Tip] | None]
    live: Callable[[Path], Collection[str]]
    procs: Callable[[Path], dict[str, str]]


def real_reads(proc: Path, own: int) -> Reads:
    """Build the readings that ask git, the commit queue's count file and `/proc`.

    Returns:
        the readings.

    """
    return Reads(
        refs=lambda root, wanted: keptworking.read_refs(root, landed.run_git, wanted),
        live=inflight.read,
        procs=lambda root: keptworking.running(proc, own, root),
    )


def host_reads() -> Reads:
    """Build the real readings for this process on this host.

    Returns:
        the readings.

    """
    return real_reads(Path("/proc"), os.getpid())


def working(state: State) -> frozenset[str]:
    """Name the working cards, the only ones whose refs are worth testing.

    Returns:
        their symbols.

    """
    return frozenset(text(w, "symbol") for w in state.waypoints if text(w, "status") == "working")


@dataclass(frozen=True)
class Backing:
    """What keeps each working card, and the cards whose only unlanded ref has gone quiet."""

    held: dict[str, str]
    parked: dict[str, keptworking.Tip]


def bound_of(entries: Sequence[Parsed], now: datetime) -> keptworking.Bound:
    """Learn the bound from the ledger's lags, or the declared default.

    Returns:
        the bound.

    """
    return keptworking.bound(keptworking.lags(entries, now))


def backing(
    root: Path,
    reads: Reads,
    wanted: Collection[str],
    *,
    bound: keptworking.Bound,
    now: datetime,
) -> Backing:
    """Read every card that something backs, and why, and the cards a quiet ref no longer keeps.

    Returns:
        the card mapped to an ACTIVE ref name, `live stack` or `process <pid>`, and the parked tips.

    Raises:
        RefusedError: when git could not say which refs exist, since no answer is not no refs.

    """
    tips = reads.refs(root, wanted)
    if tips is None:
        raise RefusedError(READ_REFS)
    active, parked = keptworking.split_active(tips, now.timestamp(), bound.seconds)
    return Backing(keptworking.backed(active, reads.live(root), reads.procs(root)), parked)


@dataclass(frozen=True)
class Lapse:
    """One working card to return: where it goes, how old its mark is and where that was read."""

    symbol: str
    proposal: str
    age: float
    source: str
    parked: str = ""


def _worked(card: Json) -> datetime | None:
    try:
        return datetime.fromisoformat(text(card, "last_worked") or text(card, "issued_at"))
    except ValueError:
        return None


def age_of(card: Json, marked: Mapping[str, datetime], now: datetime) -> tuple[float, str]:
    """Count how long a card has been marked: from its ledger line, else from `last_worked`.

    Returns:
        the age in seconds (infinite when no stamp reads: unknown is not fresh) and where it came
        from, `ledger` or `last_worked`.

    """
    at = marked.get(text(card, "symbol"))
    if at is not None:
        return (now - at).total_seconds(), "ledger"
    worked = _worked(card)
    return ((now - worked).total_seconds() if worked else _UNKNOWN), "last_worked"


def _quiet(tip: keptworking.Tip) -> str:
    return f"{tip.ref}, last commit {datetime.fromtimestamp(tip.at, UTC):%Y-%m-%d}"


def plan(
    state: State,
    judged: "Judged",
    marked: Mapping[str, datetime],
    now: datetime,
    limit: float,
) -> list[Lapse]:
    """Pick the cards to return: the STALE verdicts whose mark is older than the bound.

    Returns:
        one lapse per such card, in queue order, naming the quiet ref when one is the reason.

    """
    by_symbol = {text(w, "symbol"): w for w in state.waypoints}
    quiet = judged.parked
    out: list[Lapse] = []
    for verdict in judged.found:
        card = by_symbol.get(verdict.symbol)
        if verdict.kind != reconcile.STALE or card is None:
            continue
        age, source = age_of(card, marked, now)
        if age > limit:
            tip = quiet.get(verdict.symbol)
            out.append(
                Lapse(verdict.symbol, verdict.proposal, age, source, _quiet(tip) if tip else "")
            )
    return out


def _days(age: float) -> str:
    return "an unreadable time" if age == _UNKNOWN else f"{age / DAY:.1f}d"


def reason(lapse: Lapse, bound: keptworking.Bound) -> str:
    """Spell why a card lapses, for the evidence and the ledger.

    Returns:
        one line with no backtick and no newline; a parked ref is named with its last commit date,
        so the work can be found again.

    """
    marked = f"marked {_days(lapse.age)} ago by its {lapse.source}; {bound.words()}"
    if lapse.parked:
        return (
            f"parked: {lapse.parked}, quiet past the bound (the bound of an unbacked mark, a "
            f"stand-in); {marked}"
        )
    return f"no ref, live stack or process backs it; {marked}"


def apply(
    state: State, lapses: Sequence[Lapse], bound: keptworking.Bound, stamp: str
) -> list[Entry]:
    """Return each lapsed card to its proposed status and write why into its evidence.

    Returns:
        the `lapse` ledger entries to append, one per card changed.

    """
    by_symbol = {text(w, "symbol"): w for w in state.waypoints}
    entries: list[Entry] = []
    for item in lapses:
        card = by_symbol[item.symbol]
        why = reason(item, bound)
        card["status"] = item.proposal
        old = text(card, "evidence")
        note = f"{stamp[:10]}: lapsed to {item.proposal}: {why}"
        card["evidence"] = f"{old} | {note}" if old else note
        entries.append(Entry("lapse", item.symbol, f"working>{item.proposal}", MECHANISM, why))
    return entries


def first_refs(
    state: State, entries: Sequence[Parsed], marked: Mapping[str, datetime], held: Mapping[str, str]
) -> list[Entry]:
    """Note the first time a ref backs each current mark: the sample the bound is learned from.

    Returns:
        one `kept` entry per working card that a ref now backs and whose latest mark has none.

    """
    owed = keptworking.unnoted(entries, marked)
    working = {text(w, "symbol") for w in state.waypoints if text(w, "status") == "working"}
    return [
        Entry(keptworking.KEPT, sym, keptworking.FIRST_REF, MECHANISM, held[sym])
        for sym in sorted(owed & working)
        if held.get(sym, "").startswith(keptworking.REF_ROOTS)
    ]


@dataclass(frozen=True)
class Judged:
    """What the reconciler said, and what it was told backs each card."""

    found: Sequence[reconcile.Verdict]
    held: Mapping[str, str]
    parked: Mapping[str, keptworking.Tip] = field(default_factory=dict)


def run(
    state: State,
    entries: Sequence[Parsed],
    now: datetime,
    judged: Judged,
    *,
    write: bool,
) -> tuple[list[str], list[Entry]]:
    """Judge the lapse of every working card and, with a write, apply it.

    `judged` is the reconciler's verdicts computed with `held` as what backs a card, so the
    lapse, the reconciler and `--working-stale` read one criterion.

    Returns:
        the lines to print, then the ledger entries to append once the queue is saved.

    """
    found, held = judged.found, judged.held
    marked = keptworking.marks(entries)
    bound = keptworking.bound(keptworking.lags(entries, now))
    lapses = plan(state, judged, marked, now.astimezone(UTC), bound.seconds)
    verb = "SET" if write else "WOULD SET"
    lines = [f"lapse {x.symbol}: {verb} {x.proposal} ({reason(x, bound)})" for x in lapses]
    # ⚑ LEARN WHILE UNARMED (host): the `kept` lines change no card, so they are written whatever
    # ARMED says, or the bound could not learn in the dry period and would start on its default.
    entries_out: list[Entry] = first_refs(state, entries, marked, held)
    if write:
        entries_out += apply(state, lapses, bound, now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    kept = sum(1 for v in found if v.kind == reconcile.KEPT)
    tail = "" if write else " (dry run)"
    counts = f"{len(found)} working, {kept} kept, {len(lapses)} lapsed"
    lines.append(f"lapse: {counts}; {bound.words()}{tail}")
    return lines, entries_out
