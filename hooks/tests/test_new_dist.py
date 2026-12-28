# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the pure core of mikemol-new-dist, over text fixtures shaped like the real files.

W944. ⚑ THE CLEAN RENAME IS THE POSITIVE CONTROL: without it, "a bad input is refused" cannot be
told from a generator that refuses everything. Every fixture is inline, so no repository, uv or
network is read.
"""

from __future__ import annotations

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import new_dist

_BUILD = (
    "# SPDX\n# history of pathwalk's birth (mtools:W573)\n\n"
    'load("@pathwalk_dev//:requirements.bzl", dev_requirement = "requirement")\n'
    'py_library(name = "pathwalk", srcs = glob(["src/mikemol/pathwalk/**/*.py"]))\n'
)
_PYPROJECT = (
    "[project]\n# ⚑ THE WALK extracted from pycodemod.\n# second history line\n"
    'name = "mikemol-pathwalk"\nversion = "0.1.0"\n'
    'description = "Expand directory operands."\n'
    'keywords = ["walk", "worktree"]\n\n'
    '[tool.setuptools.package-data]\n"mikemol.pathwalk" = ["py.typed"]\n\n'
    '[tool.ruff.lint.per-file-ignores]\n"tests/test_walk.py" = ["assert"]\n'
    '"src/mikemol/pathwalk/walk.py" = ["suspicious-subprocess-import"]\n'
)
_REQ_DEV = (
    "mypy==2.3.1\n    # via mikemol-atomicwrite (pyproject.toml:dev)\n"
    "pytest==9.0\n    # via mikemol-pathwalk (pyproject.toml:dev)\n"
)
_TEMPLATE = {
    "BUILD.bazel": _BUILD,
    "paper.toml": '[paper]\ntitle = "mikemol.pathwalk"\nout = "PATHWALK.md"\n',
    "pyproject.toml": _PYPROJECT,
    "requirements.txt": "# generated for pathwalk\n",
    "requirements-dev.txt": _REQ_DEV,
}
_MODULE = (
    'pip.parse(\n    hub_name = "pathwalk_deps",\n    python_version = "3.13",\n'
    '    requirements_lock = "//pathwalk:requirements.txt",\n)\n\n# next dist\n'
    'pip.parse(\n    hub_name = "pathwalk_dev",\n    python_version = "3.13",\n'
    '    uv_lock = "//pathwalk:uv.lock",\n)\n'
    'use_repo(\n    pip,\n    "pathwalk_deps",\n    "pathwalk_dev",\n    "other_deps",\n)\n'
)
_INSTALL = (
    "# Installing\n\nThere are 3 of them, listed below.\n\n"
    "- `atomicwrite` (`mikemol-atomicwrite`): durable writes. A library, no scripts.\n"
    "- `fence` (`mikemol-fence`): run a command in a cgroup. Scripts:\n  `mikemol-fence`.\n"
    "- `pathwalk` (`mikemol-pathwalk`): the walk. A library, no scripts.\n\nAfter the list.\n"
)
_TWO_ATTRIBUTIONS = 2
_NEW_ENTRY = "- `htmlstruct` (`mikemol-htmlstruct`): HTML read as structure. A library, no scripts."


def test_the_skeleton_renames_the_template_everywhere_and_cuts_its_history() -> None:
    """The positive control: the new name appears, the template's name and history do not."""
    files = new_dist.skeleton("htmlstruct", "Read HTML as structure.", _TEMPLATE)
    build = files["BUILD.bazel"]
    Having(build).contains("@htmlstruct_dev")
    Having(build).contains("src/mikemol/htmlstruct/**")
    Having(build).lacks("history of")
    Having(build.replace("from //pathwalk;", "")).lacks("pathwalk")
    py = files["pyproject.toml"]
    Having(py).contains('name = "mikemol-htmlstruct"')
    Having(py).contains('description = "Read HTML as structure."')
    Having(py).contains('keywords = ["htmlstruct"]')
    Having(py).lacks("THE WALK")
    Having(py).contains('"mikemol.htmlstruct" = ["py.typed"]')
    Having(py).lacks("pathwalk")
    needed(py.endswith('[tool.ruff.lint.per-file-ignores]\n"tests/test_smoke.py" = ["assert"]\n'))


def test_the_requirements_attributions_name_the_new_distribution() -> None:
    """`via mikemol-<dist> (pyproject.toml:dev)` is retargeted whichever dist the template had."""
    dev = new_dist.skeleton("htmlstruct", "d", _TEMPLATE)["requirements-dev.txt"]
    That(dev.count("via mikemol-htmlstruct (pyproject.toml:dev)")).equals(_TWO_ATTRIBUTIONS)
    Having(dev).lacks("atomicwrite")


def test_the_package_the_test_and_the_empty_files_are_generated() -> None:
    """A smoke test so the suite is never empty; the ratchet baseline and warrants start empty."""
    files = new_dist.skeleton("htmlstruct", "Read HTML.", _TEMPLATE)
    init = files["src/mikemol/htmlstruct/__init__.py"]
    needed(init.endswith('"""mikemol.htmlstruct: Read HTML."""\n'))
    holds(not files["src/mikemol/htmlstruct/py.typed"])
    holds(not files["ratchet-preview.txt"])
    holds(not files["warrants.bib"])
    Having(files["tests/test_smoke.py"]).contains("import mikemol.htmlstruct as package")
    Having(files["paper.toml"]).contains('out = "HTMLSTRUCT.md"')
    needed(files["rubric.tsv"].startswith("# rubric.tsv"))


