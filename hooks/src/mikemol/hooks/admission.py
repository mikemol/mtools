# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A pinned row admits ONE reviewed change past the paydown pace, byte for byte (W2301, W2310).

The pace guard refuses a stack that lowers none of the ratchets its repository owes. A row is the
narrow exception the design allows: it pins a repository, a card and, for each path, the BLOB the
change must carry, so admission is "this exact change", never "anything in these paths".

⚑ NOTHING HERE FORGIVES A DEBT. A row lets one reviewed change land; no ratchet value is waived, and
a spent row is inert (`stackland` refuses a second `Admission:` trailer for it).

⚑ A ROW IS A LITERAL IN THIS FILE, REVIEWED AS THE CHANGE THAT ADDS IT. There is no generic class
of ROWS and no repository-side declaration: a repository cannot admit itself, because the table
is part of the pinned guard it runs. `ROWS` holds only rows a reviewed change added, each citing its
review and the operator's record.
THE ONE SHAPE RULE OUTSIDE THE TABLE is clause R (`repin_admission`): a software update that
brings exactly one new vendored sha and changes nothing else, named by the design
(.claude/design/W2301-pace-input-admission.md, the route by which a row reaches nemik), which
forgives no debt and leaves an `Admission: <repo>/repin-<sha>` mark at the landing. Its warrant
is github-14's extension of the pinned-repoint ruling (host line 126887) to a stack past the
pace, not an operator ruling; the operator was told and may overrule it.

⚑ THE JUDGEMENT IS PURE: it reads the stack's waypoints and its FROZEN files (`stacksnap.Frozen`,
path, mode and blob as they were at submit) and nothing else. Queue files ride free, as everywhere
in the guard.

