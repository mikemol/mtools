# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `gen_warrants --write`: the bib and the rubric updated together, or neither."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds

from mikemol.hooks import gen_warrants

pytestmark = pytest.mark.stages("//:count_test_functions.py")

# ⚑ `--prune` IS CHECKED AGAINST THE ROOT'S PAIRING CHECK (W840), so a temp repository that prunes
# needs the real script beside its distributions, exactly as the repository root carries it.
CHECKER = Path(__file__).parent.parent.parent / "count_test_functions.py"


def _with_checker(root: Path) -> None:
    """Put the independent pairing check at a temp repository's root."""
    shutil.copy(CHECKER, root / CHECKER.name)


TEST_MODULE = '''"""A module."""


def test_it_does_a_thing() -> None:
    """It does a thing."""
'''
BRACE_MODULE = '''"""A module."""


def test_it_has_a_brace() -> None:
    """It names {a brace}."""
'''
TSV = "# rubric\nold\tThe Old Section\n"
JSONL = '{"key": "old", "title": "The Old Section"}\n'
REFUSED = 2


def _dist(root: Path, rubric: str | None, module: str = TEST_MODULE) -> Path:
    """Make a distribution `d` with one test module, an empty bib and an optional rubric.

    Returns:
        the distribution directory.

    """
    _with_checker(root)
    base = root / "d"
    (base / "tests").mkdir(parents=True)
    (base / "tests" / "test_m.py").write_text(module, encoding="utf-8")
    (base / "warrants.bib").write_text("", encoding="utf-8")
    if rubric is not None:
        name = "rubric.jsonl" if rubric.startswith("{") else "rubric.tsv"
        (base / name).write_text(rubric, encoding="utf-8")
    return base


def _read(base: Path, name: str) -> str:
    """Read one of the distribution's files.

    Returns:
        its text.

    """
    return (base / name).read_text(encoding="utf-8")


def _run(root: Path, *args: str) -> int:
    """Run the generator over `root` for the distribution `d`, module `m`.

    Returns:
        its exit code.

    """
    return gen_warrants.main(["--root", str(root), *args])


def test_write_appends_the_warrants_and_a_tab_separated_row_for_a_new_section(
    tmp_path: Path,
) -> None:
    """A new section gets a `key<TAB>title` row after the old rows, which are untouched."""
    base = _dist(tmp_path, TSV)
    That(_run(tmp_path, "--write", "--title", "fresh=A Fresh Section", "d", "m=fresh")).equals(0)
    Having(_read(base, "warrants.bib")).contains("section = {fresh}")
    That(_read(base, "rubric.tsv")).equals(TSV + "fresh\tA Fresh Section\n")


def test_write_adds_a_json_object_row_to_a_jsonl_rubric(tmp_path: Path) -> None:
    """The row is written in the rubric's own format, with named fields."""
    base = _dist(tmp_path, JSONL)
    That(_run(tmp_path, "--write", "--title", "fresh=A Fresh Section", "d", "m=fresh")).equals(0)
    rows = _read(base, "rubric.jsonl").splitlines()
    That(rows).equals([JSONL.strip(), '{"key": "fresh", "title": "A Fresh Section"}'])


def test_a_new_section_with_no_title_refuses_before_writing_anything(tmp_path: Path) -> None:
    """Exit 2, and neither the bib nor the rubric has changed: no half-update exists."""
    base = _dist(tmp_path, TSV)
    That(_run(tmp_path, "--write", "d", "m=fresh")).equals(REFUSED)
    holds(not _read(base, "warrants.bib"))
    That(_read(base, "rubric.tsv")).equals(TSV)


def test_a_known_section_adds_no_row_and_needs_no_title(tmp_path: Path) -> None:
    """An existing key is left as it is; only the warrants are appended."""
    base = _dist(tmp_path, TSV)
    That(_run(tmp_path, "--write", "d", "m=old")).equals(0)
    Having(_read(base, "warrants.bib")).contains("section = {old}")
    That(_read(base, "rubric.tsv")).equals(TSV)


def test_a_brace_in_a_docstring_refuses_and_writes_nothing(tmp_path: Path) -> None:
    """The could-not-transcribe code, with the rubric untouched too."""
    base = _dist(tmp_path, TSV, BRACE_MODULE)
    code = _run(tmp_path, "--write", "--title", "fresh=A Fresh Section", "d", "m=fresh")
    That(code).equals(REFUSED)
    holds(not _read(base, "warrants.bib"))
    That(_read(base, "rubric.tsv")).equals(TSV)


