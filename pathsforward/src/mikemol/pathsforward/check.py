# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The file's consistency check: every mechanically checkable charter property, reported.

⚑⚑ gabion's check, whole, with el-openglo's reasonless-drop arm. The survey measured
el-openglo's `--check` passing a state with a duplicate live `W1` and a `W999` above counter=24;
gabion's caught both. Each property is its own function so a failure names itself.

⚑ IT REPORTS AND DOES NOT REPAIR (D8, pending the operator). A live file missing `W17` is a
finding for its owner, not something this tool grandfathers by writing residue on their behalf.

⚑ `status=dropped` IS A FINDING (D5, pending the operator): dropping means moving to residue with
a reason, which `--drop` does. The finding says so rather than reading as an unknown status.

⚑ THE EVIDENCE READ IS OPT-IN. `evidence_findings` stats every absolute path a waypoint's
evidence names (skill section 7.8); it touches the filesystem once per path, so it runs only
under `--check-evidence`, never as the bare check.
"""

import re
from collections import Counter
from pathlib import Path

from mikemol.pathsforward import attach, mirror, namespaces, openblock, outcomes, vector
from mikemol.pathsforward.model import (
    BLOCKED_KINDS,
    STATUSES,
    Json,
    RefusedError,
    State,
    declared_symbol,
    strlist,
    symbol_number,
    text,
)
from mikemol.pathsforward.tags import ARTIFACT_GRAINS, parse_tag

_DROPPED = "dropped"
_PATH_TRIM = ",;:()[]'\"`"
# ⚑ A SENTENCE MAY END ON A PATH: `/home/x/file.md.` was reported missing. These marks are tried
# off the end one at a time; see `missing` for when a trimmed reading is believed.
_SENTENCE_END = (".", ",", ";", ":", ")")
# ⚑ A BAZEL LABEL IS NOT A PATH: `//pkg:f`, `@repo//pkg:f`, `@@//pkg:f`. summit's W37 evidence
# names `//paperkit:components.bzl`, which `--check-evidence` reported missing.
_LABEL = re.compile(r"@{0,2}[\w.~+-]*//")
# nemik's MalformedBlockerShape: an entry that STARTS as a symbol but is not one whole.
_SYMBOLISH = re.compile(r"^((?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+:)?W\d+\b")
_CLEAN_SYMBOL = re.compile(r"((?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+:)?W\d+")
# nemik's OperatorAskShape readings (nemik/blocks.py, operator_category), the two it warns on.
_EXPLICIT_ASK = re.compile(r"^\s*operator\s*:\s*(decide|act)\b", re.IGNORECASE)
_ANSWERED = re.compile(r"\b(ruled|keep holding|approved|go-ahead given|decided)\b", re.IGNORECASE)
_BARE_PARTY = re.compile(
    r"^\s*(the\s+)?(operator|user|mikemol|mike|human)\s*(\(\w+\))?\s*$", re.IGNORECASE
)
_ASK_TITLE = re.compile(r"^\s*operator\b[^:]{0,60}:", re.IGNORECASE)


_TITLE_MAX = 150
_CLAUSE_SEPARATORS = (";", "\u2014", " -- ")


def _claimed(state: State) -> list[str]:
    """List every symbol a record claims, live first, in file order.

    Returns:
        the symbols.

    """
    return [text(rec, "symbol") for rec in (*state.waypoints, *state.residue)]


def _rows() -> dict[str, namespaces.Namespace]:
    """Read the declared namespaces by prefix (W2410).

    Returns:
        the rows, keyed by their one-letter prefix.

    """
    return {row.prefix: row for row in namespaces.load()}


def _row_of(
    sym: str, rows: dict[str, namespaces.Namespace]
) -> tuple[namespaces.Namespace, int] | None:
    """Place a symbol in a declared namespace.

    Returns:
        the row and the number, or None when the symbol is not a declared prefix and a count.

    """
    placed = declared_symbol(sym, set(rows))
    return None if placed is None else (rows[placed[0]], placed[1])


def _issued(doc: Json, row: namespaces.Namespace) -> int:
    """Count what a namespace has issued; a counter nobody can read issues none here.

    Returns:
        the count, or 0 when the counter is absent or malformed (`above_counter` names that).

    """
    try:
        return namespaces.held(doc, row)
    except namespaces.NamespaceError:
        return 0


def _local(sym: str, rows: dict[str, namespaces.Namespace]) -> bool:
    """Say whether a symbol names a card of this queue: a work symbol or a declared prefix.

    Returns:
        True for `W<n>` and for a declared prefix with a count.

    """
    return symbol_number(sym) is not None or _row_of(sym, rows) is not None


def coverage(state: State) -> list[str]:
    """Charter gate *coverable*: W1..W<counter> each resolve to a live or residue record.

    Returns:
        one finding per issued symbol that resolves to nothing.

    """
    claimed = set(_claimed(state))
    found = [
        f"W{n}: issued (counter={state.counter}) but in neither waypoints nor residue"
        for n in range(1, state.counter + 1)
        if f"W{n}" not in claimed
    ]
    for row in _rows().values():
        if row.prefix == "W":
            continue
        found += [
            f"{row.prefix}{n}: issued ({row.counter}) but in neither waypoints nor residue"
            for n in range(1, _issued(state.doc, row) + 1)
            if f"{row.prefix}{n}" not in claimed
        ]
    return found


def duplicates(state: State) -> list[str]:
    """Report a symbol claimed by more than one record, live or residue.

    Returns:
        one finding per symbol claimed twice or more.

    """
    counts = Counter(_claimed(state))
    return [f"{sym}: claimed {n} times" for sym, n in sorted(counts.items()) if n > 1]


def historical(rec: Json) -> bool:
    """Say whether a residue record is an admitted historical name: not `W<n>`, with a reason.

    ⚑ OPERATOR RULING: summit's `W50b` was issued by a tick that broke the integer rule. It is
    admitted in residue ONLY, and only with a reason, so a stale reference resolves to "W50b,
    residue, here's why". It is never counted against `counter` (it has no number).

    Returns:
        True for a non-`W<n>` symbol whose `reason` is non-blank.

    """
    return symbol_number(text(rec, "symbol")) is None and bool(text(rec, "reason").strip())


def malformed(state: State) -> list[str]:
    """Report a symbol that is not `W<n>` — refused, never `int()`-ed into a crash.

    A historical name in residue with a reason is admitted; live, or reasonless, it is refused.

    Returns:
        one finding per malformed symbol.

    """
    live = [text(w, "symbol") for w in state.waypoints]
    dead = [text(r, "symbol") for r in state.residue if not historical(r)]
    rows = _rows()
    return [
        f"{sym!r}: not a W<n> symbol"
        for sym in (*live, *dead)
        if symbol_number(sym) is None and _row_of(sym, rows) is None
    ]


def above_counter(state: State) -> list[str]:
    """Report a symbol numbered above `counter`, which no mint could have issued.

    Returns:
        one finding per such symbol.

    """
    rows = _rows()
    found: list[str] = []
    for sym in _claimed(state):
        placed = _row_of(sym, rows)
        if placed is None or placed[0].prefix == "W":
            if (symbol_number(sym) or 0) > state.counter:
                found.append(f"{sym}: above counter={state.counter}")
            continue
        row, number = placed
        try:
            top = namespaces.held(state.doc, row)
        except namespaces.NamespaceError as exc:
            found.append(f"{sym}: {exc}")
            continue
        if number > top:
            found.append(f"{sym}: above counter={top}")
    return found


def reasons(state: State) -> list[str]:
    """Report a residue entry with no reason: dropping is a recorded judgement.

    Returns:
        one finding per reasonless residue entry.

    """
    return [
        f"{text(rec, 'symbol')}: residue without a reason"
        for rec in state.residue
        if not text(rec, "reason").strip()
    ]


def edges(state: State) -> list[str]:
    """Report an `enables` or `blocked_on` target that looks like a symbol and resolves nowhere.

    Returns:
        one finding per dangling edge.

    """
    claimed = set(_claimed(state))
    rows = _rows()
    return [
        f"{text(w, 'symbol')} -> {target}: dangling edge"
        for w in state.waypoints
        for target in (*strlist(w, "enables"), *strlist(w, "blocked_on"))
        if _local(target, rows) and target not in claimed
    ]


def statuses(state: State) -> list[str]:
    """Report a live waypoint whose status is outside the enum.

    Returns:
        one finding per bad status; `dropped` names the residue move instead.

    """
    found: list[str] = []
    for w in state.waypoints:
        status = text(w, "status")
        if status == _DROPPED:
            found.append(
                f"{text(w, 'symbol')}: status=dropped in the live list; "
                "use --drop to move it to residue with a reason (D5)"
            )
        elif status not in STATUSES:
            found.append(f"{text(w, 'symbol')}: invalid status {status!r}")
    return found


def blocked(state: State) -> list[str]:
    """Report a blocked waypoint that does not say on whom, or of what kind.

    Returns:
        one finding per under-specified block.

    """
    return [
        f"{text(w, 'symbol')}: blocked without blocked_on and an agent|human blocked_kind"
        for w in state.waypoints
        if text(w, "status") == "blocked"
        and (not strlist(w, "blocked_on") or text(w, "blocked_kind") not in BLOCKED_KINDS)
    ]


def stale_blockers(state: State) -> list[str]:
    """Report a blocked waypoint whose blocker is a LOCAL symbol that is done or dropped (W246).

    ⚑ OPERATOR 2026-10-02: pathsforward holds what does not need nemik. A local symbol's status is
    in this queue, so the writer can say a block can no longer land; a foreign `repo:W<n>` or a
    party is not a local symbol (`symbol_number` refuses it) and stays nemik's to judge.
    `--bump-blocked` prunes a done blocker; a dropped one needs a decision, so it is only named.

    Returns:
        one finding per stale blocker, in queue order.

    """
    done = {text(w, "symbol") for w in state.waypoints if text(w, "status") == "done"}
    dropped = {text(r, "symbol") for r in state.residue}
    found: list[str] = []
    for w in state.waypoints:
        if text(w, "status") != "blocked":
            continue
        for b in strlist(w, "blocked_on"):
            if symbol_number(b) is None:
                continue
            if b in done:
                found.append(
                    f"{text(w, 'symbol')}: blocked on {b}, which is done; run --bump-blocked"
                )
            elif b in dropped:
                found.append(f"{text(w, 'symbol')}: blocked on {b}, which is dropped (residue)")
    return found


def all_landed(state: State) -> list[str]:
    """Report a block whose every blocker is a local symbol that has landed (W479).

    ⚑ nemik's allBlockersLanded, local half: a foreign `repo:W<n>` or a party's state is not in
    this queue, so a block naming one is never judged here.

    Returns:
        one finding per waypoint that is ready, not blocked.

    """
    landed = {text(w, "symbol") for w in state.waypoints if text(w, "status") == "done"}
    landed |= {text(r, "symbol") for r in state.residue}
    return [
        f"{text(w, 'symbol')}: every blocker has landed; it is ready, not blocked"
        for w in state.waypoints
        if text(w, "status") == "blocked"
        and (on := strlist(w, "blocked_on"))
        and all(b in landed for b in on)
    ]


def malformed_blockers(state: State) -> list[str]:
    """Report a blocked_on entry that is a symbol with prose run on (nemik MalformedBlocker).

    It draws no edge, so it can never be seen to land; the reason belongs in evidence.

    Returns:
        one finding per such entry.

    """
    return [
        f"{text(w, 'symbol')}: blocked_on {b!r} is a symbol with prose attached"
        for w in state.waypoints
        for b in strlist(w, "blocked_on")
        if _SYMBOLISH.match(b.strip()) and not _CLEAN_SYMBOL.fullmatch(b.strip())
    ]


def _operator_fault(texts: list[str], title: str) -> str | None:
    """Read a human block's asks the way nemik's operator_category does, for its two warnings.

    Returns:
        the fault, or None when some entry states a live ask or names a condition.

    """
    if all(_BARE_PARTY.match(t) for t in texts) and _ASK_TITLE.match(title):
        texts = [title]
    # nemik's precedence: a live ask (or a condition) wins, then a bare party, then answered.
    if any(
        _EXPLICIT_ASK.match(t) or not (_BARE_PARTY.match(t) or _ANSWERED.search(t)) for t in texts
    ):
        return None
    if any(_BARE_PARTY.match(t) for t in texts):
        return "states no ask"
    return "records the operator's answer already"


def operator_asks(state: State) -> list[str]:
    """Report a human block that asks the operator nothing, or that is already answered (W479).

    ⚑ nemik's OperatorAskShape on this queue alone; nemik also groups the same ask across
    repos, which stays nemik's. Write `operator: decide ...` or `operator: act ...`.

    Returns:
        one finding per such block.

    """
    found: list[str] = []
    for w in state.waypoints:
        if text(w, "status") != "blocked" or text(w, "blocked_kind") != "human":
            continue
        on = strlist(w, "blocked_on")
        if on and (fault := _operator_fault(on, text(w, "title"))) is not None:
            found.append(f"{text(w, 'symbol')}: blocked on the operator but {fault}")
    return found


def titles(state: State) -> list[str]:
    """Report a live waypoint with a blank title (nemik WaypointShape's title minLength, W479).

    Returns:
        one finding per blank title.

    """
    return [
        f"{text(w, 'symbol')}: blank title" for w in state.waypoints if not text(w, "title").strip()
    ]


def bundled_titles(state: State) -> list[str]:
    """Report an open waypoint whose title bundles several clauses (nemik BundledTitleShape, W505).

    nemik's pattern: over 150 chars AND a ';', an em dash or ' -- '. nemik warns; here it
    refuses (operator ruling 2026-10-03: a bundled title is a defect, fixed by atomizing or by
    moving material to evidence; the measured false-positive rate is no exemption). A done
    waypoint is exempt, as in nemik: splitting finished work is noise.

    Returns:
        one finding per bundled open title.

    """
    return [
        f"{text(w, 'symbol')}: bundled title (over 150 chars with several clauses); atomize it"
        for w in state.waypoints
        if text(w, "status") != "done"
        and len(title := text(w, "title")) > _TITLE_MAX
        and any(sep in title for sep in _CLAUSE_SEPARATORS)
    ]


def causes(state: State) -> list[str]:
    """Report a local caused_by that resolves nowhere here (nemik CausedByResolves, W479).

    A foreign `repo:W<n>` is not a local symbol and stays nemik's to resolve.

    Returns:
        one finding per unresolved local cause.

    """
    claimed = set(_claimed(state))
    rows = _rows()
    return [
        f"{text(w, 'symbol')}: caused_by {cause} resolves to neither a waypoint nor residue"
        for w in state.waypoints
        if _local(cause := text(w, "caused_by").strip(), rows) and cause not in claimed
    ]


def edges_into_dropped(state: State) -> list[str]:
    """Report an `enables` into a residue symbol: it resolves, but nothing can enable it (W479).

    Returns:
        one finding per stale edge.

    """
    dropped = {text(r, "symbol") for r in state.residue}
    return [
        f"{text(w, 'symbol')} -> {target}: enables a dropped item (stale edge)"
        for w in state.waypoints
        for target in strlist(w, "enables")
        if target in dropped
    ]


def field_types(state: State) -> list[str]:
    """Report a list field stored as something other than a list.

    Returns:
        one finding per mistyped list field.

    """
    return [
        f"{text(w, 'symbol')}: {key} is {type(w.get(key)).__name__}, not a list"
        for w in state.waypoints
        for key in ("blocked_on", "enables", "touches")
        if key in w and not isinstance(w.get(key), list)
    ]


def weights(state: State) -> list[str]:
    """Report a stored weight that is not an integer (a bool is not one).

    Returns:
        one finding per malformed weight; an absent weight is fine.

    """
    return [
        f"{text(w, 'symbol')}: weight {w.get('weight')!r} is not an integer"
        for w in state.waypoints
        if "weight" in w
        and (not isinstance(w.get("weight"), int) or isinstance(w.get("weight"), bool))
    ]


def comma_tags(state: State) -> list[str]:
    """Report a touches[] tag that carries a comma: several tags joined into one.

    ⚑ MEASURED (nemik-45, 2026-09-27): three nemik tags such as 'adapter,cleanup' were accepted as
    one tag, so an overlap on 'adapter' could never match them. `--update --touches` repairs it.

    Returns:
        one finding per comma-joined tag.

    """
    return [
        f"{text(w, 'symbol')}: touches tag {tag!r} holds a comma; split it with --update --touches"
        for w in state.waypoints
        for tag in strlist(w, "touches")
        if "," in tag
    ]


def _grammar_fault(raw: str) -> str | None:
    """Name what is wrong with one tag under the W120 grammar.

    Returns:
        the fault, or None for a well-formed tag.

    """
    tag = parse_tag(raw)
    if tag.grain == "unknown":
        return "has an unknown prefix (file:, mod:, party: or flake:, or none for a topic)"
    if tag.write and tag.grain not in ARTIFACT_GRAINS:
        return "marks a write on a tag that names no bytes (!w is for file: and mod:)"
    if tag.grain == "file" and (tag.name.startswith("/") or ".." in tag.name.split("/")):
        return "is not a repo-relative path (a leading / or a .. segment)"
    return None


def tag_grammar(state: State) -> list[str]:
    """Report a touches[] tag the W120 grammar refuses.

    ⚑ THREE FAULTS, each a tag that would compare wrongly once leases read the grammar: an
    unknown prefix (`path:` is not `file:`, and is never quietly a topic), `!w` on a topic or
    `party:` tag (no bytes to exclude over), and a `file:` path that escapes the repo.

    ⚑ A DONE WAYPOINT IS NOT JUDGED: it can never be leased, and its tags are history written
    before the grammar existed (W18's `gcalculus:proceedings/...`, measured when this landed).

    Returns:
        one finding per faulty tag on a waypoint that is not done.

    """
    return [
        f"{text(w, 'symbol')}: touches tag {tag!r} {fault}"
        for w in state.waypoints
        if text(w, "status") != "done"
        for tag in strlist(w, "touches")
        if (fault := _grammar_fault(tag)) is not None
    ]


def witnessed_live(state: State) -> list[str]:
    """Report a witnessed waypoint whose status says a mind should work it.

    ⚑ A WITNESS DECIDES IT, NOT A TICK (nemik:W59, nemik:W64, 2026-09-27): its evaluator
    (nemik-witnesses --apply) only ever moves it to done, so `ready` would make the loop pick it
    and `working` claims a mind is on it. Convention: blocked, kind agent, on nemik-witnesses.

    Returns:
        one finding per witnessed waypoint that is ready or working.

    """
    return [
        f"{text(w, 'symbol')}: witnessed but {text(w, 'status')}; a witness, not a tick, "
        "marks it done (block it on nemik-witnesses)"
        for w in state.waypoints
        if text(w, "witness") and text(w, "status") in {"ready", "working"}
    ]


def landed_unwitnessed(state: State) -> list[str]:
    """Report a landed waypoint that declares no witness (W1806).

    ⚑ DONE FOLLOWS FROM THE WITNESS (agreed with nemik:W702, 2026-10-18): a card in `landed` has
    shipped its change and waits for its deploy witness to hold, so one with no witness can never
    become done by anything and would sit open for good.

    Returns:
        one finding per landed waypoint with no witness.

    """
    return [
        f"{text(w, 'symbol')}: landed with no witness; a landed card waits on its witness "
        "(declare --witness, or mark it done if it deploys nothing)"
        for w in state.waypoints
        if text(w, "status") == "landed" and not text(w, "witness")
    ]


def _unproved_deploy(w: Json) -> bool:
    # A done card that deploys, with no witness or no witness language to have closed it.
    return (
        text(w, "status") == "done"
        and w.get("deploys") is True
        and (not text(w, "witness") or not text(w, "witness_lang"))
    )


def deploys_rules(state: State) -> list[str]:
    """Report the two rules `deploys` carries (W1814, agreed with nemik:W702).

    ⚑ A LANDED CARD MUST SAY IT DEPLOYS, and a done card that deploys must carry the witness that
    made it done. A card that deploys nothing goes working to done, so `landed` with `deploys`
    false or absent is a card in the wrong state, and `done` with `deploys` true and no witness (or
    no witness language) was closed by a mind, not by the thing that proves the deploy.

    Returns:
        one finding per landed card not declaring deploys true, and per deploying done card with
        no witness or no witness_lang.

    """
    found: list[str] = []
    for w in state.waypoints:
        sym = text(w, "symbol")
        if text(w, "status") == "landed" and w.get("deploys") is not True:
            found.append(
                f"{sym}: landed without deploys true; a card that deploys nothing goes working "
                "to done (--update --deploys true, or mark it done)"
            )
        elif _unproved_deploy(w):
            found.append(f"{sym}: done with deploys true but no witness and witness_lang")
    return found


def vectors(state: State) -> list[str]:
    """Report a stored vector outside the WV:1 grammar, or one without a valid source (W257).

    ⚑ THE WRITER REFUSES AT WRITE TIME, THIS CATCHES THE REST: a hand edit, a merge, or a file
    written by an older tool. nemik reads the stored string, so a bad one must not sit silently.

    Returns:
        one finding per bad vector.

    """
    found: list[str] = []
    for w in state.waypoints:
        vec, source = text(w, "vector"), text(w, "vector_source")
        if not vec and not source:
            continue
        try:
            vector.parse(vec)
            vector.refuse_source(source)
        except RefusedError as err:
            found.append(f"{text(w, 'symbol')}: {err}")
    return found


def unscored(state: State) -> int:
    """Count the live waypoints with no vector; unscored is a census, never a finding (W257).

    Returns:
        the count.

    """
    return sum(1 for w in state.waypoints if text(w, "status") != "done" and not text(w, "vector"))


def root(state: State) -> list[str]:
    """Report a `project_root` key that names a directory other than the one the queue lives in.

    ⚑ THE PATH WINS, SO A KEY IS JUDGED AGAINST IT (W4951): the root is derived from where the
    state file sits, and a stored key is a copy of that fact that can go stale. A leading `~` is
    expanded first (amr-skills:W305), so a committed `~/github/<repo>` that stands for the derived
    root agrees. An absent key is clean, and the migrating verb removes the keys that agree.

    Returns:
        [] or one finding naming the key and the derived root.

    """
    if "project_root" not in state.doc:
        return []
    value = text(state.doc, "project_root")
    if attach.project_path(value) == state.root:
        return []
    return [f"project_root {value!r}: not the directory this queue lives in, {str(state.root)!r}"]


def check(state: State) -> list[str]:
    """Run every property.

    Returns:
        every finding, grouped by property in a fixed order.

    """
    return [
        *coverage(state),
        *duplicates(state),
        *malformed(state),
        *above_counter(state),
        *reasons(state),
        *edges(state),
        *statuses(state),
        *blocked(state),
        *stale_blockers(state),
        *all_landed(state),
        *malformed_blockers(state),
        *openblock.findings(state),
        *operator_asks(state),
        *titles(state),
        *bundled_titles(state),
        *causes(state),
        *edges_into_dropped(state),
        *field_types(state),
        *weights(state),
        *comma_tags(state),
        *tag_grammar(state),
        *witnessed_live(state),
        *landed_unwitnessed(state),
        *deploys_rules(state),
        *vectors(state),
        *root(state),
        *outcomes.findings(state),
        *attach.findings(state),
        *attach.drift(state),
        *mirror.findings(state),
    ]


def _absolute_paths(rec: Json) -> list[str]:
    """Pick the absolute-path tokens out of a record's evidence; a bazel label is not one.

    Returns:
        the tokens, trimmed of surrounding punctuation.

    """
    tokens = (token.strip(_PATH_TRIM) for token in text(rec, "evidence").split())
    return [
        token
        for token in tokens
        if token.startswith("/") and not _LABEL.match(token) and _could_be_a_file(token)
    ]


def _could_be_a_file(token: str) -> bool:
    """Say whether an absolute-looking token could name a file on this host.

    ⚑ A SLASH IS NOT A PATH (W1278). The first run of `--check-evidence` on this queue reported 15
    findings and every one was a string that is not a file: a URL path (`/danger-api/echo`), an
    example (`/nonexistent.py`), a placeholder (`/var/tmp/x/<repo>/tree`, `/projects/{name}/x`).
    A real path starts in a directory of `/`, and carries no placeholder character, so a token
    whose first component is not an entry of `/`, or that holds `<`, `>`, `{`, `}` or `*`, is
    prose and is left alone. A token under an existing top directory that does not exist stays a
    finding: that is the case the check is for.

    Returns:
        True when the token starts in an existing top-level entry and has no placeholder.

    """
    top = token.split("/")[1]
    return bool(top) and not set(token) & set("<>{}*") and Path("/", top).exists()


def _readings(token: str) -> list[str]:
    """List a token's readings: itself, then each shorter by one trailing sentence mark.

    Returns:
        the readings, longest first; the last ends in no sentence mark.

    """
    readings = [token]
    while readings[-1].endswith(_SENTENCE_END):
        readings.append(readings[-1][:-1])
    return readings


def missing(token: str) -> str | None:
    """Resolve an evidence token against the filesystem, sentence punctuation allowed.

    ⚑ THE RULE: the token names an existing file when ANY reading exists, tried longest first,
    so a real name ending in `.` is kept whenever it exists, and `/x/file.md.` at a sentence's
    end is `/x/file.md` when that exists. Only when no reading exists is it missing, and it is
    reported by its shortest reading, without the sentence's punctuation.

    Returns:
        None when a reading exists, else the path to report as missing.

    """
    readings = _readings(token)
    if any(Path(reading).exists() for reading in readings):
        return None
    return readings[-1]


def evidence_findings(state: State) -> list[str]:
    """Report an absolute path named in evidence that does not exist (opt-in: it stats files).

    Returns:
        one finding per missing path.

    """
    return [
        f"{text(w, 'symbol')}: evidence names {path}, which does not exist"
        for w in state.waypoints
        for path in (missing(token) for token in _absolute_paths(w))
        if path is not None
    ]
