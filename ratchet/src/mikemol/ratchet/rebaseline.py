# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A ratchet may RISE only with a written, warranted re-baseline in the same change (W2024).

    <repo>/rebaselines.json:   {"rebaselines": [{"ratchet": "stubs/x-allowlist.txt", "old": 1,
        "new": 2, "reason": "upstream-dictated name, operator chose (a)",
        "warrant": "bde02714-1533-475a-b934-d2ce58024a15:104181"}]}

⚑ ONE MECHANISM FOR EVERY RATCHET (github-8f, the operator's "find the common structure",
2026-10-26): a declared ratchet (`ratchets.json`) and a dist's own census (`ratchet-preview.txt`
and the baselines the name classifier finds) are the same ROWS of `fleetcensus.census_repo`, so one
comparison over rows covers both. A value that rose against the tree before the change, with no
entry whose `old` and `new` are exactly that rise, is refused. A fall needs nothing: paydown is
what a ratchet is for.

⚑ AN ENTRY IS A CLAIM WITH A WITNESS, NOT A WAIVER. It names the ratchet, the value it was and the
value it became, the reason, and the operator's record (`<transcript uuid>:<line>`), so a rise is
a declared move that can be audited, never a baseline someone edited. It is refused unless it is
a rise (`new` above `old`) with a reason and a warrant of that shape.

⚑ AN UNREAD VALUE IS NOT A NUMBER, AND NOT A CLEAN ONE: `refusals` skips a ratchet that could not be
read before or after (the census already says UNREAD), but the command reports one that could not
be read AFTER the change as a distinct outcome, exit 7, so a corrupt staged file is never taken
for "no rise" (nemik-6f, nemik:W2088).

⚑ A RATCHET THAT VANISHES IS NOT A PAYDOWN: one measured before the change and absent after it is
refused unless `ratchets.json`'s `retired` list names it (nemik-6f's B1, W2373; the tombstone is
W1963's), so deleting a baseline cannot clear its debt unwritten.

