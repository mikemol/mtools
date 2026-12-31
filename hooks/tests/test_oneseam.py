# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the one-seam finder: what is a site, who is exempt, what the baseline does."""

from __future__ import annotations

from mikemol.expect import Having, That

from mikemol.hooks import oneseam

RUNPROC = "hooks/src/mikemol/hooks/runproc.py"
PROC = "procrun/src/mikemol/procrun/proc.py"
OTHER = "fence/src/mikemol/fence/x.py"
IMPORTS = "import subprocess\n"


def test_an_import_and_a_from_import_of_subprocess_are_sites() -> None:
    """Both spellings of reaching subprocess are named, each by its own form."""
    That(oneseam.sites(IMPORTS)).equals(["import subprocess"])
    That(oneseam.sites("from subprocess import run, PIPE\n")).equals(["from subprocess import ..."])


def test_each_os_call_that_starts_a_program_is_a_site() -> None:
    """system, popen, the exec and spawn families and posix_spawn are the same act."""
    source = (
        "import os\n"
        "os.system('x')\nos.popen('x')\nos.execve('x', [], {})\n"
        "os.spawnl(0, 'x')\nos.posix_spawn('x', [], {})\n"
    )
    That(oneseam.sites(source)).equals(
        ["os.system", "os.popen", "os.execve", "os.spawnl", "os.posix_spawn"]
    )


def test_a_docstring_a_comment_and_other_os_calls_are_not_sites() -> None:
    """The walk reads nodes, not spellings: mentions, os.path and shutil.which stay clean."""
    source = (
        '"""Wraps subprocess and os.system for callers."""\n'
        "# import subprocess\n"
        "import os, shutil\n"
        "from os import path\nfrom json import loads\n"
        "os.path.join('a', 'b')\nos.environ.get('x')\nshutil.which('git')\n"
    )
    That(oneseam.sites(source)).equals([])


def test_source_that_does_not_parse_has_no_sites() -> None:
    """A file the parser refuses names nothing; the lint that reads it says the rest."""
    That(oneseam.sites("def (:\n")).equals([])


def test_the_two_seams_are_not_offenders_and_any_other_file_is() -> None:
    """The seam modules pass with their import; the same text elsewhere is named with its path."""
    files = {RUNPROC: IMPORTS, PROC: IMPORTS, OTHER: IMPORTS, "a/clean.py": "x = 1\n"}
    That(oneseam.offenders(files)).equals({OTHER: ["import subprocess"]})


def test_a_new_offender_is_a_finding_that_names_its_sites_and_the_way_out() -> None:
    """A file with a site and no baseline line is refused, saying which seam to use."""
    got = oneseam.findings({OTHER: "import os\nos.system('x')\n"}, frozenset())
    That(len(got)).equals(1)
    Having(got[0]).contains(OTHER)
    Having(got[0]).contains("os.system")
    Having(got[0]).contains("runproc or procrun")


def test_a_baselined_offender_passes_and_a_stale_baseline_line_is_refused() -> None:
    """The baseline admits what it names, and a name with no site left must be deleted."""
    files = {OTHER: IMPORTS, "a/clean.py": "x = 1\n"}
    That(oneseam.findings(files, frozenset({OTHER}))).equals([])
    got = oneseam.findings(files, frozenset({OTHER, "a/clean.py", RUNPROC}))
    That(len(got)).equals(2)
    Having(got[0]).contains("a/clean.py")
    Having(got[1]).contains(RUNPROC)
    Having(got[0]).contains("delete the line")


def test_a_baseline_reads_one_path_per_line_with_blanks_and_comments_free() -> None:
    """Comment lines, blank lines and surrounding spaces are not paths."""
    text = "# why\n\n  fence/a.py  \nhooks/b.py\n# fence/c.py\n"
    That(oneseam.baseline_paths(text)).equals(frozenset({"fence/a.py", "hooks/b.py"}))


def test_only_python_paths_are_picked_from_a_tree() -> None:
    """The population is the files ending in .py, in order."""
    got = oneseam.python_files(["a.py", "b.txt", "c/d.pyi", "e/f.py"])
    That(got).equals(["a.py", "e/f.py"])