def test_the_stream_form_never_touches_the_rubric_nor_asks_for_a_title(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without --write the entries go to stdout as before, whatever the section is."""
    base = _dist(tmp_path, TSV)
    That(_run(tmp_path, "d", "m=fresh")).equals(0)
    Having(capsys.readouterr().out).contains("section = {fresh}")
    That(_read(base, "rubric.tsv")).equals(TSV)


def test_a_title_with_a_tab_is_refused_since_a_tsv_row_cannot_carry_it(tmp_path: Path) -> None:
    """The very character that broke the rubric twice cannot be smuggled into a heading."""
    base = _dist(tmp_path, TSV)
    That(_run(tmp_path, "--write", "--title", "fresh=bad\ttitle", "d", "m=fresh")).equals(REFUSED)
    That(_read(base, "rubric.tsv")).equals(TSV)


def test_an_unterminated_last_row_is_ended_before_the_new_one_is_appended(tmp_path: Path) -> None:
    """A rubric whose last line has no newline does not fuse with the row appended after it."""
    base = _dist(tmp_path, "old\tThe Old Section")
    That(_run(tmp_path, "--write", "--title", "fresh=A Fresh Section", "d", "m=fresh")).equals(0)
    That(_read(base, "rubric.tsv")).equals("old\tThe Old Section\nfresh\tA Fresh Section\n")


def test_a_distribution_with_no_rubric_gets_its_warrants_and_no_new_file(tmp_path: Path) -> None:
    """Nothing is invented: no rubric file means no rubric row and no rubric created."""
    base = _dist(tmp_path, None)
    That(_run(tmp_path, "--write", "d", "m=fresh")).equals(0)
    Having(_read(base, "warrants.bib")).contains("section = {fresh}")
    That(gen_warrants.rubric_file(base)).is_same(None)


def test_rubric_keys_reads_both_formats_and_skips_comments(tmp_path: Path) -> None:
    """Keys come from the first tab field or the `key` member; comments and blanks name none."""
    tsv = tmp_path / "rubric.tsv"
    tsv.write_text("# c\n\nalpha\tA\nbeta\tB\n", encoding="utf-8")
    jsonl = tmp_path / "rubric.jsonl"
    jsonl.write_text('{"key": "gamma", "title": "G"}\n\n{"key": "delta", "title": "D"}\n')
    That(gen_warrants.rubric_keys(tsv)).equals({"alpha", "beta"})
    That(gen_warrants.rubric_keys(jsonl)).equals({"gamma", "delta"})


def _warrant(key: str, test_file: str, function: str) -> str:
    """Render a warrant entry as the generator writes one.

    Returns:
        the entry text.

    """
    check = f"cmd:.venv/bin/python3 -m pytest {test_file} -k {function}"
    return f"@misc{{{key},\n  section = {{old}},\n  claim  = {{c}},\n  check  = {{{check}}},\n}}\n"


def _bib_with_stale_entries(base: Path) -> tuple[str, str, str]:
    """Fill the bib with one live entry, one for a removed test, one for a removed module.

    Returns:
        the three entries, in that order.

    """
    live = _warrant("d-m-live", "tests/test_m.py", "test_it_does_a_thing")
    gone = _warrant("d-m-gone", "tests/test_m.py", "test_renamed_away")
    nomod = _warrant("d-x-orphan", "tests/test_removed.py", "test_whatever")
    (base / "warrants.bib").write_text(f"{live}\n{gone}\n{nomod}", encoding="utf-8")
    return live, gone, nomod


def test_prune_drops_a_warrant_whose_test_or_module_is_gone_and_keeps_the_rest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A renamed test and a deleted module leave claims about nothing; those go, live ones stay."""
    base = _dist(tmp_path, TSV)
    live, gone, nomod = _bib_with_stale_entries(base)
    That(_run(tmp_path, "--write", "--prune", "d", "m=old")).equals(0)
    bib = _read(base, "warrants.bib")
    Having(bib).contains(live)
    Having(bib).lacks(gone)
    Having(bib).lacks(nomod)
    Having(capsys.readouterr().err).contains("2 stale dropped")


def test_an_entry_with_no_check_is_kept_since_it_cannot_be_shown_stale(tmp_path: Path) -> None:
    """What cannot be proved stale is not removed."""
    base = _dist(tmp_path, TSV)
    bare = "@misc{d-m-bare,\n  section = {old},\n  claim  = {c},\n}\n"
    (base / "warrants.bib").write_text(bare, encoding="utf-8")
    That(_run(tmp_path, "--write", "--prune", "d", "m=old")).equals(0)
    Having(_read(base, "warrants.bib")).contains(bare)


def test_prune_does_nothing_without_write_or_when_nothing_is_stale(tmp_path: Path) -> None:
    """The stream form never edits the bib, and a clean bib is left byte for byte."""
    base = _dist(tmp_path, TSV)
    live, gone, nomod = _bib_with_stale_entries(base)
    before = _read(base, "warrants.bib")
    That(_run(tmp_path, "--prune", "d", "m=old")).equals(0)
    That(_read(base, "warrants.bib")).equals(before)
    Having(before).contains(gone)
    Having(before).contains(nomod)
    (base / "warrants.bib").write_text(live, encoding="utf-8")
    That(_run(tmp_path, "--write", "--prune", "d", "m=old")).equals(0)
    That(_read(base, "warrants.bib")).equals(live)


def test_prune_keeps_a_warrant_for_a_test_defined_as_a_class_method(tmp_path: Path) -> None:
    """A class-based suite defines tests as methods: they are live and a prune keeps them."""
    base = _dist(tmp_path, TSV)
    (base / "tests" / "test_k.py").write_text(
        "class TestK:\n    def test_a_method(self) -> None:\n        pass\n", encoding="utf-8"
    )
    method = _warrant("d-k-a-method", "tests/test_k.py", "test_a_method")
    gone = _warrant("d-k-gone", "tests/test_k.py", "test_not_a_method")
    text, dropped = gen_warrants.prune(base, f"{method}\n{gone}")
    That(dropped).equals(1)
    That(text).equals(method)


def test_prune_counts_what_it_dropped_and_the_pruned_text_is_exact(tmp_path: Path) -> None:
    """prune() returns the text without the stale entries, and how many it removed."""
    base = _dist(tmp_path, TSV)
    live, gone, nomod = _bib_with_stale_entries(base)
    text, dropped = gen_warrants.prune(base, f"{live}\n{gone}\n{nomod}")
    That(dropped).equals(len([gone, nomod]))
    That(text).equals(live)