CONSUMED BY: the pace guard (`ratchet_pace`), once wired (W2310's next step), and the landing paths
that write the `Admission:` trailer (W2312).
"""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from mikemol.hooks import birth_checks
from mikemol.hooks.stacksnap import QUEUE_FILES, Frozen

REPAIR = "repair"
BIRTH = "birth"
_REGULAR_MODES = frozenset({"100644", "100755"})


@dataclass(frozen=True, slots=True)
class Row:
    """One pinned admission: the repository, the card and the blob of each path it admits.

    A birth row also names the ratchet file it creates, the rise it declares (`old` to `new`)
    and the operator record (`<uuid>:<line>`) the stack's rebaselines entry must cite.

    A stack of several cards names the first in `card`, which is the id its `Admission:` trailer
    carries, and the others in `cards`: the stack's waypoints must be exactly those cards,
    so a missing card and an extra card are each refused.
    """

    repo: str
    card: str
    blobs: Mapping[str, str] = field(default_factory=dict)
    review: str = ""
    kind: str = REPAIR
    ratchet: str = ""
    old: int = 0
    new: int = 0
    record: str = ""
    cards: tuple[str, ...] = ()

    def ident(self) -> str:
        """Name the row as the `Admission:` trailer carries it.

        Returns:
            `<repo>/<card>`, the id `stackland` reads as an exact line.

        """
        return f"{self.repo}/{self.card}"


# A row is added by a reviewed change to this file, each citing its own review and the operator's
# record. ⚑ Both rows below are luthen-observability's last owed ratchet (portage_inert), approved
# one-use and byte-pinned by the operator in the host session of 2027-01-01 (github:W577): "Yes."
# to the two rows, and "Yes. Tell luthen to rebuild stack 1 with the two extra allow entries and
# cut stack 2 as the one-line fix." Stack 1 is its held portage row and its allowed entries as one
# stack of two cards; stack 2 is the one-line tmpdir fix, which lands only after stack 1 is main.
_REVIEW = (
    "github:W577, the operator's approvals of 2027-01-01 in the host session: Yes. to two "
    "byte-pinned one-use admission rows, and Yes. to rebuilding stack 1 with the two extra "
    "allow entries and cutting stack 2 as the one-line fix"
)
_TMPDIR_CONF = "host/portage/make.conf.d/luthen-tmpdir.conf"
ROWS: tuple[Row, ...] = (
    Row(
        repo="luthen-observability",
        card="W4819",
        cards=("W4990",),
        review=_REVIEW,
        blobs={
            "host/files.json": "034d58ec67d7c98d626ca272b417a70300d4f557",
            "host/portage/make.conf": "ac4f6dd327a109da6c6fc8fd84e184e170be08c3",
            "policy/host_targets/data.json": "d51f630e232b13d20004f1668bf3d432b2c4c036",
            "BUILD.bazel": "234147c362b6c078b2652050fb46b37292307c6f",
            "checks/unit_tests.bzl": "f094477c19d146b3bf9c60554005435252121ed7",
            "checks/portage_make_conf_test.py": "ff42a2a6b23f581eb6b7c1f68c07c15b4c1ccfed",
            "checks/apply_sets/host.json": "523667671d0019180a0c49033f09dfc4d7615f07",
            "checks/md0_trace_ship.py": "48c8ccfbd79c5d073fa16720a462f531d673c036",
            "checks/md0_trace_ship_test.py": "03cbf84d43dfb0d8273ad0b263fdda6643406096",
            "host/otlp_producers.json": "b311bb6a44144547a6264b6d6c596f491e48129b",
            "docs/w4990-mutants.json": "8654f620073affc077adadce9f77dea7ab08fbeb",
        },
    ),
    Row(
        repo="luthen-observability",
        card="W4998",
        review=_REVIEW,
        blobs={_TMPDIR_CONF: "5521f574cc51fac409a7331cb5eb681a2e5a9655"},
    ),
)


def _frozen_blobs(frozen: Iterable[Frozen]) -> dict[str, str]:
    # The stack's non-queue files by path. A path frozen twice keeps the LAST blob, as the landing
    # does (a later entry's file replaces an earlier one's in the cumulative index).
    return {f.path: f.blob for f in frozen if f.path not in QUEUE_FILES}


def _birth_fields_problem(row: Row) -> str | None:
    """Say why a birth row lacks what a birth must pin (N4, N5).

    Returns:
        the reason; None when it pins its operator record and names a ratchet among its paths.

    """
    if not row.record:
        return "the birth row pins no operator record"
    if row.ratchet not in row.blobs:
        return f"the birth row's ratchet {row.ratchet!r} is not among its pinned paths"
    return None


def _row_problem(row: Row) -> str | None:
    """Say why a row is not a reviewed, pinned change before any stack is looked at.

    Returns:
        the reason; None for a row of a known kind that pins a path, cites its review and, for a
        birth, pins its record and names its ratchet. The kind is a closed set: a misspelt one is
        refused, never read as a repair that skips the birth checks.

    """
    if not row.blobs:
        return "the row pins no path, so it admits nothing"
    if not row.review:
        return "the row cites no cold review, so it is not a reviewed change"
    if row.kind not in {REPAIR, BIRTH}:
        return f"unknown row kind {row.kind!r}: a row is a repair or a birth"
    return _birth_fields_problem(row) if row.kind == BIRTH else None


def _carried_problem(row: Row, held_files: Sequence[Frozen]) -> str | None:
    """Say why the bytes the stack carries for a pinned path are not the pin (N6).

    ⚑ AN EARLIER ENTRY'S BYTES COUNT: the landing keeps the last file for a path, so an earlier
    entry with other bytes would be hidden by a later one that matches. The mode must be a regular
    file's.

    Returns:
        the reason; None when every entry before a path's last carries the pinned blob and every
        pinned file has a regular mode.

    """
    for path, pinned in row.blobs.items():
        carried = [f for f in held_files if f.path == path and f.blob]
        if any(f.blob != pinned for f in carried[:-1]):
            return f"{path} is carried at a blob the row does not pin"
        if any(f.mode not in _REGULAR_MODES for f in carried):
            return f"{path} is not a regular file"
    return None


def _cards_problem(row: Row, named: set[str]) -> str | None:
    """Say why the stack's waypoints are not exactly the row's cards.

    Returns:
        the reason; None when they are the same set. A one-card row says `not only <card>`, and a
        row with further cards names the whole set it wants.

    """
    wanted = {row.card, *row.cards}
    if named == wanted:
        return None
    if not row.cards:
        return f"the stack's waypoints {sorted(named)} are not only {row.card}"
    return f"the stack's waypoints {sorted(named)} are not exactly {sorted(wanted)}"


def refusal(row: Row, waypoints: Iterable[str], frozen: Iterable[Frozen]) -> str | None:
    """Say why a stack is not the change a row pins, if it is not.

    Returns:
        the reason, naming the card, path or blob that differs; None when every entry's waypoint is
        the row's card and the stack's non-queue files are exactly the pinned paths at the pinned
        blobs.

    """
    named = set(waypoints)
    held_files = list(frozen)
    held = _frozen_blobs(held_files)
    extra = sorted(set(held) - set(row.blobs))
    missing = sorted(set(row.blobs) - set(held))
    changed = [path for path in sorted(row.blobs) if path in held and held[path] != row.blobs[path]]
    reasons = [
        _row_problem(row),
        _cards_problem(row, named),
        _carried_problem(row, held_files),
        f"the stack carries a path the row does not pin: {extra[0]}" if extra else None,
        f"the row pins a path the stack does not carry: {missing[0]}" if missing else None,
        f"{changed[0]} is not the pinned blob (the stack holds {held[changed[0]] or 'a deletion'})"
        if changed
        else None,
    ]
    return next((reason for reason in reasons if reason is not None), None)


def accident(row: Row, head_paths: Collection[str], rebaselines: str | None) -> str | None:
    """Run the birth row's accident checks (W2309); a repair row has none.

    Args:
        row: the row that matched the stack.
        head_paths: the paths HEAD holds.
        rebaselines: the stack's frozen rebaselines.json text, None when it has none.

    Returns:
        why this birth looks like an accident; None for a repair row and for a birth no
        check refuses.

    """
    if row.kind != BIRTH:
        return None
    return birth_checks.absent_at_head(head_paths, row.ratchet) or birth_checks.warrant_matches(
        rebaselines, row.ratchet, row.old, row.new, row.record
    )


def admitting(
    rows: Sequence[Row], repo: str, waypoints: Iterable[str], frozen: Iterable[Frozen]
) -> Row | None:
    """Find the row that admits this stack, if any.

    Returns:
        the first row for `repo` that `refusal` accepts; None when none does (an unknown card, an
        extra path and a changed byte all read as no row, never as an exception).

    """
    held = list(frozen)
    named = list(waypoints)
    for row in rows:
        if row.repo == repo and refusal(row, named, held) is None:
            return row
    return None