⚑ A BIRTH AT A NONZERO VALUE IS A RISE FROM NOTHING: a ratchet that is new in this change counts
from zero, so a new baseline file already holding N entries is N units of expansion and needs an
entry with `old` 0 and `new` N; a birth at zero needs nothing (W2024's birth judgement).

⚑ ENTRIES ONLY GROW: an entry the tree before the change declared must still be there, unchanged.
A declaration that can be deleted or edited afterwards would make the rise it excused a baseline
someone edited, which is exactly what an entry exists to prevent.

⚑ A GLOB RE-SPELLED AS ITS FILES IS AN ADMITTED RISE, NOT A WAIVER (W4216, operator 2026-12-22): a
plain `exemption` count rises when a glob key becomes the literal files it matched, though the
exemption is no wider, and a package can then pay a glob down in shards (convert some files,
list the rest, land, repeat). `swaps` admits that rise only when the `exemption-expanded` row did
not rise, a glob key is gone, and every key added is a literal path the glob matched at the base
carrying no rule it did not carry (`exemptions.swap`); any other plain rise is refused as before.
The command names each admitted swap on stdout, so the plain row never reads as paydown.

CONSUMED BY: `mikemol-ratchet rebaselines --repo DIR --repo-files FILE --before DIR --before-files
FILE`, the two listings being `git ls-tree -r --name-only -z` of each tree's revision (W4229).
"""

import argparse
import json
import re
import sys
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from mikemol.ratchet import declaration, exemptions, expression, fleetcensus
from mikemol.ratchet.declaration import DeclarationError

NAME = "rebaselines.json"
_WARRANT = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}:[0-9]+$")
_NO_KEYS = "[tool.ruff.lint.per-file-ignores]\n"


def new_glob_refusals(repo: fleetcensus.Tree, before: fleetcensus.Tree) -> list[str]:
    """Name every pyproject that gained a glob key its tree before did not have (W2484, W2387).

    ⚑ A GLOB KEY HIDES HOW MANY ENTRIES IT HOLDS: collapsing a file's keys into `tests/*.py` lowers
    the plain exemption count while the files it covers stay the same or grow, so it reads as
    paydown. It is judged against the keys the tree before already had (`exemptions.new_globs`), so
    the house globs that exist stay. A pyproject the tree before did not have is judged against no
    keys, so each glob in it is new.

    Returns:
        one line per new glob key, in path order; a pyproject that cannot be read is left to
        `unjudged`.

    """
    found: list[str] = []
    for row in fleetcensus.census_repo(repo.path, repo.files):
        if row.kind != "exemption":
            continue
        was = before.path / row.ratchet
        try:
            now_text = (repo.path / row.ratchet).read_text(encoding="utf-8")
            head_text = was.read_text(encoding="utf-8") if was.is_file() else _NO_KEYS
        except (OSError, UnicodeDecodeError):
            continue
        found.extend(
            f"{row.ratchet}: a new glob key {key} stands for files whose entries it hides; "
            "list each file instead"
            for key in exemptions.new_globs(head_text, now_text) or []
        )
    return found


def swaps(
    repo: fleetcensus.Tree,
    before: fleetcensus.Tree,
    was: Mapping[str, int | None],
    now: Mapping[str, int | None],
) -> dict[str, exemptions.Swap]:
    """Name each pyproject whose plain exemption rise is a glob re-spelled as its files (W4216).

    ⚑ AN ADMITTED RISE, NEVER A WAIVER (operator 2026-12-22, relayed by the host): a plain
    `exemption` count rises when a glob key is replaced by the literal files it matched, though the
    exemption is no wider. It is admitted only when all three hold: the `exemption-expanded` row did
    not rise, a glob key is gone, and every key added is a literal path the glob matched among the
    tracked files at the base, carrying no rule the glob did not (`exemptions.swap`). Any other
    plain rise is judged as before. Nothing is typed into a baseline.

    Args:
        repo: the tree with the change.
        before: the same tree before it.
        was: the ratchet values of `before`.
        now: the ratchet values of `repo`.

    Returns:
        pyproject path to its swap; empty when none qualifies. The files a glob matched are
        `before.files`, read from git objects by the caller.

    """
    found: dict[str, exemptions.Swap] = {}
    for row in fleetcensus.census_repo(repo.path, repo.files):
        path = row.ratchet
        expanded = f"{path}#{fleetcensus.EXPANDED}"
        old, new = was.get(path), now.get(path)
        old_wide, new_wide = was.get(expanded), now.get(expanded)
        if row.kind != "exemption" or old is None or new is None:
            continue
        if old_wide is None or new_wide is None or new <= old or new_wide > old_wide:
            continue
        here = Path(path).parent.as_posix()
        prefix = "" if here == "." else f"{here}/"
        local = [name.removeprefix(prefix) for name in before.files if name.startswith(prefix)]
        try:
            head_text = (before.path / path).read_text(encoding="utf-8")
            work_text = (repo.path / path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        respelled = exemptions.swap(head_text, work_text, local)
        if respelled.gone:
            found[path] = respelled
    return found


def swap_notes(repo: fleetcensus.Tree, before: fleetcensus.Tree) -> list[str]:
    """Spell each admitted swap as a line, so a rise in the plain row never reads as paydown.

    Returns:
        one line per swapped pyproject, in path order.

    """
    found = swaps(repo, before, values(before), values(repo))
    return [
        f"{path}: exemption swap admitted, not paydown: {respelled.note()}"
        for path, respelled in sorted(found.items())
    ]


class RebaselineError(ValueError):
    """A rebaselines file that exists and cannot be trusted."""


@dataclass(frozen=True)
class Rebaseline:
    """One declared rise: the ratchet, its old and new value, the reason and the record."""

    ratchet: str
    old: int
    new: int
    reason: str
    warrant: str


def _entry(item: object, where: int) -> Rebaseline:
    if not isinstance(item, dict):
        msg = f"{NAME}: rebaseline {where} is not an object"
        raise RebaselineError(msg)
    row = cast("dict[str, object]", item)
    ratchet, reason, warrant = row.get("ratchet"), row.get("reason"), row.get("warrant")
    old, new = row.get("old"), row.get("new")
    if not isinstance(ratchet, str) or not ratchet:
        msg = f"{NAME}: rebaseline {where} names no ratchet"
        raise RebaselineError(msg)
    if not isinstance(old, int) or not isinstance(new, int) or isinstance(old, bool):
        msg = f"{NAME}: rebaseline {where} needs integer old and new"
        raise RebaselineError(msg)
    if new <= old:
        msg = f"{NAME}: rebaseline {where} is not a rise (old {old}, new {new}); a fall needs none"
        raise RebaselineError(msg)
    if not isinstance(reason, str) or not reason.strip():
        msg = f"{NAME}: rebaseline {where} gives no reason"
        raise RebaselineError(msg)
    if not isinstance(warrant, str) or not _WARRANT.match(warrant):
        msg = f"{NAME}: rebaseline {where} warrant must be <transcript uuid>:<line>"
        raise RebaselineError(msg)
    return Rebaseline(ratchet, old, new, reason, warrant)


def read(repo: Path) -> list[Rebaseline]:
    """Read a repository's declared rises.

    Returns:
        the entries in file order; empty when the repository has no file.

    Raises:
        RebaselineError: when the file exists (and is no link) but cannot be trusted.

    """
    file = repo / NAME
    if file.is_symlink() or not file.is_file():
        return []
    try:
        doc: object = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as fault:
        msg = f"{NAME}: cannot be read as JSON: {fault}"
        raise RebaselineError(msg) from fault
    listed = cast("dict[str, object]", doc).get("rebaselines") if isinstance(doc, dict) else None
    if not isinstance(listed, list):
        msg = f"{NAME}: no `rebaselines` list"
        raise RebaselineError(msg)
    items = cast("list[object]", listed)
    return [_entry(item, where) for where, item in enumerate(items, start=1)]


def values(repo: fleetcensus.Tree) -> dict[str, int | None]:
    """Read every ratchet value of a repository, by the path of its file.

    ⚑ THE EXPANDED EXEMPTION ROW HAS ITS OWN KEY (W2481, github-cb): it shares its pyproject's path
    with the plain `exemption` row, and a dict keyed by path kept only the later of the two, so a
    rise in the plain count could never be seen. It is keyed `<path>#exemption-expanded`, which is
    also the `ratchet` a rebaselines entry names to excuse a rise in it. BOTH counts only fall.

    Returns:
        path to value (the expanded row under `<path>#exemption-expanded`), None where the file
        could not be read.

    """
    return {_key_of(row): row.value for row in fleetcensus.census_repo(repo.path, repo.files)}


def _key_of(row: fleetcensus.Row) -> str:
    # The key a row is judged under: its path, and the expanded exemption row's path with its kind.
    if row.kind == fleetcensus.EXPANDED:
        return f"{row.ratchet}#{row.kind}"
    return row.ratchet


def refusals(
    before: Mapping[str, int | None],
    after: Mapping[str, int | None],
    entries: Sequence[Rebaseline],
) -> list[str]:
    """Name every ratchet that rose without a matching declared re-baseline.

    Returns:
        one line per unexplained rise, in path order; empty when every rise is declared.

    """
    declared = {(e.ratchet, e.old, e.new) for e in entries}
    found: list[str] = []
    for path in sorted(after):
        born = path not in before
        was, now = (0 if born else before[path]), after[path]
        if was is None or now is None or now <= was:
            continue
        if (path, was, now) not in declared:
            moved = f"was born at {now}" if born else f"rose {was} to {now}"
            found.append(
                f"{path}: {moved} with no rebaselines entry "
                f'{{"ratchet": "{path}", "old": {was}, "new": {now}, reason, warrant}}'
            )
    return found


def vanished(
    before: Mapping[str, int | None],
    after: Mapping[str, int | None],
    retired: Collection[str],
) -> list[str]:
    """Name every ratchet the tree before measured that the tree after no longer has.

    ⚑ A RATCHET THAT VANISHES IS A FALL TO NOTHING, NOT A PAYDOWN (nemik-6f, B1): `refusals` loops
    only over `after`, so deleting a baseline file or its declaration cleared the debt without
    anyone writing that it was retired. `ratchets.json`'s `retired` list is the written
    retirement (W1963); a path it names may go, any other may not.

    Returns:
        one line per unretired ratchet that was read before and is absent after, in path order.

    """
    return [
        f"{path}: was measured before the change and is gone after it, with no `retired` "
        f"entry in {declaration.NAME} naming it"
        for path in sorted(before)
        if before[path] is not None and path not in after and path not in retired
    ]


def lost(before: Sequence[Rebaseline], after: Sequence[Rebaseline]) -> list[str]:
    """Name every declared rise the tree before had that the tree after no longer carries.

    Returns:
        one line per entry that was removed or changed, in the order the tree before declared them.

    """
    kept = set(after)
    return [
        f"{e.ratchet}: the entry {e.old} to {e.new} was removed or changed; entries only grow"
        for e in before
        if e not in kept
    ]


def check(repo: fleetcensus.Tree, before: fleetcensus.Tree) -> list[str]:
    """Compare a repository's ratchets with the same repository before the change.

    Returns:
        the refusals of `refusals` over the two trees' census rows, judged by the entries in
        `repo`, then each unretired ratchet that vanished (`vanished`), then each entry the tree
        before declared that is gone or changed (`lost`); a declaration or an expression that
        cannot be trusted raises as `census_repo` does.

    """
    now_entries = read(repo.path)
    was, now = values(before), values(repo)
    swapped = swaps(repo, before, was, now)
    judged = {path: value for path, value in now.items() if path not in swapped}
    retired = {r.path for r in declaration.read_retired(repo.path)}
    return [
        *refusals(was, judged, now_entries),
        *vanished(was, now, retired),
        *lost(read(before.path), now_entries),
        *new_glob_refusals(repo, before),
    ]


EXIT_UNJUDGED = 7
"""The exit for a check that could not judge: a staged value could not be read (nemik:W2088)."""


def unjudged(repo: fleetcensus.Tree) -> list[str]:
    """Name every ratchet whose value in the tree with the change could not be read.

    ⚑ A VALUE THAT CANNOT BE READ IS NOT A CLEAN ONE (nemik-6f, found in github-14's cold review
    of nemik:W2077): `refusals` skips a row whose value is None, so a corrupt or wrong-shape
    staged ratchet file was never judged and the gate passed. The skip stays in `refusals`; the
    caller reports these as a distinct outcome, so "could not judge" is never read as "no rise".

    Returns:
        one line per unread ratchet, in path order.

    """
    return [
        f"{path}: could not be read after the change, so no rise can be judged"
        for path, value in sorted(values(repo).items())
        if value is None
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Run `mikemol-ratchet rebaselines` over two trees and the file listings each came from.

    The flags are `--repo DIR --repo-files FILE --before DIR --before-files FILE`.

    ⚑ THE FILE LISTINGS ARE REQUIRED AND COME FROM GIT OBJECTS (W4229, host ruling on W4226): the
    expanded exemption rows and the swap rule count the tracked files, and a tree handed over as an
    archive extract has no `.git` to ask. Each listing is `git ls-tree -r --name-only -z REV` of the
    revision that tree was made from; a missing or unreadable one is an error, never a row left out.

    Returns:
        0 when every rise is declared; 1 with each unexplained rise printed, or when a file
        cannot be trusted or a listing cannot be read; 2 when an argument is missing; 7
        (`EXIT_UNJUDGED`) when a ratchet in the changed tree could not be read, whether or not a
        rise was also found.

    """
    parser = argparse.ArgumentParser(prog="mikemol-ratchet rebaselines")
    parser.add_argument("--repo", type=Path, required=True, help="the tree with the change")
    parser.add_argument(
        "--repo-files", type=Path, required=True, help="its tracked files, NUL-separated"
    )
    parser.add_argument("--before", type=Path, required=True, help="the same tree before it")
    parser.add_argument(
        "--before-files", type=Path, required=True, help="its tracked files, NUL-separated"
    )
    opts: dict[str, object] = vars(parser.parse_args(list(sys.argv[1:] if argv is None else argv)))
    try:
        repo = fleetcensus.Tree(
            Path(str(opts["repo"])), fleetcensus.read_listing(Path(str(opts["repo_files"])))
        )
        before = fleetcensus.Tree(
            Path(str(opts["before"])), fleetcensus.read_listing(Path(str(opts["before_files"])))
        )
        lines = check(repo, before)
        unread = unjudged(repo)
        notes = swap_notes(repo, before)
    except (
        DeclarationError,
        expression.ExpressionError,
        RebaselineError,
        fleetcensus.ListingError,
    ) as fault:
        sys.stderr.write(f"mikemol-ratchet rebaselines: {fault}\n")
        return 1
    for line in [*notes, *lines, *unread]:
        sys.stdout.write(f"{line}\n")
    if unread:
        return EXIT_UNJUDGED
    return 1 if lines else 0
