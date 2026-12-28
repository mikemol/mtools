# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The scheduler payload: the queue forced into the tick's context, budgeted, or refused.

⚑⚑ OPERATOR RULING D4: A PAYLOAD THAT CANNOT FIT IS REFUSED, NEVER TRIMMED SILENTLY. The ladder
drops residue, then evidence, then `host`, then the steps below the top 5/2/1, then the titles of
the lower waypoints (each stays named by symbol and status), and `PayloadOverBudgetError` is
raised when even the last rung is over. The survey measured the alternatives: mtools emitted
56159 characters under a 12000 budget with `TRUNCATED:` attached.

⚑⚑ TWO THINGS ARE NEVER A RUNG (coordinator ruling, 2026-09-23): the STANDING RULES (`preamble`
and `standing`) and the FIRST READY WAYPOINT'S STEP. The rules are the guardrails — among them
the GIT_*-decoy rule written after a real incident — and a tick that loses them can repeat it;
the step is the unit of work the tick needs. mtools' W24 once lost its step to `steps-below-1`,
and the fix for that then dropped the rules instead. When the two together do not fit, the
payload is refused, naming both sizes.

⚑ LIVE WAYPOINTS ARE LISTED working, ready, blocked (skill section 3), each group in file order.
A blocked W22 listed above a ready W24 put the tick's attention on the item it cannot work.

⚑⚑ `truncated` IS EMITTED ONLY WHEN A RUNG DROPPED SOMETHING, and the budget is measured WITH the
marker on. sre's was a constant True (its 5552-character fixture payload said it was truncated),
and el-openglo's appended the marker after measuring, so a payload could pass the check and
still be over by the marker's length.

⚑ `state_path` IS THE PATH THIS WAS BUILT FROM, NEVER THE FILE'S OWN KEY. mtools' renderer read
`state_path` from the document, so a payload built from a scratch copy named the LIVE file and
every copy-based test targeted live.

⚑ THE RECONCILE COMMAND IS ABSOLUTE. A cron tick's PATH does not carry the venv, so the bare
`mikemol-paths-forward` it once named did not resolve there.

