# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Read nemik's ratchet pace file and say which ratchets this repository still owes (W1920).

nemik writes one verdict row per ratchet to `ratchet-pace.json` (nemik:W997): a head line carrying
`as_of` and `window`, then one flat object per line with `repo`, `ratchet`, `state`, `observed` and
`required`, the numbers as quoted text. This module READS it and never recomputes it (the fact is
nemik's, W990). A repository whose ratchet is `behind` owes paydown, and the commit gate may refuse
a commit that lowers none (the wiring is a later step of W1920).

⚑ AN UNSATISFIABLE REQUIREMENT IS IGNORED (github-8f 2026-10-26, nemik:W1105): a ratchet whose
required fall exceeds the entries its own file holds cannot be paid (panflute: required 6 against 1
entry), and a refusal on it would punish a debt nobody can pay. The entries are counted from the
file; a file whose entries cannot be counted (a JSON document) is never judged unsatisfiable,
because an unknown stays unknown and the requirement stands.
⚑ A FLAT JSON LIST OF `<repo>:<id>` STRINGS COUNTS ONLY THE REPO'S OWN IDS (W2937, nemik:W2546,
design approved by github-82 2026-11-26): the fall owed is the required fall capped at that own
share, and none when the share is 0, so a repo is never charged for ids only their owners can
supersede.
⚑ A ROW THAT DOES NOT PARSE IS SKIPPED AND COUNTED, NEVER READ AS OK: `read_rows` returns how many
lines it could not read, so a caller can say the file was partly unread.
"""

import json
import os
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import cast

from mikemol.hooks import admission, repin_admission, runproc, stacksnap
from mikemol.hooks.round_wire import STALE, published_at
from mikemol.hooks.stackfreeze import SNAP_ENV
from mikemol.hooks.stackrun import Item, items_of
from mikemol.hooks.stacksnap import QUEUE_FILES

BEHIND = "behind"
ENV = "MIKEMOL_PACE_FILE"
_COUNTED = (".txt", ".tsv")
_GLOB = "*?["
_QUEUE_FILES = QUEUE_FILES
_QUEUE = ".claude/paths-forward.json"
_OPEN = ("ready", "working", "blocked")


@dataclass(frozen=True, slots=True)
class Row:
    """One ratchet's verdict as nemik wrote it."""

    repo: str
    ratchet: str
    state: str
    observed: int
    required: int


@dataclass(frozen=True, slots=True)
class Owed:
    """A ratchet this repository must pay down: what is required, what fell, what it holds."""

    ratchet: str
    required: int
    observed: int
    entries: int | None


def _row(text: str) -> Row | None:
    """Read one row line.

    Returns:
        the Row, or None when the line is not a flat object with the five fields.

    """
    try:
        raw = cast("object", json.loads(text))
    except json.JSONDecodeError:
        return None
    if not isinstance(raw, dict):
        return None
    fields = cast("dict[str, object]", raw)
    try:
        return Row(
            str(fields["repo"]),
            str(fields["ratchet"]),
            str(fields["state"]),
            int(str(fields["observed"])),
            int(str(fields["required"])),
        )
    except (KeyError, ValueError):
        return None


def read_rows(text: str) -> tuple[list[Row], int]:
    """Read the pace file's rows, skipping its head line.

    Returns:
        the rows in file order, and the number of non-blank lines after the head that were not
        rows.

    """
    lines = [line for line in text.splitlines() if line.strip()]
    rows: list[Row] = []
    unread = 0
    for line in lines[1:]:
        row = _row(line)
        if row is None:
            unread += 1
        else:
            rows.append(row)
    return rows, unread


def _ids_of(root: Path, ratchet: str) -> list[str] | None:
    # The strings of a ratchet file that is a flat JSON list of strings; None for anything else.
    try:
        doc: object = json.loads((root / ratchet).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, list):
        return None
    items = cast("list[object]", doc)
    strings = [i for i in items if isinstance(i, str)]
    return strings if len(strings) == len(items) else None


def _owner(ident: str) -> str:
    # The repo an id names: the text before its first colon; an id with none is the caller's own.
    return ident.partition(":")[0] if ":" in ident else ""


