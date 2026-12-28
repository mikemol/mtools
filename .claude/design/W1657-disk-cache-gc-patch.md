# W1657: bound the disk cache by bazel's own GC

Draft for the operator (the draft-policy-grants ruling: a settings or shared-config change on routine
work is drafted for the operator to apply, not applied here). Written 2026-12-28.

## What is measured

`.bazelrc` line 123 sets `build --disk_cache=/var/tmp/bazel-disk/mtools`, on the zram at `/var/tmp`
(operator ruling 2026-09-26, kept off the md0 array). No GC bound is set on it.

Read on 2026-12-28:

| quantity | value |
|---|---|
| filesystem | `/dev/zram1`, 128G, 55G used, 74G available (43% used) |
| the cache, `du -sh /var/tmp/bazel-disk/mtools` | 810M |
| files in it | 192,973 |
| of those, accessed in the last 7 days (`find -atime -7`) | 192,973 (all of them) |

So today the cache is small against the space, and every file has been touched within a week: the
cache is in use, not a pile of dead entries, and nothing here argues for aggressive age pruning.

## The proposal

Set the two bounds bazel's own GC reads, in the shared `.bazelrc` beside line 123:

```
build --experimental_disk_cache_gc_max_size=8G
build --experimental_disk_cache_gc_max_age=30d
```

Reasoning, from the measurements and not from a formula:

- 8G is about ten times today's 810M and about 11% of the 74G that is free, so the bound is
  well clear of the working set and still far from the zram's capacity; a zram that is full
  fails builds for every repo on the host, which is the harm a bound prevents.
- 30d is longer than the 7 days in which every file was read, so no live entry is aged out, and it
  still removes a stale entry a month after its last use.

## What is not yet checked, and is the operator's call

- that the pinned bazel accepts these two flag names (they are the GC flags of recent bazel
  releases; read the pinned version's `bazel help build` before applying);
- whether 8G is right for the host's other bazel repos that share the zram, since each repo has its
  own disk cache directory under `/var/tmp/bazel-disk`;
- the application itself: a change to the shared `.bazelrc` is the operator's.

Next step on the card ends there: an `operator: act apply it` ask once the flag names are checked.