⚑ THE FORMAT IS el-openglo's TEXT (D6, pending the operator), made repo-neutral: the scheduler
verbs come from the file's `bindings`, and there is no repo-specific ground-truth command. The
rules are three declared keys, emitted verbatim: el-openglo's `preamble`, and mtools'
`standing` (a list) and `host` (an object). `host` describes the machine, not a guardrail, so
it is droppable.
"""

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from mikemol.pathsforward.digest import v2
from mikemol.pathsforward.model import Json, State, ordered, strlist, text, ticks
from mikemol.pathsforward.overlap import overlaps

PROG = "mikemol-paths-forward"
PAYLOAD_BUDGET = 6000
_BLOCKED_NAMED = 20
"""More blocked cards than this are counted on the `also live` line, not listed (W973)."""
CLIP = 160
_ELLIPSIS = "..."
_EVIDENCE = "      evidence:"
_TOP_STEPS = (5, 2, 1)
_HIDDEN = ("done", "dropped")
_READY = "ready"


class PayloadOverBudgetError(RuntimeError):
    """Even the last rung is over budget; arming with it would be arming with a lie."""


def script_command() -> str:
    """Name this tool by an absolute path, because a cron tick's PATH does not carry the venv.

    Tried in order: the running console script (`sys.argv[0]`, resolved), the console script
    beside the running interpreter, then that interpreter with `-m`.

    Returns:
        an absolute command.

    """
    script = Path(sys.argv[0])
    if script.name == PROG and script.is_file():
        return str(script.resolve())
    python = Path(sys.executable).absolute()
    sibling = python.parent / PROG
    if sibling.is_file():
        return str(sibling)
    return f"{python} -m mikemol.pathsforward"


@dataclass(frozen=True)
class Request:
    """What a payload is built from: the state, where it was read, when, and by which command."""

    state: State
    state_path: Path
    generated_at: str
    budget: int = PAYLOAD_BUDGET
    command: str = field(default_factory=script_command)
    atomize: str | None = None
    inbound: tuple[str, ...] = ()


@dataclass(frozen=True)
class Sections:
    """Which optional sections a payload holds, so the ladder drops only what exists.

    The two flags are fields of one argument and not boolean positional parameters of `ladder`,
    which the pinned codon cannot express as keyword-only (it rejects a bare `*,`).
    """

    host: bool
    inbound: bool = False


@dataclass(frozen=True)
class _Rung:
    """One step of the ladder: how much to keep, and what that drops."""

    steps: int
    evidence: bool
    residue: bool
    host: bool
    collapsed: bool
    dropped: tuple[str, ...]
    # the done list grows by one symbol per finished waypoint and is never acted on; a rung
    # that kept it forever would put every ladder over budget eventually (W377, 6043/6000)
    done_list: bool = True
    # ⚑ THE INBOUND ROWS ARE THE LAST THING ANY RUNG DROPS (W577): a peer's ask that nobody has
    # claimed is what a tick must not miss. Only the rung after the done list collapses them to
    # their heading, and that rung says so in `dropped`.
    inbound: bool = True


def _binding(state: State, capability: str) -> str:
    """Name the tool bound to a capability, or the capability when unbound.

    Returns:
        the binding.

    """
    raw = state.doc.get("bindings")
    bound = cast("Json", raw).get(capability) if isinstance(raw, dict) else None
    return str(bound) if bound else capability


def header(req: Request) -> list[str]:
    """Build the lines every rung keeps.

    Returns:
        the header lines.

    """
    state, path = req.state, req.state_path
    return [
        "[paths-forward tick] Invoke the paths-forward-loop skill and run ONE tick (section 4).",
        f"state_path={path}",
        f"project_root={text(state.doc, 'project_root')}",
        f"counter={state.counter} state_hash={v2(state.waypoints)} generated_at={req.generated_at}",
        (
            f"Reconcile first: `{req.command} --state {path} --verify <state_hash>`; "
            "a `divergence` line in its output means the FILE wins."
        ),
        (
            f"Re-arm when the hash changes: {_binding(state, 'SCHEDULE_CREATE')} a fresh job from "
            f"`--payload`, verify with {_binding(state, 'SCHEDULE_LIST')}, THEN "
            f"{_binding(state, 'SCHEDULE_DELETE')} the predecessor "
            f"(job_id={text(state.doc, 'job_id') or '-'})."
        ),
        # ⚑ THE ATOMIZE LINE IS HEADER, NOT A RUNG: it tells the tick what its unit of work IS
        # (a split, not more of the same), so no budget pressure may drop it.
        *([req.atomize] if req.atomize else []),
        # ⚑ OVERLAP LINES RIDE THE HEADER TOO (W123): a shared touches tag between two live
        # items is the advance declaration of a collision (the operator: "that's why we have
        # touches"), so the tick must see it before choosing, not after a clash.
        *overlaps(state.waypoints),
    ]


def guards(state: State) -> list[str]:
    """Build the standing rules every rung keeps: `preamble` and `standing`, verbatim.

    Returns:
        the block's lines; [] when neither key is set.

    """
    out: list[str] = []
    raw_pre = state.doc.get("preamble")
    pre = raw_pre.splitlines() if isinstance(raw_pre, str) else strlist(state.doc, "preamble")
    if pre:
        out += ["preamble:", *(f"  {line}" for line in pre)]
    standing = strlist(state.doc, "standing")
    if standing:
        out += ["standing:", *(f"  - {line}" for line in standing)]
    return out


def host_block(state: State) -> list[str]:
    """Build the droppable `host` block, verbatim.

    Returns:
        the block's lines; [] when `host` is unset or empty.

    """
    host = state.doc.get("host")
    if isinstance(host, dict) and host:
        pairs = cast("Json", host)
        return ["host:", *(f"  {key}={_host_value(value)}" for key, value in pairs.items())]
    return []


def rules(state: State) -> list[str]:
    """Build the whole rules block: the standing rules, then `host`.

    Returns:
        the block's lines; [] when none of the three keys is set.

    """
    return guards(state) + host_block(state)


def _host_value(value: object) -> str:
    """Render one `host` value; a list is comma-joined.

    Returns:
        the text.

    """
    if isinstance(value, list):
        return ",".join(str(item) for item in cast("list[object]", value))
    return str(value)


LIST_CAP = 12
"""Most symbols a stanza names from one list before it counts the rest (W1041)."""


def capped(items: list[str]) -> str:
    """Join a symbol list, keeping the first LIST_CAP and counting the rest (W1041).

    ⚑ A card that waits on hundreds cannot shrink below its own list, so the stanza would exceed the
    payload budget at every rung; the file holds the full list.

    Returns:
        the comma-joined items, with `(+N more)` appended when some were dropped.

    """
    shown = ",".join(items[:LIST_CAP])
    return f"{shown}(+{len(items) - LIST_CAP} more)" if len(items) > LIST_CAP else shown


def stanza(w: Json) -> str:
    """Render one live waypoint in full.

    Returns:
        identity, next step, the witness query when one is set (W131), the RFC 5545 times when
        set (W300), first line of evidence.

    """
    on = strlist(w, "blocked_on")
    kind = text(w, "blocked_kind") or "-"
    blocked = f" blocked_on={capped(on)}({kind})" if on else ""
    evidence = text(w, "evidence").splitlines()
    witness = text(w, "witness")
    times = " ".join(
        [f"{key}={text(w, key)}" for key in ("dtstart", "due", "rrule") if text(w, key)]
        + [f"exdate={exdate}" for exdate in strlist(w, "exdates")]
        + [f"alarm={alarm}" for alarm in strlist(w, "alarms")]
    )
    return (
        f"  {text(w, 'symbol')} [{text(w, 'status')}]{blocked} ticks_blocked={ticks(w)} :: "
        f"{text(w, 'title')}\n"
        f"      next: {text(w, 'next_bounded_step')}\n"
        + (f"      witness: {witness}\n" if witness else "")
        + (f"      when: {times}\n" if times else "")
        + f"{_EVIDENCE} {evidence[0] if evidence else '-'}"
    )


def clip(block: str) -> str:
    """Collapse a stanza to its first line, clipped to CLIP characters.

    Returns:
        the collapsed line.

    """
    head = block.splitlines()[0]
    return head if len(head) <= CLIP else head[: CLIP - len(_ELLIPSIS)] + _ELLIPSIS


def _shown(state: State) -> list[Json]:
    """List the unhidden waypoints in the one order every view shares (`model.ordered`).

    Returns:
        the live waypoints.

    """
    return [w for w in ordered(state.waypoints) if text(w, "status") not in _HIDDEN]


def _pinned(live: list[Json]) -> int:
    """Find the first ready waypoint, whose stanza every rung keeps whole.

    Returns:
        its index, or 0 when none is ready (the top stanza is always kept).

    """
    return next(
        (i for i, w in enumerate(live) if text(w, "status") == _READY and not text(w, "witness")),
        0,
    )


def ladder(n_live: int, sections: Sections) -> list[_Rung]:
    """List the rungs in order, from everything to the least a tick can act on.

    Returns:
        the rungs; the host rung exists only when there is a host block to drop, and the
        inbound rung (the very last) only when there is an inbound section to collapse.

    """
    rungs = [
        _Rung(n_live, evidence=True, residue=True, host=True, collapsed=True, dropped=()),
        _Rung(
            n_live, evidence=True, residue=False, host=True, collapsed=True, dropped=("residue",)
        ),
        _Rung(
            n_live,
            evidence=False,
            residue=False,
            host=True,
            collapsed=True,
            dropped=("residue", "evidence"),
        ),
    ]
    trimmed: tuple[str, ...] = ("residue", "evidence")
    if sections.host:
        trimmed += ("host",)
        rungs.append(
            _Rung(
                n_live, evidence=False, residue=False, host=False, collapsed=True, dropped=trimmed
            )
        )
    rungs += [
        _Rung(
            top,
            evidence=False,
            residue=False,
            host=False,
            collapsed=True,
            dropped=(*trimmed, f"steps-below-{top}"),
        )
        for top in _TOP_STEPS
    ]
    last = _TOP_STEPS[-1]
    rungs.append(
        _Rung(
            last,
            evidence=False,
            residue=False,
            host=False,
            collapsed=False,
            dropped=(*trimmed, f"steps-below-{last}", "titles"),
        )
    )
    bare = (*trimmed, f"steps-below-{last}", "titles", "done-list")
    rungs.append(
        _Rung(
            last,
            evidence=False,
            residue=False,
            host=False,
            collapsed=False,
            dropped=bare,
            done_list=False,
        )
    )
    if sections.inbound:
        rungs.append(
            _Rung(
                last,
                evidence=False,
                residue=False,
                host=False,
                collapsed=False,
                dropped=(*bare, "inbound-rows"),
                done_list=False,
                inbound=False,
            )
        )
    return rungs


def _waypoint_lines(live: list[Json], rung: _Rung) -> list[str]:
    """Render the live waypoints one rung keeps: the top and the first ready whole.

    ⚑⚑ NO RUNG DROPS A LIVE WAYPOINT (el-openglo:W97, mtools:W524). The last rungs once left out
    every waypoint below the pinned one, so a payload-only tick believed ready work did not
    exist (el-openglo's W188, W200..., mtools' W520 on 2026-10-03). Those rungs now drop the
    TITLES: each remaining live waypoint is still named, as `symbol[status]` on one line.

    Returns:
        the lines; a collapsed waypoint is one clipped line, or a symbol on the last rungs.

    """
    keep = _pinned(live)
    out: list[str] = []
    named: list[str] = []
    shut = 0
    for i, w in enumerate(live):
        if i < rung.steps or i == keep:
            out.append(stanza(w))
        elif rung.collapsed:
            out.append(clip(stanza(w)))
        else:
            named.append(f"{text(w, 'symbol')}[{text(w, 'status')}]")
            shut += text(w, "status") == "blocked"
    # ⚑ HUNDREDS OF BLOCKED CARDS ARE COUNTED, NOT LISTED (el-openglo:W484, mtools:W973).
    # el-openglo's payload was refused at 7,258 characters because this line named every live
    # card, 440 of them blocked behind one. Only READY and WORKING cards must be named (W97: a
    # payload-only tick must not believe ready work does not exist); a blocked card is waiting,
    # and the file lists it. A small queue keeps today's line byte for byte.
    if shut > _BLOCKED_NAMED:
        named = [n for n in named if not n.endswith("[blocked]")]
        named.append(f"+{shut} blocked (read state_path)")
    if named:
        out.append(f"  also live: {', '.join(named)}")
    return out


def _compose(req: Request, rung: _Rung) -> str:
    """Render the payload one rung describes, with its truncation marker when it dropped anything.

    Returns:
        the payload text.

    """
    state = req.state
    done = [text(w, "symbol") for w in state.waypoints if text(w, "status") == "done"]
    lines = header(req) + guards(state)
    # ⚑ THE INBOUND SECTION SITS RIGHT AFTER THE STANDING RULES, before any waypoint, and is the
    # last thing the ladder gives up (see `_Rung.inbound`): the heading survives even then.
    lines += list(req.inbound if rung.inbound else req.inbound[:1])
    if rung.host:
        lines += host_block(state)
    lines.append("waypoints:")
    lines += _waypoint_lines(_shown(state), rung)
    if done:
        listed = ", ".join(done) if rung.done_list else "symbols in state_path"
        lines.append(f"  done ({len(done)}): {listed}")
    if rung.residue and state.residue:
        lines += [
            "residue:",
            *(f"  {text(r, 'symbol')}: {text(r, 'reason')}" for r in state.residue),
        ]
    body = "\n".join(lines)
    if not rung.evidence:
        body = "\n".join(ln for ln in body.splitlines() if not ln.startswith(_EVIDENCE))
    if rung.dropped:
        body += f"\ntruncated=true dropped={','.join(rung.dropped)} - read state_path for the rest."
    return body


def _kept_sizes(state: State) -> tuple[int, int]:
    """Measure the two things no rung drops: the standing rules and the first ready stanza.

    Returns:
        (standing-rules characters, first-ready-stanza characters).

    """
    live = _shown(state)
    step = len(stanza(live[_pinned(live)])) if live else 0
    return len("\n".join(guards(state))), step


def build(req: Request) -> str:
    """Build the payload from the first rung that fits the budget, marker included.

    Returns:
        the payload, at most `req.budget` characters.

    Raises:
        PayloadOverBudgetError: when no rung fits; it names both sizes no rung drops.

    """
    rungs = ladder(
        len(_shown(req.state)),
        Sections(host=bool(host_block(req.state)), inbound=len(req.inbound) > 1),
    )
    size = 0
    for rung in rungs:
        body = _compose(req, rung)
        size = len(body)
        if size <= req.budget:
            return body
    standing, step = _kept_sizes(req.state)
    msg = (
        f"payload is {size} characters even at the last rung; the budget is {req.budget}. "
        f"The standing rules are {standing} characters and the first ready waypoint's "
        f"stanza is {step}; neither is ever dropped. Shorten one, or split the waypoint."
    )
    raise PayloadOverBudgetError(msg)