def entries_in(root: Path, ratchet: str, repo: str = "") -> int | None:
    """Count the entries of a ratchet file THIS repository can lower.

    ⚑ A FLAT JSON LIST OF `<repo>:<id>` STRINGS COUNTS ONLY THE IDS THAT NAME `repo` (W2937,
    nemik:W2546): nemik's retro baselines hold other repos' ids, which nemik cannot supersede, so
    charging nemik a fall for them asked for what only their owners can pay. An id with no prefix
    is the repo's own. Without a `repo`, or for any other JSON, the entries stay unknown.

    Returns:
        the non-blank lines that are not comments of a `.txt` or `.tsv` file; the own ids of a
        flat JSON list of strings; None when it is another kind or cannot be read (the entries are
        then unknown).

    """
    path = root / ratchet
    if path.suffix == ".json":
        ids = _ids_of(root, ratchet) if repo else None
        return None if ids is None else sum(1 for i in ids if _owner(i) in {"", repo})
    if path.suffix not in _COUNTED:
        return None
    try:
        body = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    return sum(1 for line in body.splitlines() if line.strip() and not line.startswith("#"))


def _per_file_rules(text: str) -> int | None:
    # The (file, rule) pairs of [tool.ruff.lint.per-file-ignores]: ratchet's exemptions.count
    # without a tracked-file list. A glob key counts once here and once per file there, so a
    # rule dropped from a key moves both the same way, which is all a before/after test reads.
    try:
        node: object = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None
    for key in ("tool", "ruff", "lint", "per-file-ignores"):
        if not isinstance(node, dict):
            return None
        fields = cast("dict[str, object]", node)
        if key not in fields:
            return 0
        node = fields[key]
    if not isinstance(node, dict):
        return None
    table = cast("dict[str, object]", node)
    if not all(isinstance(rules, list) for rules in table.values()):
        return None
    return sum(len(cast("list[object]", rules)) for rules in table.values())


def counted(ratchet: str, text: str) -> int | None:
    """Count what a ratchet file's text holds, the number the census holds it to.

    Returns:
        the per-file-ignores rules of a `.toml`; the non-blank, non-comment lines of a `.txt` or
        `.tsv`; None for any other kind or a text that does not parse (the count is then unknown).

    """
    suffix = Path(ratchet).suffix
    if suffix == ".toml":
        return _per_file_rules(text)
    if suffix in _COUNTED:
        return sum(1 for line in text.splitlines() if line.strip() and not line.startswith("#"))
    return None


def falls(root: Path, files: Sequence[stacksnap.Frozen], ratchet: str) -> bool:
    """Say whether a stack's frozen file lowers a ratchet's counted value below HEAD's (W3654).

    ⚑ A TOUCH IS NOT A PAYDOWN: a stack that rewrites a ratchet file and lowers its count by
    nothing (a global ignore dropped from a pyproject that counts per-file rules only: atomicwrite
    1 to 1, importdag 3 to 3) paid nothing, and the guard read it as the paydown. The count of the
    LAST frozen blob (the one that lands) is read against HEAD's.
    ⚑ FAILS CLOSED: a blob or a HEAD text git cannot read is no fall, and so is a ratchet new at
    HEAD (a birth row judges that). A ratchet the stack does not freeze (touched as a directory or
    a per-module part), and one of a kind nobody counts, keep the touch they had.

    Returns:
        True when the ratchet's count falls, or when no count can be compared by kind.

    """
    last = {file.path: file.blob for file in files}
    if ratchet not in last:
        return True
    blob = last[ratchet]
    head = _git_text(root, ["show", f"HEAD:{ratchet}"])
    new = _git_text(root, ["cat-file", "blob", blob]) if blob else ""
    if head is None or new is None:
        return False
    before, after = counted(ratchet, head), counted(ratchet, new)
    if before is None and after is None:
        return True
    return before is not None and after is not None and after < before


