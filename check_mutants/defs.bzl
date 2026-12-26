# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""`mutants_sharded`: a distribution's mutation grid as N short targets and one name for all of them.

mtools:W971. ⚑ A TARGET THAT TIMES OUT UNDER LOAD IS SPLIT, NOT GIVEN MORE TIME OR AN `exclusive`
TAG (operator 2026-10-10). `pycodemod:mutants` took 565 s alone and timed out inside a full gate;
the grid's cost is proportional to its def-sites (about 0.6 to 0.75 s each, measured in W967), so N
shards of the runner's stable hash (`MUTATE_SHARD=i/N`, W970) are N targets of about 1/N the cost
that bazel schedules independently.

⚑ THE LABEL THE GATE RUNS KEEPS WORKING. The macro declares `<name>_0` .. `<name>_<N-1>` and a
`test_suite` called `<name>`, so `//pycodemod:mutants` still means "all of it". A `shards` of 1 is
the plain single target with no shard variable, byte for byte what the distribution had before.

⚑ NO SITE CAN BE IN NO SHARD: the runner assigns every site and every declared defect to exactly one
of N by hash, and this macro declares all N, so the union of the shards is the whole grid by
construction. Dropping a shard target from the suite is the only way to lose coverage, and the
suite lists them by the same loop that declares them.

Usage, in a distribution's BUILD.bazel, in place of its `sh_test(name = "mutants", ...)`:

    load("@mikemol_check_mutants//:defs.bzl", "mutants_sharded")
    mutants_sharded(name = "mutants", shards = 6, srcs = [...], args = [...], data = [...],
                    size = "medium", timeout = "long")
"""

def _excluding(env, exclude_in, shard):
    """Add MUTATE_EXCLUDE to one shard's env when that shard is named in `exclude_in`."""
    if shard in exclude_in:
        return dict(env, MUTATE_EXCLUDE = " ".join(exclude_in[shard]))
    return env

def mutants_sharded(name = "mutants", shards = 1, cpus = 0, cpu_budget = 0, exclude_in = {}, **kwargs):
    """Declare a distribution's mutation grid as `shards` targets and a suite named `name`.

    Args:
        name: the suite's name, and the stem of the shard targets (`<name>_<i>`).
        shards: how many shards; 1 declares the single plain target.
        cpus: when above 0, each shard reserves that many CPUs with bazel's `cpu:K` tag and its
            runner starts exactly that many suites (`MUTATE_JOBS=K`), so the scheduler's count of
            a shard is the width it really uses (mtools:W980). 0 leaves both unset.
        cpu_budget: when above 0, the CPU seconds one shard may use (`MUTATE_SHARD_CPU_S`); a shard
            over it is refused by the runner with its measured CPU, so the failure threshold is CPU
            and host load cannot fail a gate (W1772). 0 declares no budget.
        exclude_in: `{shard index: [cell labels]}`: the cells that shard does NOT run
            (`MUTATE_EXCLUDE`, W2816), set ONLY on the shards named, so the other shards' targets
            are byte-identical and stay cached. A label that is no cell of its shard is refused by
            the runner by name. SCAFFOLDING OF THE FLAT GRID: it retires with it (W2775).
        **kwargs: the arguments of the `sh_test` each shard is (srcs, args, data, size, timeout).
    """
    for held in exclude_in:
        if held < 0 or held >= shards:
            fail("mutants_sharded: exclude_in names shard %d, but there are %d shards" % (held, shards))
    if shards < 1:
        fail("mutants_sharded: shards must be at least 1, got %d" % shards)

    # ⚑ THE DISTRIBUTION'S RECORDED DEBT IS STAGED WITH EVERY SHARD (W2340, github-cb 2026-11-13): a
    # dist with a mutants-baseline.txt has the runner judge its ERRORED and SURVIVED cells against
    # it (a rise or a stale entry fails), and a dist without one is judged as before.
    kwargs["data"] = list(kwargs.get("data", [])) + native.glob(["mutants-baseline.txt"], allow_empty = True)
    own = dict(kwargs.pop("env", {}))
    for key in ("MUTATE_SHARD", "MUTATE_JOBS"):
        if key in own:
            fail("mutants_sharded: %s is set by the macro; do not pass it in env" % key)
    if cpus < 0:
        fail("mutants_sharded: cpus must not be negative, got %d" % cpus)
    reserve = own
    if cpus:
        kwargs["tags"] = list(kwargs.get("tags", [])) + ["cpu:%d" % cpus]
        reserve = dict(own, MUTATE_JOBS = str(cpus))
    if cpu_budget < 0:
        fail("mutants_sharded: cpu_budget must not be negative, got %d" % cpu_budget)
    if cpu_budget:
        reserve = dict(reserve, MUTATE_SHARD_CPU_S = str(cpu_budget))
        # ⚑ THE WALL TIMEOUT BECOMES A BACKSTOP THAT NEVER DECIDES (W1771, operator ruling 695f3e0a
        # line 87670 plus the standing rule: bound by CPU, never a timer): the verdict is the CPU
        # budget above, so a host at load 60 slows a shard and cannot fail it. `eternal` is the
        # longest bazel allows, there only so a shard that hangs without using CPU is still ended.
        kwargs["timeout"] = "eternal"
    if shards == 1:
        native.sh_test(name = name, env = _excluding(reserve, exclude_in, 0), **kwargs)
        return
    names = []
    for i in range(shards):
        shard = "%s_%d" % (name, i)
        native.sh_test(
            name = shard,
            env = _excluding(dict(reserve, MUTATE_SHARD = "%d/%d" % (i, shards)), exclude_in, i),
            **kwargs
        )
        names.append(shard)
    native.test_suite(name = name, tests = names)

