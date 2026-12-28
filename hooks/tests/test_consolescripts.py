# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Tests for `consolescripts`: a venv rule's launcher list judged against what the gate calls."""

import pytest
from mikemol.expect import Having, That

from mikemol.hooks import consolescripts as cs

_MEMBUDGET = '        "mikemol-membudget": "mikemol.fence.membudget_cli:main",\n'
_BUILD = (
    'load("//bazel:venv.bzl", "venv_from_hub")\n'
    "\n"
    "venv_from_hub(\n"
    '    name = ".venv",\n'
    "    # mikemol-ghost is only named in this comment, so it is not a launcher\n"
    "    console_scripts = {\n"
    '        "mikemol-commit": "mikemol.hooks.commit_kata:main",\n'
    f"{_MEMBUDGET}"
    '        "mikemol-bazel-admit": "mikemol.hooks.bazel_admit:main",\n'
    "    },\n"
    ")\n"
)

_HOOKS = (
    "[project]\n"
    'name = "mikemol-hooks"\n'
    "\n"
    "[project.scripts]\n"
    'mikemol-commit = "mikemol.hooks.commit_kata:main"\n'
    'mikemol-bazel-admit = "mikemol.hooks.bazel_admit:main"\n'
)

_FENCE = (
    "[project]\n"
    'name = "mikemol-fence"\n'
    "\n"
    "[project.scripts]\n"
    'mikemol-membudget = "mikemol.fence.membudget_cli:main"\n'
)

_NOTHING_DECLARED = '[project]\nname = "mikemol-plain"\n'


def test_deleting_one_launcher_from_the_venv_rule_names_exactly_that_script() -> None:
    """W2713: the full required set passes, and the same set minus one line names the one."""
    must = {"mikemol-commit", "mikemol-membudget", "mikemol-bazel-admit"}
    That(cs.missing(_BUILD, must)).equals([])
    without = _BUILD.replace(_MEMBUDGET, "")
    That(cs.missing(without, must)).equals(["mikemol-membudget"])


def test_a_word_in_a_gate_script_that_no_dist_declares_is_not_demanded() -> None:
    """W2713: prose or another repo's tool in a gate script is narrowed away by the declarations."""
    known = cs.declared([_HOOKS, _FENCE])
    wanted = cs.tokens(["exec mikemol-commit\necho see mikemol-elsewhere docs\n"])
    That(wanted).equals({"mikemol-commit", "mikemol-elsewhere"})
    That(cs.required(wanted, known)).equals({"mikemol-commit"})


def test_the_indirect_names_the_caller_adds_are_required_without_a_gate_word() -> None:
    """W2713: the admitter's two are reached through the shim, so the caller names them once."""
    got = cs.required(set(), set(), ["mikemol-bazel-admit", "mikemol-membudget"])
    That(got).equals({"mikemol-bazel-admit", "mikemol-membudget"})


def test_declared_reads_scripts_across_dists_and_skips_one_that_declares_none() -> None:
    """W2713: the union of every `[project.scripts]` table; a pyproject with none adds nothing."""
    got = cs.declared([_HOOKS, _FENCE, _NOTHING_DECLARED])
    That(got).equals({"mikemol-commit", "mikemol-bazel-admit", "mikemol-membudget"})


def test_a_script_named_only_in_a_comment_is_not_listed_by_the_venv_rule() -> None:
    """W2713: the BUILD text is read as syntax, so a comment cannot satisfy a requirement."""
    Having(cs.listed(_BUILD)).lacks("mikemol-ghost")
    That(cs.missing(_BUILD, {"mikemol-ghost"})).equals(["mikemol-ghost"])


def test_a_build_with_no_literal_venv_dict_is_refused_not_judged() -> None:
    """W2713: no venv_from_hub call with a literal dict means nothing can be judged: it raises."""
    with pytest.raises(cs.NoVenvRuleError):
        cs.listed('py_library(name = "x")\n')
    with pytest.raises(cs.NoVenvRuleError):
        cs.listed('venv_from_hub(name = ".venv", console_scripts = SCRIPTS)\n')