def foreign_owners(root: Path, ratchet: str, repo: str) -> list[str]:
    """Name the other repos whose ids a JSON ratchet holds, for a note on a skipped ratchet.

    Returns:
        the sorted repo names before the colon of each id that is not `repo`'s, or none.

    """
    ids = _ids_of(root, ratchet) or []
    return sorted({_owner(i) for i in ids if _owner(i) not in {"", repo}})


def unmatchable(ratchet: str) -> bool:
    """Say whether no stack path can ever satisfy a ratchet key.

    ⚑ A GLOB KEY IS A SENSOR DEFECT, NOT DEBT (github-94, github:W59, mtools:W2244): the pace
    file once carried the row `*.py`, which `entries_in` cannot count and `_touches` cannot
    match (a stack path equals a file, never a pattern), so the guard asked for something no
    stack can do. A key with a wildcard is reported UNMATCHABLE and is never owed.

    Returns:
        True when the key holds `*`, `?` or `[`.

    """
    return any(char in ratchet for char in _GLOB)


def owed(rows: Iterable[Row], repo: str, root: Path) -> list[Owed]:
    """List the ratchets of `repo` that are behind and whose requirement can be met.

    Returns:
        one Owed per behind row of the repo whose requirement does not exceed the entries its file
        holds (or whose entries are unknown), in file order.

    """
    out: list[Owed] = []
    for row in rows:
        if row.repo != repo or row.state != BEHIND or unmatchable(row.ratchet):
            continue
        held = entries_in(root, row.ratchet, repo)
        required = row.required
        if held is not None and row.ratchet.endswith(".json"):
            # ⚑ A MIXED LIST IS CAPPED, NOT SKIPPED (github-82, 2026-11-26): the repo owes the fall
            # its own ids can pay, and nothing when it holds none.
            if held == 0:
                continue
            required = min(required, held)
        elif held is not None and required > held:
            continue
        out.append(Owed(row.ratchet, required, row.observed, held))
    return out


def pace_path() -> Path:
    """Find the pace file.

    Returns:
        the path named by MIKEMOL_PACE_FILE, else `ratchet-pace.json` in luthen's nemik-export tree.

    """
    named = os.environ.get(ENV)
    return (
        Path(named) if named else Path.home() / ".local/share/luthen/nemik-export/ratchet-pace.json"
    )


def split_dir(ratchet: str) -> str:
    """Name the directory a ratchet kept one file per module would live in (W2192).

    ⚑ A BASELINE KEPT PER MODULE IS STILL THE SAME RATCHET (nemik on W2186): `mypy-baseline.json`
    split into `mypy-baseline.d/<module>.json` keeps its name and its summed value, and a stack that
    lowers only its own module's file must count as touching it.

    Returns:
        the ratchet's path without its last suffix, plus `.d/` (`x/mypy-baseline.json` gives
        `x/mypy-baseline.d/`); the whole path plus `.d/` when its name has no suffix.

    """
    head, _, name = ratchet.rpartition("/")
    stem = name.rsplit(".", 1)[0] if "." in name else name
    return f"{head}/{stem}.d/" if head else f"{stem}.d/"


def _touches(paths: Iterable[str], ratchet: str) -> bool:
    """Say whether any path is the ratchet's file, a directory holding it, or one of its parts.

    Returns:
        True when a path names the ratchet, holds it, or is a file in its per-module directory
        (`split_dir`).

    """
    parts = split_dir(ratchet)
    return any(
        p == ratchet or ratchet.startswith(p.rstrip("/") + "/") or p.startswith(parts)
        for p in paths
    )


def paydown_cards(queue: object, ratchet: str) -> list[str]:
    """Name the open cards that pay a ratchet down: those touching `file:<ratchet>`.

    The `!w` suffix on a tag is ignored (nemik:W988).

    Returns:
        the symbols, in queue order.

    """
    raw = cast("dict[str, object]", queue).get("waypoints") if isinstance(queue, dict) else None
    cards = cast("list[object]", raw) if isinstance(raw, list) else []
    tag = f"file:{ratchet}"
    out: list[str] = []
    for card in cards:
        if not isinstance(card, dict):
            continue
        fields = cast("dict[str, object]", card)
        touches = fields.get("touches")
        held = cast("list[object]", touches) if isinstance(touches, list) else []
        tags = [str(t).removesuffix("!w") for t in held]
        if fields.get("status") in _OPEN and tag in tags:
            out.append(str(fields.get("symbol")))
    return out