def mutant_site(name, dist, site, data, tests = "", venv = ".venv_deps", size = "small", cpu_budget = 120, tags = ["manual"], baseline = "", declared = ""):
    """Declare ONE mutation cell as a test target (mtools:W1883, W1833).

    ⚑ EXHAUSTIVE, NOT FLAT: the operator ruled that flat sharding kills caching and that thousands of
    targets are fine in hierarchical build files. A site's target stages only what a change to it
    can move (`data`, generated by check_mutants/mutants_gen.py), so editing one module reruns that
    module's sites and every other site hits the cache. There is no shard count and no hash.

    Args:
        name: the target's name, the site's own part of its key, never an index.
        dist: the distribution's package, whose pyproject is the runner's config.
        site: the cell's key as the runner prints it (`MUTATE_SITE`).
        data: the labels it stages: its module, the cone of its tests, those tests.
        tests: the dist-relative test paths to run, space-separated (`MUTATE_TESTS`); blank runs
            the whole `tests` directory.
        venv: the dependencies-only venv (`MUTATE_VENV`), not `.venv`, which carries every source.
        size: bazel's test size.
        cpu_budget: the CPU seconds the site may use (`MUTATE_SHARD_CPU_S`); over it the runner
            refuses with its measured CPU. ⚑ THE WALL TIMEOUT IS A BACKSTOP THAT NEVER DECIDES
            (W1989, measured: 171 of 177 failures in a first run of 1,153 sites were `Test timed
            out` at `small`'s 60 s with 24 sites in parallel, waiting and not working; the
            standing rule is CPU, never a timer, as `mutants_sharded` already does, W1771).
            0 declares no budget and keeps the wall timeout.
        tags: bazel tags. ⚑ `manual` BY DEFAULT (W1989): a committed site is NOT part of `//...`
            until the dist retires its sharded `:mutants` targets, so committing the sites does not
            run 1,789 new tests in the next gate; a site is run by naming it, by a package pattern,
            or by the dist's own gate target. The dist drops `manual` in the commit that retires
            its shards.
        baseline: the dist-relative path of this module's slice of the dist's mutants-baseline.txt
            (`MUTATE_BASELINE`, W2811), generated from that file; blank judges against nothing, as
            a dist with no baseline does. The slice itself is among `data`.
        declared: the dist-relative path of this module's slice of the dist's mutants.regex
            (`MUTATE_DECLARED`, W4645), generated from that file, for a declared defect's cell;
            blank reads the dist's whole file, as before. The slice itself is among `data`, and the
            dist's own file is not, so editing another module's row leaves this cell cached.
    """
    env = {"MUTATE_SITE": site, "MUTATE_TESTS": tests, "MUTATE_VENV": venv}
    if baseline:
        env["MUTATE_BASELINE"] = baseline
    if declared:
        env["MUTATE_DECLARED"] = declared
    extra = {}
    if cpu_budget:
        env["MUTATE_SHARD_CPU_S"] = str(cpu_budget)
        extra["timeout"] = "eternal"
    native.sh_test(
        name = name,
        srcs = ["@mikemol_check_mutants//:mutate_check.sh"],
        args = [
            "$(location //%s:pyproject.toml)" % dist,
            "$(location @mikemol_check_mutants//:mutate_runner.py)",
        ],
        env = env,
        data = data + [
            "//%s:pyproject.toml" % dist,
            "//%s:%s" % (dist, venv),
            "//fence:fence",
            "//mutation:mutation",
            "@mikemol_check_mutants//:mutate_runner.py",
        ],
        size = size,
        tags = tags,
        **extra
    )
