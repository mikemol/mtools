# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `context`: the intent and tenant ambients and the snapshot record."""

from __future__ import annotations

import contextvars
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, needed, present

from mikemol.treeio import ambient
from mikemol.treeio.ambient import AmbientConflictError
from mikemol.treeio.context import (
    INTENT,
    SNAPSHOT_STATE,
    TENANT,
    IntentConflict,
    SnapshotState,
    bind_intent,
    naming_tenant,
    resolve_intent,
    sanctioned_setters,
)
from mikemol.treeio.errors import AmbientVocabError

if TYPE_CHECKING:
    from collections.abc import Callable


def _fresh[T](fn: Callable[[], T]) -> T:
    """Run `fn` as its own invocation, in a genuinely fresh context.

    Returns:
        Whatever `fn` returns.

    """
    return contextvars.copy_context().run(fn)


def test_the_intent_ambient_is_closed_to_apply_and_dry_run_and_names_its_two_readings() -> None:
    """Intent is write-once over two values, and a conflict says what the two readings are."""
    That((INTENT.kw, INTENT.vocab)).equals(("intent", ("apply", "dry-run")))
    needed(INTENT.two_readings.startswith("These are two different propositions spelled the same"))
    Having(INTENT.two_readings).contains("'what the operator asked for'")
    Having(INTENT.two_readings).contains("'what this branch actually does'")


def test_the_tenant_ambient_is_closed_to_live_and_sandbox_and_says_why() -> None:
    """Tenant is write-once over two values, and a conflict says one report read two stores."""
    That((TENANT.kw, TENANT.vocab)).equals(("tenant", ("live", "sandbox")))
    Having(TENANT.two_readings).contains("plausible rows nobody can distinguish")
    Having(TENANT.two_readings).contains("one report read two stores")


def test_bind_intent_binds_once_and_a_second_binding_raises() -> None:
    """Binding records the value and the origin, and a second binding names both sites."""

    def bind() -> tuple[str | None, str | None, str]:
        tokens = bind_intent("apply", "argv at tool (--apply)")
        return INTENT.get(), INTENT.origin(), str(len(tokens))

    def rebind() -> str:
        bind_intent("apply", "argv at tool (--apply)")
        try:
            bind_intent("dry-run", "somewhere else")
        except AmbientConflictError as e:
            return e.origin
        return "NO RAISE"

    That(_fresh(bind)).equals(("apply", "argv at tool (--apply)", "2"))
    That(_fresh(rebind)).equals("argv at tool (--apply)")


def test_resolve_intent_binds_when_unbound_agrees_silently_and_refuses_a_disagreement() -> None:
    """The three arms: bind, agree, and disagree."""

    def arms() -> tuple[str | None, str | None, str | None, str | None]:
        before = resolve_intent("nobody")
        bound = resolve_intent("first", stated="dry-run")
        agreed = resolve_intent("second", stated="dry-run")
        try:
            resolve_intent("third", stated="apply")
        except AmbientConflictError:
            return before, bound, agreed, INTENT.origin()
        return None, None, None, "NO RAISE"

    That(_fresh(arms)).equals((None, "dry-run", "dry-run", "stated at first"))


def test_naming_tenant_returns_the_label_a_result_must_carry() -> None:
    """Binding the tenant hands back the bracketed label so a printed result names its store."""

    def name() -> tuple[str, str | None]:
        return naming_tenant("live", "a-report"), TENANT.get()

    That(_fresh(name)).equals(("[tenant=live]", "live"))


def test_two_independent_tenant_resolutions_in_one_invocation_raise_naming_the_first() -> None:
    """The wrong-store incident in miniature: two functions, one report, two answers."""

    def coverage() -> str:
        return naming_tenant("sandbox", "_live_indexed")

    def selectivity() -> str:
        return naming_tenant("live", "_selectivity")

    def report() -> str:
        coverage()
        try:
            selectivity()
        except AmbientConflictError as e:
            return str(e)
        return "NO RAISE"

    message = _fresh(report)
    Having(message).contains("bound:    'sandbox'  by stated at _live_indexed")
    Having(message).contains("attempted:'live'  at stated at _selectivity")


def test_a_tenant_outside_the_vocabulary_is_refused() -> None:
    """An unrecognised tenant never binds: the refusal quotes the two it wanted."""

    def bad() -> str:
        try:
            naming_tenant("prod", "a-report")
        except AmbientVocabError as e:
            return str(e)
        return "NO RAISE"

    Having(_fresh(bad)).contains("tenant='prod' is not one of 'live' / 'sandbox'")


def test_the_snapshot_record_starts_unbound_and_its_copied_set_is_its_own() -> None:
    """No record exists before a snapshot, and two records never share one copied set."""
    That(_fresh(SNAPSHOT_STATE.get)).is_same(None)
    first = SnapshotState(sha=None, label="a")
    second = SnapshotState(sha="deadbeef", label="b")
    first.copied.add("x.agda")
    That((first.sha, first.label, first.copied)).equals((None, "a", {"x.agda"}))
    That((second.sha, second.label, second.copied)).equals(("deadbeef", "b", set()))


def test_the_snapshot_copied_set_accumulates_and_a_latch_would_not() -> None:
    """The record keeps one sha and grows its copies, which a module-level latch cannot say."""

    def accumulate() -> tuple[str | None, int]:
        SNAPSHOT_STATE.set(SnapshotState(sha="deadbeef", label="t"))
        state = SNAPSHOT_STATE.get()
        state = present(state)
        state.copied.add("a.agda")
        state.copied.add("b.agda")
        again = SNAPSHOT_STATE.get()
        again = present(again)
        return again.sha, len(again.copied)

    That(_fresh(accumulate)).equals(("deadbeef", len(("a.agda", "b.agda"))))


def test_a_write_in_one_context_does_not_reach_a_sibling_context() -> None:
    """The latch's bug in miniature: sibling invocations must not share arming."""
    probe = contextvars.ContextVar[dict[str, bool] | None]("probe_isolation", default=None)
    _fresh(lambda: probe.set({"armed": True}))
    That(_fresh(probe.get)).is_same(None)
    _fresh(lambda: SNAPSHOT_STATE.set(SnapshotState(sha="x", label="t")))
    That(_fresh(SNAPSHOT_STATE.get)).is_same(None)


def test_the_sanctioned_setters_are_enumerable_data_and_each_call_gets_its_own_copy() -> None:
    """A new binding site is a new key, so a gate can refuse it; the census is data."""
    got = sanctioned_setters()
    That(sorted(got)).equals(
        [
            ("intent", "require_explicit_mutation"),
            ("intent", "resolve_intent"),
            ("snapshot", "snapshot"),
            ("snapshot", "snapshot_once"),
            ("tenant", "naming_tenant"),
        ]
    )
    That(got["intent", "resolve_intent"]).equals("binds a stated intent when none is ambient")
    got.clear()
    That(len(sanctioned_setters())).equals(len(("a", "b", "c", "d", "e")))


def test_the_old_conflict_names_are_the_one_error_class() -> None:
    """Paperkit's earlier spellings stay importable and are the same class, not subclasses."""
    That(IntentConflict).is_same(AmbientConflictError)
    That(ambient.AmbientConflict).is_same(AmbientConflictError)


def test_an_unregistered_tenant_override_is_refused_through_the_shared_machinery() -> None:
    """The tenant ambient is the same mechanism as intent, so its override roster refuses too."""
    with pytest.raises(ValueError, match="NOT REGISTERED"):
        TENANT.override("live", reason="because", label="not_registered")