def operator_held(queue: object, ratchet: str) -> bool:
    """Say whether a ratchet's paydown waits only on an operator decision (github-8f, W1920).

    ⚑ A ROW AWAITING AN OPERATOR IS NOT REFUSABLE: panflute's last allowlist entry cannot be paid
    without a policy the operator has not chosen (W1977, github:W63), and refusing every commit on
    a debt nobody but the operator can move traps a turn on something the session cannot fix. The
    hold is real only when there IS a paydown card, it is open, and EVERY such card is blocked on
    a human; one ready or working card means the debt is payable and the row stays owed.

    Returns:
        True when the open cards touching `file:<ratchet>` are all blocked with kind `human`.

    """
    raw = cast("dict[str, object]", queue).get("waypoints") if isinstance(queue, dict) else None
    cards = cast("list[object]", raw) if isinstance(raw, list) else []
    tag = f"file:{ratchet}"
    open_cards: list[dict[str, object]] = []
    for card in cards:
        if not isinstance(card, dict):
            continue
        fields = cast("dict[str, object]", card)
        touches = fields.get("touches")
        held = cast("list[object]", touches) if isinstance(touches, list) else []
        if fields.get("status") in _OPEN and tag in [str(t).removesuffix("!w") for t in held]:
            open_cards.append(fields)
    return bool(open_cards) and all(
        c.get("status") == "blocked" and c.get("blocked_kind") == "human" for c in open_cards
    )


def _foreign_note(rows: Iterable[Row], directory: Path) -> str:
    # ⚑ A BASELINE WHOSE IDS ARE ALL ANOTHER REPO'S IS SAID, NEVER SILENT (W2937): the repos named.
    held_by_others = [
        f"{r.ratchet} ({', '.join(foreign_owners(directory, r.ratchet, directory.name))})"
        for r in rows
        if r.repo == directory.name
        and r.state == BEHIND
        and not unmatchable(r.ratchet)
        and r.ratchet.endswith(".json")
        and entries_in(directory, r.ratchet, directory.name) == 0
    ]
    if not held_by_others:
        return ""
    return f" (NOT OWED, every id is another repo's: {'; '.join(held_by_others)})"


@dataclass(frozen=True, slots=True)
class Clearance:
    """What can clear a stack beyond its paths: the row check and the count compare (W3654)."""

    admitted: Callable[[], bool] | None = None
    falling: Callable[[str], bool] | None = None


