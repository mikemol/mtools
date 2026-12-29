# W4887: a pre-commit mode that runs every check before the suite against a tree, and stops

Design note, 2026-12-28. Not code. Answers the host's question: how does the prebuild get its venvs.

## Why

E was refused three times, each by a check that is cheap and ran before the suite: the exit table
(corpus), the types check, the warrant pairing. Each was runnable before the slot and each was
missed because a person chose the list of checks to run. The run before the slot has to BE the
gate's cheap phase, not a list that copies it.

## What the cheap phase is (read from `.githooks/pre-commit`, lines 548 to 915)

Before it, the lander runs three lints on the tip (`commit_kata.stack_seams`): mutants
(`stackmutants.real_lint`), types (`stacktypes.real_types`) and graph (`stackgraph.real_graph`).

Inside the hook, in order:

1. `prebuild`: `bazel build //ratchet:ratchet_cli` and every `//<dist>:.venv`, from the staged tree.
2. per dist: no tracked test differs from the index; the dist's siblings' sources are read from the
   snapshot; the build venv's python3 exists; `pytest: every case passes`.
3. the warrant pairing over the population: every dist with a pyproject, the root, and every atom
   with a MODULE.bazel (46 members at c0c4779d5), by `count_test_functions.py --pairing`.
4. the staged queue loses no finished card or evidence HEAD had (`--regressions`).
5. `hooks/sites follow the graph (mutants_gen --check)`.
6. then `REFUSED before the suite` if any failed, else the suite (`bazel_test`).

## The mode (first entry, read from the code and tested, not guessed)

`MIKEMOL_PRECOMMIT_CHEAP_ONLY=1 mikemol-commit ... --stack S --freeze-ref R`. The variable rides the
submission: the process that waits for the claim is replaced by the one that holds it with its
environment kept (commit_kata re-execs itself under the claim), and `gateenv.KEEP` is the list of
`MIKEMOL_*` names the gate's scrub lets through to the hook (W1448), so the entry adds the name to it.
The hook stops after step 5 with `if cheap_only_requested; then exit 1; fi`: EXIT 1, never 0, because a
zero would let git make the commit and the lander push it. The commit is refused on purpose with the
line `CHEAP PHASE CLEAN - every check before the suite passed ... nothing is committed`, which no
failing check prints, so a reader can tell a clean cheap phase from a red one by the line, as the gate
tells them by `REFUSED before the suite`. It takes a stack file and freeze ref exactly as a submit
does, so the tree it judges is the tree the lander would build.

The stop is recorded, but not as a refusal: every `exit 1` in the hook must leave a record
(test_bar_fires counts them), yet a refusal row would raise every count of refusals for a run where
nothing failed. It calls `record_requested_stop`, which writes to REQUESTED_STOPS.tsv beside
REFUSALS.tsv; the census names both recorders. stale_refusal reads git, not the record. Open: the
lander still turns any non-zero hook exit into a REFUSED verdict line and span; naming a requested
stop there is a separate lander change.

Tested: the function is sliced out of the hook (the way test_precommit_build_failure slices
build_failure_cause) and run under bash with the variable set, empty and absent, and the hook's own
call is asserted verbatim, so a changed call fails first. Five defects planted by hand in the hook, as
the real mutant runner reaches only Python, each failed exactly one test: the function always
requesting a stop, the call exiting 0, the function reading a different variable name, the stop recorded as a refusal, and its row written into REFUSALS.tsv.

The population is derived inside the hook by its own two globs. No caller passes a list.

## Where the prebuild gets its venvs

Two tiers, and the mode says which it ran.

Tier 0, no bazel, runnable at any time and by any session: the lander's three lints, step 3,
step 4, step 5. These are most of what refused E. They need only the tip's tree.

Tier 1, needs bazel: step 1 and step 2 (the venvs and the per-dist pytest). The venvs are
EDITABLE installs naming `$root/$dist/src`, and a stale one is the measured failure of W179
(`No module named 'mikemol.pathsforward.tags'`), so reusing whatever is in `bazel-bin` is wrong.
Tier 1 therefore runs the prebuild exactly as the gate does, on the gate's own output base and
staged path, which is a bazel client and so needs the host's slot word. It is a cache hit when the
dist's inputs did not change, so it is short, but it is not free of the slot.

So the first entry builds the part that exists only inside the hook: the stop after step 5, which is
tier 1 and takes the host's slot word because the prebuild is its first act. Tier 0 (the lander's lints,
pairing over the gate's own globs, the queue regression check, sites) is a separate card: it has no
home in the hook today (the lander's lints run in the lander, the rest in the hook after the prebuild)
and a second implementation of the population would be a copy of the hook's globs, the failure this
note starts from. Until it exists, the by-hand list run in an extract is the tier-0 stand-in, as the
host ruled, and the stop mode is the check that the stand-in missed nothing.

## Open

- whether the lander for nemik and luthen (their own hooks) takes the same switch: each repo's
  pre-commit would need the stop point; mtools first.
- W4879's list becomes what this mode prints, and W4876's `--plan` prints it without running.
- the types check in `real_types` builds a fresh uv environment per dist from the lock, offline:
  tier 0 includes it and so needs uv and the lock's wheels, which is the one tier-0 member that is
  not a pure function of the tree.