def test_a_long_description_is_wrapped_so_the_scaffold_passes_its_own_line_limit() -> None:
    """The control (W1413): a 46-word description gives lines of at most 100 and all its words."""
    words = ["scan"] * 40 + ["twosided", "ADF", "scanning", "for", "eSCL", "devices"]
    description = " ".join(words)
    init = new_dist.skeleton("scan", description, _TEMPLATE)["src/mikemol/scan/__init__.py"]
    compile(init, "<init>", "exec")
    holds(max(len(line) for line in init.splitlines()) <= new_dist.LINE_LIMIT)
    docstring = init.split('"""')[1]
    needed(docstring.startswith("mikemol.scan.\n\n"))
    That(" ".join(docstring.split()[1:])).equals(description)


def test_a_description_that_fits_keeps_the_one_line_docstring() -> None:
    """The boundary: exactly at the limit stays one line, one character more wraps."""
    base = 'mikemol.scan: """"""'
    fits = "a" * (new_dist.LINE_LIMIT - len(base))
    one = new_dist.skeleton("scan", fits, _TEMPLATE)["src/mikemol/scan/__init__.py"]
    needed(one.endswith(f'"""mikemol.scan: {fits}"""\n'))
    over = new_dist.skeleton("scan", fits + "a", _TEMPLATE)["src/mikemol/scan/__init__.py"]
    Having(over.split('"""')[1]).contains("\n\n")


@pytest.mark.parametrize("bad", ["", "Html", "9html", "html-struct", "html struct", "html_struct"])
def test_a_name_that_is_not_a_lowercase_word_is_refused(bad: str) -> None:
    """The name becomes a directory, a package, a hub and a project name."""
    with pytest.raises(ValueError, match="must match"):
        new_dist.skeleton(bad, "d", _TEMPLATE)


@pytest.mark.parametrize("bad", ["", "   ", 'has "quote"', "has \\ backslash", "two\nlines"])
def test_a_description_that_would_break_a_toml_string_is_refused(bad: str) -> None:
    """One non-empty line with no quote or backslash."""
    with pytest.raises(ValueError, match="description"):
        new_dist.skeleton("htmlstruct", bad, _TEMPLATE)


def test_a_template_missing_a_file_is_refused_by_name() -> None:
    """The refusal names what is missing."""
    partial = {k: v for k, v in _TEMPLATE.items() if k != "pyproject.toml"}
    with pytest.raises(ValueError, match=r"pyproject\.toml"):
        new_dist.skeleton("htmlstruct", "d", partial)


def test_module_edit_adds_both_hubs_and_both_use_repo_names_after_the_templates() -> None:
    """Copies of the template's blocks, placed after them, with the new name."""
    out = new_dist.module_edit(_MODULE, "htmlstruct")
    Having(out).contains('hub_name = "htmlstruct_deps"')
    Having(out).contains('requirements_lock = "//htmlstruct:requirements.txt"')
    Having(out).contains('uv_lock = "//htmlstruct:uv.lock"')
    Having(out).contains('"pathwalk_deps",\n    "htmlstruct_deps"')
    Having(out).contains('"pathwalk_dev",\n    "htmlstruct_dev"')
    That(out.count("scaffolded by mikemol-new-dist")).equals(1)


def test_module_edit_refuses_a_present_name_or_a_missing_anchor() -> None:
    """Never a second hub of the same name; never a guess at where an absent block goes."""
    once = new_dist.module_edit(_MODULE, "htmlstruct")
    with pytest.raises(ValueError, match="already declares"):
        new_dist.module_edit(once, "htmlstruct")
    with pytest.raises(ValueError, match="exactly one"):
        new_dist.module_edit("nothing here\n", "htmlstruct")


def test_module_edit_refuses_an_anchor_that_occurs_twice() -> None:
    """A repeated anchor is as ambiguous as an absent one: two places a block could go."""
    with pytest.raises(ValueError, match=r"found 2$"):
        new_dist.module_edit(_MODULE + _MODULE, "htmlstruct")


def test_install_edit_inserts_alphabetically_and_bumps_the_count() -> None:
    """The new entry sorts between fence and pathwalk, after the multi-line fence entry."""
    out = new_dist.install_edit(_INSTALL, "htmlstruct", "HTML read as structure.")
    Having(out).contains("There are 4 of them")
    lines = out.splitlines()
    new = lines.index(_NEW_ENTRY)
    That(lines[new - 1]).equals("  `mikemol-fence`.")
    needed(lines[new + 1].startswith("- `pathwalk`"))


def test_install_edit_appends_after_the_last_entry_when_the_name_sorts_last() -> None:
    """Before the paragraph that follows the list, not at the end of the file."""
    out = new_dist.install_edit(_INSTALL, "zzz", "Last.")
    holds(out.index("- `pathwalk`") < out.index("- `zzz`") < out.index("After the list."))


def test_install_edit_refuses_a_present_name_or_a_missing_count() -> None:
    """The count sentence is the anchor for the bump."""
    with pytest.raises(ValueError, match="already lists"):
        new_dist.install_edit(_INSTALL, "fence", "d")
    with pytest.raises(ValueError, match="There are N"):
        new_dist.install_edit("- `a` (`mikemol-a`): x\n", "b", "d")