def stack_reason(
    directory: Path,
    stack_paths: Iterable[str],
    now: datetime,
    pace_file: Path | None = None,
    clearance: Clearance | None = None,
) -> str | None:
    """Judge a submitted stack against the repository's paydown pace.

    ⚑ NO PACE MEANS NO REFUSAL, in every way the pace can be absent: no file, an unreadable file or
    queue, a stamp missing or older than the round's staleness bound, no rows behind for this repo,
    or only rows nobody can pay. A guard that refuses on a missing input traps a turn on something
    the session cannot fix.
    ⚑ A STACK OF QUEUE FILES ALONE IS ADMITTED (a queue-state commit), and so is any stack that
    touches a ratchet this repository owes AND whose `falling` answers that its counted value
    falls (W3654): a touch that lowers nothing is no paydown. Without `falling` (a caller that
    holds paths only) the touch stands as it was.
    ⚑ A PINNED ROW IS ASKED LAST (W2301), only for a stack that would otherwise be refused, so an
    honest paydown never spends one: `admitted` answers whether a row in `admission.ROWS` is
    exactly this change. It forgives no debt; the row is spent by its trailer at landing.

    Returns:
        the reason to refuse, naming each owed ratchet, its required and observed fall and the
        paydown cards to take; None when the stack may wait.

    """
    admitted = clearance.admitted if clearance is not None else None
    falling = clearance.falling if clearance is not None else None
    try:
        text = (pace_file or pace_path()).read_text(encoding="utf-8")
        queue: object = json.loads((directory / _QUEUE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    stamp = published_at(text)
    if stamp is None or now - stamp > STALE:
        return None
    rows, _ = read_rows(text)
    behind = [
        o for o in owed(rows, directory.name, directory) if not operator_held(queue, o.ratchet)
    ]
    paths = list(stack_paths)
    if not behind or (paths and all(p in _QUEUE_FILES for p in paths)):
        return None
    paid = [
        o for o in behind if _touches(paths, o.ratchet) and (falling is None or falling(o.ratchet))
    ]
    if paid:
        return None
    if admitted is not None and admitted():
        return None
    lines = []
    for o in behind:
        cards = ", ".join(paydown_cards(queue, o.ratchet)) or "none named: add one touching it"
        lines.append(
            f"{o.ratchet}: required fall {o.required}, observed {o.observed}; "
            f"paydown cards: {cards}"
        )
    skipped = sorted(
        {
            r.ratchet
            for r in rows
            if r.repo == directory.name and r.state == BEHIND and unmatchable(r.ratchet)
        }
    )
    note = f" (UNMATCHABLE, not owed: {', '.join(skipped)})" if skipped else ""
    note += _foreign_note(rows, directory)
    return (
        f"{directory.name} is behind its ratchet paydown and this stack lowers none of the "
        f"ratchets it owes ({'; '.join(lines)}): land a stack that touches one{note}"
    )


REBASELINES = "rebaselines.json"


def _git_text(root: Path, argv: Sequence[str]) -> str | None:
    # What git printed for `argv` in `root`; None when git failed, so a failed read never
    # reads as an empty one.
    # N8: a name git prints that is not UTF-8 cannot be read as text, and is no answer.
    # D4: read EXACTLY, line endings kept, so a CRLF reaches the clause R comparison.
    try:
        done = runproc.run_exact(["git", "-C", str(root), *argv])
    except UnicodeDecodeError:
        return None
    return done.stdout if done.returncode == 0 else None


def _birth_clear(row: admission.Row, root: Path, files: Sequence[stacksnap.Frozen]) -> bool:
    # Whether a birth row's accident checks pass; a repair row has none.
    return _birth_problem(row, root, files) is None


def _birth_problem(row: admission.Row, root: Path, files: Sequence[stacksnap.Frozen]) -> str | None:
    # A birth row also passes its accident checks (W2309): the ratchet file is new at HEAD and
    # the stack's frozen rebaselines.json carries the entry citing the pinned record.
    # ⚑ FAILS CLOSED: a git read that fails, or a rebaselines blob that cannot be read, refuses.
    if row.kind != admission.BIRTH:
        return None
    listing = _git_text(root, ["ls-tree", "-r", "--name-only", "-z", "HEAD"])
    if listing is None:
        return "HEAD could not be listed"
    # N1: the landing keeps the LAST file for a path, so the last blob is what lands.
    blobs = [f.blob for f in files if f.path == REBASELINES]
    blob = blobs[-1] if blobs else ""
    entry = _git_text(root, ["cat-file", "blob", blob]) if blob else None
    return admission.accident(row, frozenset(listing.split("\0")), entry)


def _repin_clear(root: Path, files: Sequence[stacksnap.Frozen]) -> bool:
    # Whether the stack is a repin (clause R); the sha it brings is `_repin_sha`'s.
    return _repin_sha(root, files) is not None


def _head_modes(root: Path) -> dict[str, tuple[str, str]] | None:
    # path -> (file mode, blob sha) of HEAD's tree; None when HEAD cannot be listed.
    listing = _git_text(root, ["ls-tree", "-r", "-z", "HEAD"])
    if listing is None:
        return None
    modes: dict[str, tuple[str, str]] = {}
    for record in listing.split("\0"):
        meta, _, path = record.partition("\t")
        if path:
            mode, _kind, blob = meta.split(" ")
            modes[path] = (mode, blob)
    return modes


def _mode_clear(file: stacksnap.Frozen, head: Mapping[str, tuple[str, str]]) -> bool:
    # N2: a pinned file is a regular file and keeps the mode HEAD gave it, so a link or a
    # flipped execute bit is no part of a repin.
    if not file.blob:
        return True
    held = head.get(file.path, (file.mode, ""))[0]
    return file.mode in {"100644", "100755"} and held == file.mode


def _repin_sha(root: Path, files: Sequence[stacksnap.Frozen]) -> str | None:
    # Clause R (W2301 v4, W2311): the stack is a repin when every non-queue file is repin-owned
    # and each text file differs from HEAD's only by the vendored sha. The judgement is
    # `repin_admission.admits`; this reads HEAD's and the frozen text for it.
    # ⚑ FAILS CLOSED: a path whose text cannot be read, HEAD that cannot be listed, or a path
    # frozen twice at different bytes (the later hides the earlier) is no repin.
    head = _head_modes(root)
    if head is None:
        return None
    held: dict[str, str] = {}
    old: dict[str, str | None] = {}
    new: dict[str, str | None] = {}
    for file in files:
        if file.path in QUEUE_FILES:
            continue
        if held.setdefault(file.path, file.blob) != file.blob or not _mode_clear(file, head):
            return None
        if file.path in repin_admission.TEXT_FILES:
            old[file.path] = _git_text(root, ["show", f"HEAD:{file.path}"])
            new[file.path] = _git_text(root, ["cat-file", "blob", file.blob]) if file.blob else None
        else:
            # D1: a wheel is read by its blob id, so an existing path with other bytes shows.
            old[file.path] = head[file.path][1] if file.path in head else None
            new[file.path] = file.blob or None
    # W2342: the tree AFTER the stack is judged, so the pin texts the stack leaves alone (never the
    # README) and every wheel HEAD holds are read too. FAILS CLOSED: a text git cannot read is no
    # repin.
    untouched: dict[str, str | None] = {}
    for path in repin_admission.PIN_TEXTS - old.keys():
        if path in head:
            text = _git_text(root, ["show", f"HEAD:{path}"])
            if text is None:
                return None
            untouched[path] = text
    wheels = {
        path: blob
        for path, (_mode, blob) in head.items()
        if path.startswith("vendor/wheels/") and path.endswith(".whl")
    }
    return repin_admission.new_sha(old, new, untouched, wheels)


def _admitted_by(
    root: Path, waypoints: Sequence[str], env: Mapping[str, str], rows: Sequence[admission.Row]
) -> Callable[[], bool]:
    # Whether a pinned row is exactly this stack, read from the FROZEN snapshot the submit made.
    # ⚑ NO SNAPSHOT MEANS NO ADMISSION: an unreadable or absent snapshot never admits.
    def check() -> bool:
        named = env.get(SNAP_ENV, "")
        frozen = stacksnap.load(Path(named)) if named else None
        if frozen is None:
            return False
        files = [f for entry in frozen for f in entry]
        row = admission.admitting(rows, root.name, waypoints, files)
        if row is not None:
            return _birth_clear(row, root, files)
        return _repin_clear(root, files)

    return check


def admitted_ident(
    root: Path,
    items: Sequence[Item],
    env: Mapping[str, str],
    rows: Sequence[admission.Row] = admission.ROWS,
    now: datetime | None = None,
) -> str | None:
    """Name the pinned row a stack NEEDS and matches, for the Admission trailer (W2312).

    ⚑ A ROW IS SPENT ONLY WHEN IT WAS NEEDED: a stack the pace would admit anyway (a paydown, queue
    state, no pace) answers None, so an honest landing never writes the trailer and never spends a
    row. ⚑ IT READS THE ITEMS BEING LANDED, not the stack file judged at submit, so the row that
    admits a stack at landing is judged on the bytes that land (the re-check against the refrozen
    snapshot, W2301 point 4).

    Returns:
        the row's `<repo>/<card>` id, or None when the pace asks nothing or no row is this stack.

    """
    named = env.get(ENV)
    paths = [path for item in items for path in item.paths]
    pace = Path(named) if named else None
    frozen = [file for item in items for file in item.files or ()]
    falling = partial(falls, root, frozen)
    clearance = Clearance(falling=falling)
    if stack_reason(root, paths, now or datetime.now(UTC), pace, clearance) is None:
        return None
    row = admission.admitting(rows, root.name, [item.waypoint for item in items], frozen)
    if row is None:
        # CLAUSE R LEAVES ITS MARK (the f1710762 review): a repin that cleared the pace with no
        # row is named in the trailer by the one sha it brought.
        sha = _repin_sha(root, frozen)
        return None if sha is None else f"{root.name}/repin-{sha}"
    return row.ident() if _birth_clear(row, root, frozen) else None


def landing_refusal(
    root: Path,
    items: Sequence[Item],
    env: Mapping[str, str],
    rows: Sequence[admission.Row] = admission.ROWS,
    now: datetime | None = None,
) -> str | None:
    """Judge the items being landed against the pace, again, at the landing (W2330, B1).

    ⚑ THE LANDING FAILS CLOSED: the submit admitted the stack on the pace of THEN, and a row's
    accident checks can fail between then and now (a peer lands the ratchet file). A stack
    the pace still refuses, that no row clears on the bytes that land, must not become a
    commit, whether or not a trailer would have been written.

    Returns:
        what `stack_reason` says when it refuses and no row clears it; None otherwise.

    """
    named = env.get(ENV)
    paths = [path for item in items for path in item.paths]
    pace = Path(named) if named else None
    frozen = [file for item in items for file in item.files or ()]
    falling = partial(falls, root, frozen)
    reason = stack_reason(root, paths, now or datetime.now(UTC), pace, Clearance(falling=falling))
    if reason is None:
        return None
    row = admission.admitting(rows, root.name, [item.waypoint for item in items], frozen)
    if row is not None:
        problem = _birth_problem(row, root, frozen)
        if problem is None:
            return None
        return f"{reason}; the birth row {row.ident()} did not clear: {problem}"
    if _repin_clear(root, frozen):
        return None
    return reason


def needs_admission(
    root: Path,
    items: Sequence[Item],
    env: Mapping[str, str],
    now: datetime | None = None,
) -> bool:
    """Say whether the pace would refuse these items without a row or a repin (W2333, B1).

    ⚑ A GROUP THAT NEEDS AN ADMISSION IS JUDGED ALONE ON LANDED HEAD: a birth's accident checks and
    a repin's one-new-sha test read HEAD, and the HEAD a train round judges is the round's start,
    not the HEAD after the groups before it land. The train ends the round before such a group.

    Returns:
        True when `stack_reason` refuses the items' paths on their own.

    """
    named = env.get(ENV)
    paths = [path for item in items for path in item.paths]
    pace = Path(named) if named else None
    frozen = [file for item in items for file in item.files or ()]
    falling = partial(falls, root, frozen)
    clearance = Clearance(falling=falling)
    return stack_reason(root, paths, now or datetime.now(UTC), pace, clearance) is not None


def refusal(
    root: Path,
    stack_file: Path,
    env: Mapping[str, str],
    rows: Sequence[admission.Row] = admission.ROWS,
) -> str | None:
    """Judge a submitted stack file against the paydown pace, as the other submit refusals do.

    Returns:
        what `stack_reason` says for the paths of every entry, now; None when the stack file cannot
        be read or the pace asks nothing (MIKEMOL_PACE_FILE names the pace file, as the round's
        variable names the round).

    """
    items = items_of(stack_file)
    if isinstance(items, str):
        return None
    named = env.get(ENV)
    paths = [path for item in items for path in item.paths]
    admitted = _admitted_by(root, [item.waypoint for item in items], env, rows)
    held = env.get(SNAP_ENV, "")
    snap = stacksnap.load(Path(held)) if held else None
    frozen = [file for entry in snap or () for file in entry]
    return stack_reason(
        root,
        paths,
        datetime.now(UTC),
        Path(named) if named else None,
        Clearance(admitted, partial(falls, root, frozen)),
    )
