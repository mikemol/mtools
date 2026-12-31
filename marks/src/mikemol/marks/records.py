# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""One typed record for each host mark: a review, a slot word, a ruling or a run (W4383, W4563).

⚑⚑ A MARK IS A RECORD, NOT CHAT PROSE. A verdict, a ruling or a gate slot word that lives in a
message is read by a model and judged by a classifier; the same fact as a record is read by a
program and checked by one. This module is the ONE PLACE the record's shape is stated: the
writer builds a `Record`, the reader and the watchdog parse one, and no other module spells a
field name.

⚑ FOUR VARIANTS, EACH WITH ITS OWN FIELDS, NEVER A MAYBE. A `Review` carries the commit it
judged, a verdict and numbered findings; a `Word` is the slot word, the lease a submit is checked
against: the stack's entries, the runs it admits in order, and the guard readings taken when it
was granted; a `Ruling` carries the ruled text; a `RunMark` states that one run of a word started,
passed or failed. No field is optional: a record that lacks one is not that record, and `parse`
says which.

⚑ A RUN IS ONE KIND WITH A CLOSED STATUS, NOT A SPENT MARK AND A CLOSING MARK (host ruling
2026-12-25, W4563). The submit writes `started` at the START of a run, before any bazel; the lander
writes `passed` or `failed` when it ends, a newer mark of the same word and run. The newest mark
per word and run is that run's state, so one lookup says whether a run may start (none exists) and
whether the next run of the word is admitted (the previous run's newest mark is `passed`). A crash
after `started` leaves `started`, which wastes the word: the safe side.

⚑ THE ANSWER OF `parse` IS A `Record` OR A `Refused`, and a `Refused` names the field. The text it
reads is JSON read once into `Json`, and every check after is a narrowing, so no value is typed
by assertion.

⚑ A RECORD HOLDS NO BACKTICK AND NO HOME-DIRECTORY PATH, the writer's own evidence rules: a mark
is committed to a ref other sessions read, and the next reader's checkout has another home. Every
text field is one line.

⚑ THE GUARD READINGS ARE A CLOSED, ORDERED SET (`GUARDS`): a `Word` that lacks one, repeats one or
names another is refused, so a lease can never be read from a partial reading.

⚑ `render` IS CANONICAL (sorted keys, no spaces, one trailing newline), so one record has one text
and a commit of it can be compared byte for byte.

CONSUMED BY: the marks writer and reader (W4384, W4386), the watchdog's mark source (W4387) and the
submit's lease check (W4388).
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

# ⚑ THE SAME ALIAS //endpoints, //grade and //ratchet each carry, a fourth copy until W4369 gives it
# one home: a leaf dist cannot import any of them, so the one boundary below reads the parsed text
# into it and every check after is a narrowing, not a cast.
type Json = bool | int | float | str | list[Json] | dict[str, Json] | None

REVIEW = "REVIEW"
REVIEWED = "REVIEWED"
WORD = "WORD"
RULING = "RULING"
RUN = "RUN"
KINDS = (REVIEW, REVIEWED, WORD, RULING, RUN)

STARTED = "started"
PASSED = "passed"
FAILED = "failed"
STATUSES = (STARTED, PASSED, FAILED)

APPROVED = "PASS"
REVISE = "REVISE"
LAND = "LAND"

# ⚑ THE ROLES A VERDICT IS GIVEN IN, AND THE WORDS EACH ROLE MAY SAY (W3283). DECLARED, NOT DERIVED:
# the 713 verdict files of the host-durable directory spell one word many ways (PASS, PASS-SUBMIT,
# SUBMIT, APPROVE; REVISE, REQUIRED-CHANGES, REJECT) and carry 516 different key sets, so no
# vocabulary can be read back out of them. A backfill maps the old spellings through a table it
# prints and names every file it cannot map.
ROLES = ("host", "warm", "cold", "warm-merge")
WORDS = {
    "host": (APPROVED, REVISE),
    "warm": (APPROVED, REVISE),
    "cold": (APPROVED, REVISE),
    "warm-merge": (LAND, REVISE),
}

# ⚑ THE GUARDS THE WRITER READS ITSELF AT A WORD (github:W454), in the order a reader sees them.
GUARDS = ("bazel_processes", "in_gate", "kine_p99", "origin_main", "ref_equals_sha")

_HEX = re.compile(r"[0-9a-f]{40}")
_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_CARD = re.compile(r"(?:[A-Za-z0-9][A-Za-z0-9._-]*:)?W[0-9]+")
_REF = re.compile(r"refs/\S+")
_RETRO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*:R[0-9]+")
_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*\.json")
_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Finding:
    """One numbered finding of a review.

    Attributes:
        number: its place, counted from 1.
        text: what is found, on one line.

    """

    number: int
    text: str


@dataclass(frozen=True)
class Guard:
    """One guard reading a word was granted on.

    Attributes:
        name: one of `GUARDS`.
        reading: what the writer read, on one line.

    """

    name: str
    reading: str


@dataclass(frozen=True)
class Review:
    """The host's verdict on one commit of a card.

    Attributes:
        repo: the repository the card belongs to, by directory name.
        card: the card, as `W<n>` or `<repo>:W<n>`.
        ref: the ref the commit was read from.
        sha: the commit judged, in full.
        tree: its tree, in full.
        role: who judged it, one of `ROLES`.
        verdict: a word of that role in `WORDS`.
        required_rows: how many of the findings must be met before the verdict can change; a
            `REVISE` needs at least one and no other word carries any.
        findings: the numbered findings; `REVISE` carries at least one.

    """

    repo: str
    card: str
    ref: str
    sha: str
    tree: str
    role: str
    verdict: str
    required_rows: int
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class Reviewed:
    """A reviewer's verdict on one commit, with where its full text was filed (W3283).

    ⚑ THE SAME OBJECT AS A HOST REVIEW (host ruling 2026-12-29, github:W347): a verdict by a role on
    one cut. It is not a second record kind with its own fields repeated; it IS a `Review` plus the
    three facts that locate the reviewer's file, none of them optional.

    Attributes:
        review: the verdict on the cut.
        retro: the retro record the reviewer's hand-back added, as `<repo>:R<n>`.
        file: the verdict file's path under the host-durable directory, one relative name.
        file_sha256: the sha256 of that file's bytes, 64 lowercase hex digits.

    """

    review: Review
    retro: str
    file: str
    file_sha256: str

    @property
    def repo(self) -> str:
        """The repository the reviewed card belongs to, as every record names it."""
        return self.review.repo

    @property
    def card(self) -> str:
        """The reviewed card, as every record names it."""
        return self.review.card


@dataclass(frozen=True)
class Entry:
    """One commit of the stack a word covers.

    Attributes:
        card: the card the commit lands, as `W<n>` or `<repo>:W<n>`.
        sha: the commit, in full.

    """

    card: str
    sha: str


@dataclass(frozen=True)
class Word:
    """The slot word: the lease one submit is checked against.

    ⚑ THE FREEZE IS THE LAST ENTRY, NOT A FIELD OF ITS OWN: a stack's tip commit is its last
    entry's sha, so a word that also carried a tip sha and a freeze ref would carry the same fact
    three times, and a submit could land entries the word never named while every copy agreed.

    Attributes:
        repo: the repository the word is granted to, by directory name.
        card: the card the stack lands.
        ref: the ref the stack's tip was read from.
        tree: the tip's tree, in full.
        holder: who holds the slot.
        base: the origin main the word was granted over, in full.
        entries: the commits the word covers, oldest first; at least one.
        runs: the runs the word admits, in order; each is admitted only once the run before it has
            passed (it exited 0), the one outcome a lander can observe, so a lease reads a status
            and never prose (W4398). At least one.
        guards: every guard reading, in the order of `GUARDS`.

    """

    repo: str
    card: str
    ref: str
    tree: str
    holder: str
    base: str
    entries: tuple[Entry, ...]
    runs: tuple[str, ...]
    guards: tuple[Guard, ...]

    @property
    def tip(self) -> Entry:
        """The last entry, the commit a submit freezes from."""
        return self.entries[-1]


@dataclass(frozen=True)
class Ruling:
    """A host ruling on one card.

    Attributes:
        repo: the repository the card belongs to, by directory name.
        card: the card, as `W<n>` or `<repo>:W<n>`.
        text: the ruling, on one line.

    """

    repo: str
    card: str
    text: str


@dataclass(frozen=True)
class RunMark:
    """One run of one slot word, started, passed or failed.

    Attributes:
        repo: the repository the word was granted to, by directory name.
        word: the commit of the WORD mark whose run this is, in full.
        run: the run's name, one of the word's `runs`.
        submit: the commits the submit had when the run began, oldest first; at least one.
        status: `started`, `passed` or `failed`.

    """

    repo: str
    word: str
    run: str
    submit: tuple[str, ...]
    status: str


type Record = Review | Reviewed | Word | Ruling | RunMark


@dataclass(frozen=True)
class Refused:
    """The text is not a record of the schema.

    Attributes:
        why: what is wrong, naming the field.

    """

    why: str


class _BadError(Exception):
    """Carries the reason up to `parse`, the one place a `Refused` is made."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


def _bad(why: str) -> NoReturn:
    raise _BadError(why)


def _names_home(text: str) -> bool:
    # The prefix is read from the running host, not written here, so no module names a user's home.
    parent = str(Path.home().parent).rstrip("/")
    return bool(parent) and f"{parent}/" in text


def _line(label: str, value: str) -> str:
    if not value.strip():
        _bad(f"{label} is blank")
    if "\n" in value or "\r" in value:
        _bad(f"{label} spans more than one line")
    if "`" in value:
        _bad(f"{label} holds a backtick")
    if _names_home(value):
        _bad(f"{label} names a path under the home directories")
    return value


def _text(doc: dict[str, Json], field: str, label: str = "") -> str:
    name = label or field
    if field not in doc:
        _bad(f"{name} is missing")
    value = doc[field]
    if not isinstance(value, str):
        _bad(f"{name} is not text")
    return _line(name, value)


def _shaped(
    doc: dict[str, Json], field: str, pattern: re.Pattern[str], shape: str, label: str = ""
) -> str:
    name = label or field
    value = _text(doc, field, name)
    if not pattern.fullmatch(value):
        _bad(f"{name} is {value!r}, not {shape}")
    return value


def _full(doc: dict[str, Json], field: str, label: str = "") -> str:
    return _shaped(doc, field, _HEX, "a full 40-digit lowercase hex id", label)


def _listed(doc: dict[str, Json], field: str) -> list[Json]:
    value = doc.get(field)
    if not isinstance(value, list):
        _bad(f"{field} is not a list")
    return value


def _findings(doc: dict[str, Json]) -> tuple[Finding, ...]:
    found: list[Finding] = []
    for place, item in enumerate(_listed(doc, "findings"), start=1):
        if not isinstance(item, dict):
            _bad(f"finding {place} is not an object")
        number = item.get("number")
        if isinstance(number, bool) or number != place:
            _bad(f"finding {place} is numbered {number!r}; findings run 1 to n in order")
        found.append(Finding(place, _text(item, "text", f"finding {place} text")))
    return tuple(found)


def _guards(doc: dict[str, Json]) -> tuple[Guard, ...]:
    found: list[Guard] = []
    for place, item in enumerate(_listed(doc, "guards"), start=1):
        if not isinstance(item, dict):
            _bad(f"guard {place} is not an object")
        name = _text(item, "name", f"guard {place} name")
        found.append(Guard(name, _text(item, "reading", f"guard {name} reading")))
    named = tuple(guard.name for guard in found)
    if named != GUARDS:
        _bad(f"guards are {list(named)}; a word carries exactly {list(GUARDS)}, in that order")
    return tuple(found)


def _closed(doc: dict[str, Json], fields: tuple[str, ...]) -> None:
    extra = sorted(set(doc) - {"kind", *fields})
    if extra:
        _bad(f"unknown fields: {', '.join(extra)}")


def _member(items: list[Json], place: int, label: str, fields: tuple[str, ...]) -> dict[str, Json]:
    # One item of a list the record carries: an object with exactly these fields, none unknown.
    item = items[place - 1]
    if not isinstance(item, dict):
        _bad(f"{label} {place} is not an object")
    extra = sorted(set(item) - set(fields))
    if extra:
        _bad(f"{label} {place} has unknown fields: {', '.join(extra)}")
    return item


def _entries(doc: dict[str, Json]) -> tuple[Entry, ...]:
    items = _listed(doc, "entries")
    if not items:
        _bad("entries is empty; a word covers at least one commit")
    found: list[Entry] = []
    for place in range(1, len(items) + 1):
        item = _member(items, place, "entry", ("card", "sha"))
        card = _shaped(item, "card", _CARD, "W<n> or <repo>:W<n>", f"entry {place} card")
        found.append(Entry(card, _full(item, "sha", f"entry {place} sha")))
    return tuple(found)


def _runs(doc: dict[str, Json]) -> tuple[str, ...]:
    items = _listed(doc, "runs")
    if not items:
        _bad("runs is empty; a word admits at least one run")
    found: list[str] = []
    for place, item in enumerate(items, start=1):
        if not isinstance(item, str):
            _bad(f"run {place} is not text")
        found.append(_line(f"run {place}", item))
    return tuple(found)


def _rows(doc: dict[str, Json], verdict: str, found: int) -> int:
    rows = doc.get("required_rows")
    if isinstance(rows, bool) or not isinstance(rows, int):
        _bad("required_rows is missing or not a whole number")
    if verdict == REVISE and not 1 <= rows <= found:
        _bad(f"a REVISE needs required_rows from 1 to its {found} findings, not {rows}")
    if verdict != REVISE and rows:
        _bad(f"{verdict} carries no required rows, not {rows}")
    return rows


_REVIEW_FIELDS = (
    "repo",
    "card",
    "ref",
    "sha",
    "tree",
    "role",
    "verdict",
    "required_rows",
    "findings",
)


def _review_fields(doc: dict[str, Json]) -> Review:
    role = _text(doc, "role")
    if role not in ROLES:
        _bad(f"role is {role!r}, not one of {', '.join(ROLES)}")
    verdict = _text(doc, "verdict")
    if verdict not in WORDS[role]:
        _bad(f"verdict is {verdict!r}, not one of {', '.join(WORDS[role])} for a {role}")
    findings = _findings(doc)
    if verdict == REVISE and not findings:
        _bad("a REVISE carries at least one finding")
    return Review(
        repo=_shaped(doc, "repo", _REPO, "one directory name"),
        card=_shaped(doc, "card", _CARD, "W<n> or <repo>:W<n>"),
        ref=_shaped(doc, "ref", _REF, "a ref under refs/"),
        sha=_full(doc, "sha"),
        tree=_full(doc, "tree"),
        role=role,
        verdict=verdict,
        required_rows=_rows(doc, verdict, len(findings)),
        findings=findings,
    )


def _review(doc: dict[str, Json]) -> Review:
    _closed(doc, _REVIEW_FIELDS)
    return _review_fields(doc)


def _reviewed(doc: dict[str, Json]) -> Reviewed:
    _closed(doc, (*_REVIEW_FIELDS, "retro", "file", "file_sha256"))
    return Reviewed(
        review=_review_fields(doc),
        retro=_shaped(doc, "retro", _RETRO, "<repo>:R<n>"),
        file=_shaped(doc, "file", _FILE, "one relative .json name"),
        file_sha256=_shaped(doc, "file_sha256", _SHA256, "64 lowercase hex digits"),
    )


def _word(doc: dict[str, Json]) -> Word:
    _closed(doc, ("repo", "card", "ref", "tree", "holder", "base", "entries", "runs", "guards"))
    return Word(
        repo=_shaped(doc, "repo", _REPO, "one directory name"),
        card=_shaped(doc, "card", _CARD, "W<n> or <repo>:W<n>"),
        ref=_shaped(doc, "ref", _REF, "a ref under refs/"),
        tree=_full(doc, "tree"),
        holder=_text(doc, "holder"),
        base=_full(doc, "base"),
        entries=_entries(doc),
        runs=_runs(doc),
        guards=_guards(doc),
    )


def _ruling(doc: dict[str, Json]) -> Ruling:
    _closed(doc, ("repo", "card", "text"))
    return Ruling(
        repo=_shaped(doc, "repo", _REPO, "one directory name"),
        card=_shaped(doc, "card", _CARD, "W<n> or <repo>:W<n>"),
        text=_text(doc, "text"),
    )


def _submitted(doc: dict[str, Json]) -> tuple[str, ...]:
    items = _listed(doc, "submit")
    if not items:
        _bad("submit is empty; a run began over at least one commit")
    found: list[str] = []
    for place, item in enumerate(items, start=1):
        if not isinstance(item, str) or _HEX.fullmatch(item) is None:
            _bad(f"submit {place} is {item!r}, not a full 40-digit lowercase hex id")
        found.append(item)
    return tuple(found)


def _runmark(doc: dict[str, Json]) -> RunMark:
    _closed(doc, ("repo", "word", "run", "submit", "status"))
    status = _text(doc, "status")
    if status not in STATUSES:
        _bad(f"status is {status!r}, not one of {', '.join(STATUSES)}")
    return RunMark(
        repo=_shaped(doc, "repo", _REPO, "one directory name"),
        word=_full(doc, "word"),
        run=_text(doc, "run"),
        submit=_submitted(doc),
        status=status,
    )


def _object(text: str) -> dict[str, Json]:
    try:
        doc: Json = json.loads(text)
    except ValueError:
        _bad("the text is not JSON")
    if not isinstance(doc, dict):
        _bad("the text is not a JSON object")
    return doc


def _record(doc: dict[str, Json]) -> Record:
    kind = _text(doc, "kind")
    if kind == REVIEW:
        return _review(doc)
    if kind == REVIEWED:
        return _reviewed(doc)
    if kind == WORD:
        return _word(doc)
    if kind == RULING:
        return _ruling(doc)
    if kind == RUN:
        return _runmark(doc)
    return _bad(f"kind is {kind!r}, not one of {', '.join(KINDS)}")


def names_a_repo(text: str) -> bool:
    """Say whether text is one directory name, the shape a record's `repo` field must have.

    Returns:
        True when the whole text is a repository directory name.

    """
    return _REPO.fullmatch(text) is not None


def names_a_commit(text: str) -> bool:
    """Say whether text is one full commit id, the shape a record's shas must have.

    Returns:
        True when the whole text is forty lowercase hex digits.

    """
    return _HEX.fullmatch(text) is not None


def parse(text: str) -> Record | Refused:
    """Read one record from its text.

    Returns:
        the `Review`, `Word`, `Ruling` or `RunMark` the text states, or a `Refused` naming the first
        field that is missing, malformed, unknown or against a rule.

    """
    try:
        return _record(_object(text))
    except _BadError as caught:
        return Refused(caught.why)


def _review_json(record: Review) -> dict[str, Json]:
    numbered: list[Json] = [{"number": f.number, "text": f.text} for f in record.findings]
    return {
        "repo": record.repo,
        "card": record.card,
        "ref": record.ref,
        "sha": record.sha,
        "tree": record.tree,
        "role": record.role,
        "verdict": record.verdict,
        "required_rows": record.required_rows,
        "findings": numbered,
    }


def _fields(record: Record) -> dict[str, Json]:
    match record:
        case Review():
            return {"kind": REVIEW, **_review_json(record)}
        case Reviewed():
            return {
                "kind": REVIEWED,
                **_review_json(record.review),
                "retro": record.retro,
                "file": record.file,
                "file_sha256": record.file_sha256,
            }
        case Word():
            readings: list[Json] = [{"name": g.name, "reading": g.reading} for g in record.guards]
            covered: list[Json] = [{"card": e.card, "sha": e.sha} for e in record.entries]
            admitted: list[Json] = [*record.runs]
            return {
                "kind": WORD,
                "repo": record.repo,
                "card": record.card,
                "ref": record.ref,
                "tree": record.tree,
                "holder": record.holder,
                "base": record.base,
                "entries": covered,
                "runs": admitted,
                "guards": readings,
            }
        case Ruling():
            return {"kind": RULING, "repo": record.repo, "card": record.card, "text": record.text}
        case RunMark():
            began: list[Json] = [*record.submit]
            return {
                "kind": RUN,
                "repo": record.repo,
                "word": record.word,
                "run": record.run,
                "submit": began,
                "status": record.status,
            }


def render(record: Record) -> str:
    """Write one record as its canonical text.

    Returns:
        sorted keys, no spaces, one trailing newline: one record has exactly one text.

    """
    return json.dumps(_fields(record), sort_keys=True, separators=(",", ":")) + "\n"
