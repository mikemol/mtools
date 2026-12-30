# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""What backs a working card, and how long a mark may go unbacked (W4935, nemik:W2681).

⚑ ONE CRITERION FOR THREE READERS: `--working-stale`, the reconciler's STALE verdict and the lapse
all ask `backed`, so none of them can call a card stale that another calls kept. A working card is
KEPT while a `refs/wip/*` or `refs/review/*` ref carries a commit whose patch main does not hold
(`git cherry` prints a `+`; a train replayed and landed under new shas keeps nothing) and names
the card by its number in the ref's last component (`pr-w3332`, `w4427-r1`), while a live stack
in the commit queue names it, or while a process running now names it in its argv.
`refs/wip/unmapped*` are protection snapshots of unreviewed worktrees and are never read as a
claim.

⚑ THE PROCESS ARM IS WIDER THAN NEMIK:W2681 WROTE IT DOWN. Its one process keep (a full-suite gate
running for refs/review/w2610) was a judgment, not a rule; the rule here is the card's own symbol
in a running process's argv, with the writer's own invocations left out (they name a card to edit
it, not to work it).

⚑ THE GRACE IS LEARNED FROM HOW LONG A MARK TAKES TO GAIN ITS FIRST REF, NOT FROM HOW LONG THE
REPOSITORY GOES BETWEEN LANDINGS (host, 2026-12-30): the Stop hook asks for the mark before any ref
can exist, and a bound that is the longest landing gap only grows, so one long freeze would set it
for good and nothing would ever lapse. The sample is the ledger's own `kept` line (written the
first time a ref backs a mark) against the `status ..>working` line before it; the bound is the
90th percentile of the last 30 days of them, and a declared default while fewer than five exist.
⚑ THE MARK TIME IS THE LEDGER'S, NOT `last_worked`, which moves on every evidence append, so a card
someone keeps annotating would never lapse. A mark with no ledger line (an older one) falls back to
`last_worked`, which is never older than the mark, so the fallback can only lapse a card LATER.
"""

import math
import re
import stat
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from mikemol.pathsforward import ledger, lock
from mikemol.pathsforward.landed import Run

WINDOW_DAYS = 30
QUANTILE = 0.9
MIN_SAMPLES = 5
DEFAULT_BOUND_S = 2 * 86400.0
"""The grace while the ledger holds fewer than `MIN_SAMPLES` marks that gained a ref."""
REF_ROOTS = ("refs/wip/", "refs/review/")
SNAPSHOT = "unmapped"
STACK = "live stack"
KEPT = "kept"
FIRST_REF = "first-ref"
_CARD = re.compile(r"(?<![0-9a-z])w([0-9]+)(?![0-9])", re.IGNORECASE)
_WRITER = "paths-forward"
_ARGV_WORDS = 64
MAIN = "refs/heads/main"
_LISTING = "--format=%(refname) %(ahead-behind:refs/heads/main) %(committerdate:unix)"
_COLUMNS = 4
Owner = Callable[[Path], Path | None]
"""Name the queue root that owns a `/proc/<pid>` entry; None when it cannot be placed."""


@dataclass(frozen=True)
class Tip:
    """A work ref that carries unlanded work, and when its newest commit was made."""

    ref: str
    at: int


def cards_in(word: str) -> list[str]:
    """Name the cards a word spells as `W<n>`, in any case, not inside a longer token.

    Returns:
        the symbols in order of appearance; none for a word with no card number.

    """
    return [f"W{found.group(1)}" for found in _CARD.finditer(word)]


def ref_cards(ref: str) -> list[str]:
    """Name the cards a work ref claims: its last component's numbers, never a snapshot's.

    Returns:
        the symbols; none for a ref outside `refs/wip` and `refs/review`, and none for one with a
        component under it that starts `unmapped`.

    """
    if not ref.startswith(REF_ROOTS):
        return []
    parts = ref.split("/")[2:]
    if any(part.startswith(SNAPSHOT) for part in parts):
        return []
    return cards_in(parts[-1]) if parts else []


def _newest_first(row: tuple[int, str, int]) -> tuple[int, str]:
    """Order refs by commit date, newest first, and by name on a tie.

    Returns:
        the sort key.

    """
    return -row[0], row[1]


def candidates(listing: str) -> dict[str, list[Tip]]:
    """Read `for-each-ref` rows of `<ref> <ahead> <behind> <date>` into each card's refs to test.

    Returns:
        the card mapped to every ref that names it and carries commits off main by ancestry, newest
        first (a tie by name), each with its newest commit's time; a row that does not read is
        skipped, never counted as backing.

    """
    rows: list[tuple[int, str, int]] = []
    for text in listing.splitlines():
        parts = text.split()
        if len(parts) == _COLUMNS and parts[1].isdigit() and parts[3].isdigit():
            rows.append((int(parts[3]), parts[0], int(parts[1])))
    found: dict[str, list[Tip]] = {}
    for date, ref, ahead in sorted(rows, key=_newest_first):
        if ahead > 0:
            for card in ref_cards(ref):
                found.setdefault(card, []).append(Tip(ref, date))
    return found


def is_live(patches: str) -> bool:
    """Say whether `git cherry` found a commit whose patch main does not hold.

    Returns:
        True when at least one line starts with `+`; a ref whose lines are all `-` was landed by
        content, under other shas.

    """
    return any(line.startswith("+") for line in patches.splitlines())


def read_refs(root: Path, run: Run, wanted: Collection[str]) -> dict[str, Tip] | None:
    """Ask git which work refs still carry unlanded work, for the cards wanted.

    ⚑ PATCH EQUIVALENCE, NOT ANCESTRY (host, from luthen's measurement): a train replayed and landed
    under new shas leaves refs that are not ancestors of main, and reading them as work kept 311 of
    389 working cards. Per card the refs are tried newest first and the first with a `+` line backs
    it, so the common case costs one `git cherry`, and a card whose newest ref is landed but whose
    older cut still carries a `+` is KEPT: an older unlanded cut is still work. A ref is tried once
    however many cards it names; refs of cards not wanted and refs level with main are never tried.

    Returns:
        the card to tip map (the ref and the time of its newest commit, which `split_active`
        judges); None when git could not answer, which is not an empty map: a caller that read none
        as no backing would lapse every card.

    """
    roots = [r.rstrip("/") for r in REF_ROOTS]
    listing = run(["git", "-C", str(root), "for-each-ref", _LISTING, *roots])
    if listing is None:
        return None
    live: dict[str, bool] = {}
    found: dict[str, Tip] = {}
    for card, tips in candidates(listing).items():
        if card not in wanted:
            continue
        for tip in tips:
            if tip.ref not in live:
                patches = run(["git", "-C", str(root), "cherry", MAIN, tip.ref])
                if patches is None:
                    return None
                live[tip.ref] = is_live(patches)
            if live[tip.ref]:
                found[card] = tip
                break
    return found


def split_active(
    tips: Mapping[str, Tip], now_s: float, limit: float
) -> tuple[dict[str, str], dict[str, Tip]]:
    """Split the unlanded refs into the ones still being worked and the ones gone quiet.

    ⚑ A REF IS NECESSARY BUT NOT ENOUGH (host, from the operator's 2026-11-24 ruling: working is
    fine when the ref is on a mechanical path to landing): a ref whose newest commit is older than
    `limit` seconds is PARKED, and keeps no card. The limit is the same learned bound as an
    unbacked mark's, a stand-in until the lapse series shows the quiet-ref gap needs learning of
    its own.

    Returns:
        the card mapped to its active ref's name, and the card mapped to its parked tip.

    """
    active: dict[str, str] = {}
    parked: dict[str, Tip] = {}
    for card, tip in tips.items():
        if now_s - tip.at <= limit:
            active[card] = tip.ref
        else:
            parked[card] = tip
    return active, parked


def process_cwd(entry: Path) -> Path | None:
    """Read where a process runs, by reading its `cwd` entry's own target, not following it.

    Returns:
        the directory; None when the process is gone or not ours to read.

    """
    try:
        return (entry / "cwd").readlink()
    except OSError:
        return None


def queue_root(here: Path) -> Path | None:
    """Find the queue a directory belongs to: its nearest ancestor holding a queue file.

    ⚑ NEAREST, NOT ANY (host): the fleet root's queue sits above every repo's, so a cwd under it
    would belong to it too; a cwd inside a repo with a queue of its own belongs to that one.
    Read paths only, nothing followed or created; a directory or link named like the queue
    file is not a queue.

    Returns:
        the directory holding `.claude/paths-forward.json` nearest to `here` (itself first);
        None when no ancestor does.

    """
    for folder in (here, *here.parents):
        try:
            mode = (folder / ".claude" / "paths-forward.json").lstat().st_mode
        except OSError:
            continue
        if stat.S_ISREG(mode):
            return folder
    return None


def process_owner(entry: Path) -> Path | None:
    """Place a process in a queue by where it runs.

    Returns:
        the queue root nearest its cwd; None when its cwd cannot be read or no queue holds it.

    """
    here = process_cwd(entry)
    return None if here is None else queue_root(here)


def running(proc: Path, own: int, root: Path, owner_of: Owner = process_owner) -> dict[str, str]:
    """Name the cards a process of this queue names in its argv, leaving the writer out.

    ⚑ SCOPED BY QUEUE (host): argv alone is repo-blind, so a `claude --bg --name "... (W533)"`
    would keep W533 in every queue, and a scratchpad path holding `w197` would keep W197
    anywhere. A process counts only when the NEAREST queue above its cwd is `root`, so a peer
    session in a repo under the fleet root keeps nothing in the fleet root's queue.

    Returns:
        the card mapped to `process <pid>` for the first such process by pid; a process that
        cannot be read or placed is skipped.

    """
    found: dict[str, str] = {}
    pids = sorted(int(p.name) for p in proc.iterdir() if p.name.isdigit())
    for pid in pids:
        if pid == own:
            continue
        if owner_of(proc / str(pid)) != root:
            continue
        try:
            raw = (proc / str(pid) / "cmdline").read_bytes()
        except OSError:
            continue
        argv = raw.decode("utf-8", "replace").split("\0")[:_ARGV_WORDS]
        if any(_WRITER in word for word in argv):
            continue
        for word in argv:
            for card in cards_in(word):
                found.setdefault(card, f"process {pid}")
    return found


def backed(
    refs: Mapping[str, str], live: Collection[str], procs: Mapping[str, str]
) -> dict[str, str]:
    """Join the three arms into card to the reason it is kept, a ref's name winning.

    Returns:
        the card mapped to a ref name, `live stack` or `process <pid>`.

    """
    out = dict(procs)
    out.update(dict.fromkeys(live, STACK))
    out.update(refs)
    return out


def read_ledger(path: Path) -> list[ledger.Parsed]:
    """Read the structured lines of a ledger file; a missing file and legacy lines read as none.

    Returns:
        the parsed lines in file order.

    """
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return []
    parsed = (ledger.parse(text) for text in raw.splitlines())
    return [p for p in parsed if isinstance(p, ledger.Parsed)]


def _at(stamp: str) -> datetime | None:
    return lock.parse_time(stamp)


def _is_mark(entry: ledger.Entry) -> bool:
    return entry.kind == "status" and entry.outcome.endswith(">working")


def _is_first_ref(entry: ledger.Entry) -> bool:
    return entry.kind == KEPT and entry.outcome == FIRST_REF


def marks(entries: Iterable[ledger.Parsed]) -> dict[str, datetime]:
    """Find when each card last went to working, from the lines where its status changed.

    Returns:
        the card mapped to the newest such stamp.

    """
    found: dict[str, datetime] = {}
    for line in entries:
        at = _at(line.stamp)
        if _is_mark(line.entry) and at is not None:
            sym = line.entry.symbol
            if sym not in found or at >= found[sym]:
                found[sym] = at
    return found


def unnoted(entries: Iterable[ledger.Parsed], marked: Mapping[str, datetime]) -> set[str]:
    """Name the marked cards with no `kept` line since their latest mark.

    Returns:
        the cards whose first backing ref has not been written down for the current mark.

    """
    noted: dict[str, datetime] = {}
    for line in entries:
        at = _at(line.stamp)
        entry = line.entry
        if _is_first_ref(entry) and at is not None:
            noted[entry.symbol] = max(at, noted.get(entry.symbol, at))
    return {sym for sym, at in marked.items() if sym not in noted or noted[sym] < at}


def lags(entries: Sequence[ledger.Parsed], now: datetime) -> list[float]:
    """List how long marks took to gain a first ref, over the window ending now.

    Returns:
        seconds from a card's working line to the `kept` line that followed it, one per such
        line inside the last `WINDOW_DAYS` days.

    """
    since = now - timedelta(days=WINDOW_DAYS)
    marked: dict[str, datetime] = {}
    out: list[float] = []
    for line in entries:
        at = _at(line.stamp)
        entry = line.entry
        if at is None:
            continue
        if _is_mark(entry):
            marked[entry.symbol] = at
        elif (
            _is_first_ref(entry)
            and entry.symbol in marked
            and at >= max(since, marked[entry.symbol])
        ):
            out.append((at - marked[entry.symbol]).total_seconds())
    return out


@dataclass(frozen=True)
class Bound:
    """How long a mark may go unbacked, and whether the ledger taught it."""

    seconds: float
    samples: int
    learned: bool

    def words(self) -> str:
        """Say the bound for a line: its hours and where it came from.

        Returns:
            `bound 3.0h, learned from 12 marks` or `bound 48.0h, default (3 marks)`.

        """
        hours = f"{self.seconds / 3600:.1f}h"
        if self.learned:
            return f"bound {hours}, learned from {self.samples} marks"
        return f"bound {hours}, default ({self.samples} marks)"


def bound(samples: Sequence[float]) -> Bound:
    """Take the 90th percentile of the lags, by nearest rank, or the default when too few.

    ⚑ A HIGH QUANTILE, NOT THE MAXIMUM: one mark that waited days for its ref cannot move it.

    Returns:
        the bound.

    """
    if len(samples) < MIN_SAMPLES:
        return Bound(DEFAULT_BOUND_S, len(samples), learned=False)
    ordered = sorted(samples)
    rank = math.ceil(QUANTILE * len(ordered))
    return Bound(ordered[rank - 1], len(ordered), learned=True)
