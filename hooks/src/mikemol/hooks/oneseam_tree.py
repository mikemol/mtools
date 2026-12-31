# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Judge the one-seam baseline against the sources the gate stages (W5009, W4661).

The lander's lint (`stackseam`, W4895) judges a stack's tip before a gate slot is taken, but the
lander that runs is the PINNED one, which carries no seam lint until a repin. This is the
gate-level form of the same two refusals, run by `//:one_seam` over the files bazel stages: a file
outside the seams that executes a program and is not in `.claude/one-seam-baseline.txt` is a NEW
site, and a baseline line whose file has no site left is STALE, so the baseline can only fall
whichever lander ran. The judgment is `oneseam.findings`, the lint's own, with no second copy.

⚑ THE POPULATION IS WHAT BAZEL CAN NAME, AND THE TEST SAYS SO. Every distribution's `:py_sources`
(its `src` and `tests` python, the files the ruff checks already read), the root scripts and the
atoms' scripts are the inputs, named by the BUILD, never walked here. Python outside them is not
seen by this test; the lander lint reads the whole tree and covers it once the pin carries it.

⚑ A POPULATION THAT CANNOT SEE ITSELF IS REFUSED, NOT PASSED. An empty population, a population
missing a seam (the two files the finder exempts, so a population that holds neither read the wrong
tree), and a baseline line naming a file the population does not hold are each named: the last is
not called stale, since the file may exist outside what this test reads.

⚑ AN ATOM'S FILE IS NAMED BY ITS REPOSITORY PATH. Bazel stages `@mikemol_<atom>//:<file>` under
`external/`, and the baseline names `<atom>/<file>`; the BUILD passes each pair as `--atom=<staged
path>=<repository path>` and the staged path is re-keyed before the judgment.

CONSUMED BY: the root `//:one_seam` py_test, whose args are `--baseline=<path>`, the `--atom=`
pairs, then the staged python files.
"""

import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from mikemol.hooks import oneseam

BASELINE_FLAG = "--baseline="
ATOM_FLAG = "--atom="
_PAIR = "="


def parse(argv: Sequence[str]) -> tuple[str, dict[str, str], list[str]]:
    """Split the arguments into the baseline path, the atom pairs and the staged files.

    Returns:
        the baseline path (empty when none was given), staged path to repository path for each
        atom file, and every other argument in the order given.

    """
    baseline = ""
    atoms: dict[str, str] = {}
    files: list[str] = []
    for arg in argv:
        if arg.startswith(BASELINE_FLAG):
            baseline = arg.removeprefix(BASELINE_FLAG)
        elif arg.startswith(ATOM_FLAG):
            staged, _separator, repository = arg.removeprefix(ATOM_FLAG).partition(_PAIR)
            atoms[staged] = repository
        else:
            files.append(arg)
    return baseline, atoms, files


def repository_paths(files: Sequence[str], atoms: Mapping[str, str]) -> dict[str, str]:
    """Key each staged file by the path the baseline would name.

    Returns:
        repository path to staged path; an atom's file by its pair, any other file as it is.

    """
    return {atoms.get(staged, staged): staged for staged in files}


def problems(baseline_text: str, sources: Mapping[str, str]) -> list[str]:
    """Judge the staged sources against the baseline.

    Returns:
        one line per fault of the population, then the finder's own findings over the baseline
        paths the population holds; empty when the tree and the baseline agree.

    """
    if not sources:
        return ["the population is empty: no python file was staged to judge"]
    baseline = oneseam.baseline_paths(baseline_text)
    seams = [
        f"{seam}: a seam is not in the population, so it did not read the repository's tree"
        for seam in sorted(oneseam.SEAMS - sources.keys())
    ]
    unseen = [
        f"{path}: in the one-seam baseline but not in the population this test reads"
        for path in sorted(baseline - sources.keys())
    ]
    return [*seams, *unseen, *oneseam.findings(sources, baseline & sources.keys())]


def main(argv: Sequence[str]) -> int:
    """Read the staged files and the baseline, print each problem, and judge.

    Returns:
        0 when the tree and the baseline agree, 1 with a line per problem otherwise.

    """
    baseline, atoms, files = parse(argv)
    staged = repository_paths(files, atoms)
    text = Path(baseline).read_text(encoding="utf-8") if baseline else ""
    sources = {
        repository: Path(path).read_text(encoding="utf-8", errors="replace")
        for repository, path in staged.items()
    }
    found = problems(text, sources)
    sys.stdout.write("".join(f"{line}\n" for line in found))
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
