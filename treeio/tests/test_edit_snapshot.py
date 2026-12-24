# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `edit_snapshot`: the old one-module surface re-exports the split modules."""

from __future__ import annotations

from mikemol.expect import That

from mikemol.treeio import ambient, context, contract, edit_snapshot, errors, restore, snapshot

_EXPORTED = [
    "AmbientConflict",
    "AmbientConflictError",
    "AmbientVocabError",
    "Ambient",
    "INTENT",
    "IntentConflict",
    "MutationContractError",
    "NEAR_MISS_SPELLINGS",
    "SANCTIONED_OVERRIDES",
    "SNAPSHOT_STATE",
    "TENANT",
    "announce",
    "cli_main",
    "contents",
    "guard",
    "naming_tenant",
    "require_at_entry",
    "require_explicit_mutation",
    "resolve_intent",
    "restore",
    "sanctioned_setters",
    "snapshot",
    "snapshot_once",
]


def test_every_exported_name_is_the_split_modules_own_object() -> None:
    """A repointed caller gets the very objects, not copies, so except clauses agree."""
    That(edit_snapshot.MutationContractError).is_same(errors.MutationContractError)
    That(edit_snapshot.AmbientVocabError).is_same(errors.AmbientVocabError)
    That(edit_snapshot.Ambient).is_same(ambient.Ambient)
    That(edit_snapshot.AmbientConflict).is_same(ambient.AmbientConflictError)
    That(edit_snapshot.AmbientConflictError).is_same(ambient.AmbientConflictError)
    That(edit_snapshot.IntentConflict).is_same(ambient.AmbientConflictError)
    That(edit_snapshot.SANCTIONED_OVERRIDES).is_same(ambient.SANCTIONED_OVERRIDES)
    That(edit_snapshot.INTENT).is_same(context.INTENT)
    That(edit_snapshot.TENANT).is_same(context.TENANT)
    That(edit_snapshot.SNAPSHOT_STATE).is_same(context.SNAPSHOT_STATE)
    That(edit_snapshot.naming_tenant).is_same(context.naming_tenant)
    That(edit_snapshot.resolve_intent).is_same(context.resolve_intent)
    That(edit_snapshot.sanctioned_setters).is_same(context.sanctioned_setters)
    That(edit_snapshot.NEAR_MISS_SPELLINGS).is_same(contract.NEAR_MISS_SPELLINGS)
    That(edit_snapshot.cli_main).is_same(contract.cli_main)
    That(edit_snapshot.guard).is_same(contract.guard)
    That(edit_snapshot.require_at_entry).is_same(contract.require_at_entry)
    That(edit_snapshot.require_explicit_mutation).is_same(contract.require_explicit_mutation)
    That(edit_snapshot.snapshot_once).is_same(contract.snapshot_once)
    That(edit_snapshot.snapshot).is_same(snapshot.snapshot)
    That(edit_snapshot.announce).is_same(snapshot.announce)
    That(edit_snapshot.contents).is_same(restore.contents)
    That(edit_snapshot.restore).is_same(restore.restore)


def test_all_lists_exactly_the_exported_names() -> None:
    """The public surface is the list, with no stray helper in it."""
    That(sorted(edit_snapshot.__all__)).equals(sorted(_EXPORTED))
