# W5102 (0e): the slot namespace probe, its readings, the bind list and what is still owed

Notes only, untracked (no load-bearing code here). The code is on a wip ref. Card: mtools:W5102.
Design: github:W566 in the host durable file, read through REV 17 (R8.8, R10.1, R10.4, R13.2, R16.3, R17).
Every line below is a reading taken 2027-01-02 on this host as the user who runs the lander, or it is
marked UNVERIFIED with the instrument that settles it.

## What the probe is (built, in the tree of the wip ref)

- `hooks/tests/instruments/slot_namespace_child.py`: a fresh single-threaded interpreter (unshare of a user
  namespace fails EINVAL in a process with a second thread, and pytest's runner has one: the faulthandler
  watchdog, seen in the W5117 census). It reads its ids, unshares CLONE_NEWUSER|CLONE_NEWNS, writes the
  id maps, mounts a tmpfs standing in for the slot, binds it over a gate path, prints its readings, then
  starts a program (posix_spawn of itself) that prints its own.
- `hooks/tests/test_slot_namespace.py`: four tests over it, warranted, BUILD data declared.
- The stand-in slot is a tmpfs made inside the namespace. The real slot is a root-made mount (luthen's unit);
  an unprivileged test cannot make one, so the witness is the device id the gate path shows, which changes
  exactly as it would, and the host-side emptiness after the run.

## Readings (UNVERIFIED items of REV 7 to REV 10, now read)

1. Unprivileged user namespaces are enabled for mikemol: user.max_user_namespaces 477032; the stock
   `unshare --user --map-root-user id` and `--map-user=1000 --map-group=1000 id` both work.
2. An unprivileged process may create a mount namespace inside its new user namespace, mount a tmpfs
   there, and BIND it over an existing directory on the host's storage: accepted. Inside, the gate path
   showed the slot's device (152 in the probe, 177 in a test run) and not the host's (64257).
3. THE UID MAP (R8.8). Identity map (uid 1000 to 1000, setgroups deny): ids unchanged; capabilities
   000001ffffffffff until a program is started and 0000000000000000 after it. The bind HOLDS for that
   program (same device, and the file the first process wrote is there). So the bind is made in the
   lander's own process before any exec, and everything it starts after sees it with no capability.
   Root map (0 to 1000): the started program is uid 0 with the same full capability set, and a file this
   user owns reads as owned by 0. The nested form R8.8 proposed is not needed for the bind; the choice of
   map is about what the lander's children can rely on (git ownership, ssh, systemd-run --user), which the
   identity map leaves alone. RECOMMENDATION: identity map.
   CONDITION FOUND AT THE FIRST BAZEL REFUSAL'S REPAIR: the capability drop is the exec rule for a process whose
   uid inside is NOT 0. Run inside an outer root-mapped namespace (the shape of a sandbox that fakes root) the
   identity map maps 0 to 0 and the started program KEEPS `000001ffffffffff`. The test now states the uid in its
   expectation, and the lander's launcher must not assume an empty capability set if it is ever started as uid 0.
4. THE TRAP, FOUND BY THE PROBE: the new namespace shows every id as the overflow id 65534 until its maps
   are written, so `os.getuid()` read AFTER the unshare gives 65534 and a map naming it is refused
   (EPERM on gid_map). The lander reads its ids BEFORE the unshare and passes them in.
5. Nothing reached the host: after each run the host-side gate and slot directories were empty (what the
   namespace wrote went to its own tmpfs). This is R10.1's test of the bind list, in miniature.
6. RED WHEN THE BIND IS ABSENT: with the bind line removed from a scratch copy of the child, all four tests
   fail: "equals failed ... actual: 64257 expected: 177" (the host's device where the slot's was wanted);
   restored, 4 passed. Hash of the restored child == the kept copy.

7. THE HOST'S OWED READING (ruling 2027-01-02: "unaffected" must be a reading), taken with the child's
   `--run` mode under the identity map, each exit recorded:
   - `git -C <fresh repo> fetch <local bare repo> refs/heads/main`: exit 0, the ref fetched (the bare
     repo holds one commit). A first attempt fetched `HEAD` from an EMPTY bare repo and exited 128
     ("couldn't find remote ref HEAD"); that is the empty repo's answer and not the namespace's, so it
     is not a reading, and is said here so it is not re-read as one.
   - `ssh -V`: exit 0, `OpenSSH_10.5p1, OpenSSL 3.6.4`. This proves the binary starts and its config
     parse does not refuse the ids; it does not exercise a connection (none was made).
   - `systemd-run --user --wait true`: exit 0, result success. CAUTION: the transient unit is forked
     by the user's systemd manager, OUTSIDE this namespace, so it does not see the bind; the reading
     is that the CALL works from inside (the manager accepts the caller by its real credentials), not
     that a unit runs under the bind. A lander that wants a unit under the bind enters the namespace
     inside the unit instead.
   - `id`: `uid=1000 gid=1000 groups=1000,65534(nobody)`. `setgroups deny` leaves the supplementary groups
     unmapped, shown as 65534 inside, while the kernel still checks the REAL credentials for every
     access, so a file readable through a supplementary group stays readable; only its displayed
     group name changes. A program that reads its own group list to decide something would see
     65534.
8. THE RUN MODE IS A TEST: `test_a_command_run_under_the_bind_returns_its_own_exit_and_sees_the_users_own_ids`
   runs a command under the bind and asserts its exit comes back unchanged (7) and that it saw this
   user's uid.

## The bind list the lander needs (read from source at main 18c76fdc2)

R10.1 says the exact list is a TEST of 0e and is read from the lander and pre-commit source. What the source
names today, each with its place:
1. The snapshot tree `<namespace>/<repo>/tree`, with `DEFAULT_NAMESPACE = /var/tmp/mikemol/gate`
   (hooks snapshot.py:38; commitprogress.gate_roots returns `<namespace>/<repo>`). R8.7: bind
   `<repo>/tree` only; snapshot's `.lock` and `.tree` stamp stay on the host path so its one writer lock
   holds across views. NOT RE-READ here: snapshot.py's lock and stamp lines.
2. The staged workspace directory `$TMPDIR/mtools-staged` (.githooks/pre-commit:534; gate_roots' second
   root), as that one subdirectory, so TMPDIR and REFUSALS.tsv stay on the host (R8.3).
3. The gate-derived output bases, at `--output_user_root=/var/lib/luthen/ephemeral/bazel` (home `.bazelrc`
   line 63, which wins over the repo's line 122 of /var/tmp/bazel-mikemol: .bazelrc:105-111). Bazel names a
   base by a hash of its workspace path, so the directory to bind is a function of items 1 and 2's paths.
   UNVERIFIED: the hash rule and whether `bazel info output_base` from inside the namespace names the same
   directory as outside it. Instrument: the probe run under bazel, which needs a host slot word.
4. The sandbox base `/var/lib/luthen/ephemeral/bazel/sandbox` (home `.bazelrc` line 38), shared with
   sessions today. With `--noreuse_sandbox_directories` (lines 46, 51) no stash persists.
The test of the list, per R10.1: a gate run writes nothing under those paths on the host storage while the
binds are in place. That is test 2's shape at scale and needs a real run (owed, slot word).

## Host rulings on this design (2027-01-02, from the packet at refs/wip/w5102-a)

- The identity map is the design; the root map is refused (a program as uid 0 with full capabilities
  is the wrong default even inside a user namespace).
- The hooks probe (the warranted tests and the child instrument) is cut as its own stack, with its fall,
  first. The bind-list test at scale and "bazel's linux-sandbox inside this namespace" are each ONE bazel
  build in the namespace under its own slot word, after the probe lands; the output-base hash rule is
  read then too.
- Requests A and B (the request table, its conformance test, R16.3's wait) wait on luthen's export of the
  schema as data in 3b's recut (luthen-observability:W5018 holds the gate).
- This note is committed in the stack, not left in the working tree.

## systemd-run inventory (host 2027-01-02: a PRECONDITION of the launcher, item C)

WHY IT MATTERS, read at the probe: `systemd-run --user` without `--scope` makes a service unit that the user
manager forks, OUTSIDE the lander's namespace, so it sees the host's paths and not the slot's binds;
`--scope` execs in the caller and stays inside. Read 2027-01-02 at source (git objects for the three peer
repos at HEAD, the pinned installs for nemik; nothing read from a working tree but mtools' own at main
18c76fdc2):

1. mtools, every tracked file: NO launch of `systemd-run`. Mentions are prose (waldo plancli advice, findings
   notes, an archived inbox letter) and one TEST STUB (fence/tests/test_membudget_cli.py: a stub named
   systemd-run under tmp_path, for the retired bash client). The one systemd wrapper in the gate's lane is
   `systemd-cat` in hooks vlogdetach.py: it execs the child under the journal cat IN THE CALLER, so it stays
   inside the namespace; it writes no gate scratch.
2. fence (`mikemol-membudget`): no systemd-run. It reads and writes cgroup files directly (fence/cgroup.py).
   UNVERIFIED and OWED: whether a cgroup write by a process in the user namespace (identity map, so the files'
   owner is still this uid) is accepted. Instrument: the child's `--run` mode around one membudget call, exit
   and the ledger line; no bazel needed.
3. The admission wrapper (hooks bazel_admit): no systemd-run; it replaces itself with the real client by
   `runproc.exec_replace`, so the bazel client is a child of the namespace's process and inherits the binds.
4. nemik's pinned install: NO `systemd-run` in any `.py` under the install's lib, and none in its bin scripts
   (grep over both, no match). `own_server` is not defined in the pinned lib either (grep, no match); where
   nemik's own gate ends its old server is therefore NOT read here: UNVERIFIED, owed from nemik's git objects
   (nemik is the peer that knows), and it is the item that decides R16.3.
5. luthen-observability, at HEAD: `checks/drum_rehearse.py` starts a UNIT (`systemd-run --user --wait --pipe
   --collect --quiet -p LimitCPU=.. -p LimitCORE=0 --working-directory=<CRATE> --setenv=CARGO_TARGET_DIR=<temp>/
   drum-rehearse-<test>-target ... cargo test`). It is NOT named in that repo's BUILD.bazel, checks/BUILD.bazel
   or .githooks, so it is a manual rehearsal, outside the gate's path as read; if it were ever gated, its work
   reads the crate and writes a cargo target under the caller's temp, outside the unit's view of the binds (the
   crate's own path would read as the host's). `checks/guest_probe_plan.py` names `systemd-run` as a RUNNER
   inside a VM guest, not on the host. `vendor/drum/tests/survivor.rs` and `daemon.rs` run systemd-run from a
   cargo test started by hand (their headers say so).
6. skills: no systemd-run.
7. Reviewers: Claude Code subagents are started by the harness, not by the lander, so they are never inside the
   lander's namespace. One consequence to say out loud: a reviewer that reads the gate's snapshot path while a
   gated run is in flight reads the HOST's path (stale or empty), not the slot's. Reviews read git objects
   (the review-ref practice), so no current review path does that; noted so no one starts.
8. An archived 2026-10-08 audit letter says bazel and agents spawn transient units. Not re-found in any source
   read above; UNVERIFIED as a claim about bazel itself (the client and server spawn none by their flags in
   the rcs read). Instrument: list the transient units a gated bazel run creates (the user manager's unit list
   before and after), at the first bazel run under a slot word.

RESULT: no unit-starting systemd-run sits in the gate's path in the repos read, so the rule the launcher
needs is short: a unit whose work writes gate scratch must enter the namespace itself or take the binds as
properties; today there is none to move. The two owed reads are item 2 (membudget's cgroup write) and item 4
(own_server at nemik's git objects), and a unit list around the first bazel run.

## Owed, in the host's order (W5102 card: probe, then R16.3)

A. THE REQUEST CONTRACT (host ruling 2027-01-02): one module table is the writer's side (closed keys epoch
   and ended; epoch = ready epoch + 1; the reason vocabulary and exits), and a CONFORMANCE TEST reads
   luthen's slot_reset request keys and epoch rule at a PINNED luthen sha as a declared input by git
   object, never a sibling checkout path, and fails on any difference. Source today: checks/slot_reset.py
   at refs/wip/W5005-3b a7e890a8, unlanded, under cold review; the wip ref cites it as unlanded and does not
   gate before 3b lands. Cheapest form (host asks luthen in 3b's recut): luthen exports the schema as data,
   a small JSON beside slot_reset.py, that both sides test against. I have not built the table: it waits
   on that export, so I do not write a second copy that could drift. Testimony saved in
   the scratchpad (W5102-slot-reset-schema.md).
B. R16.3's SLOT-READY WAIT: a gate that ends the slot's server waits for slot-ready before writing the
   slot. Reads /run/luthen/slot/NAME/ready.json (state, epoch, reason). Not built; it depends on A's schema.
C. THE NAMESPACE LAUNCHER for the lander (not the probe): enter the namespaces with identity ids read
   before the unshare, bind the list above, then start the gate. Not built: the probe is its witness.
D. RK-C (handover between repos when a slot's server never idles) and the cgroup question (does a repo's
   successive gates share a cgroup; nemik's own_server) are design items on this card, UNREAD.
E. The output-base lock across the slot and host copies of a path, with a session and a gate at once: a
   bazel run; slot word required.
F. FACT from the design for the idle probe: mtools sets no startup --max_idle_secs (bazel's 10800 s unless
   the 24 to 31 minute idle caller reaches the server); nemik and skills set 600.

## What is not claimed

- That the bind works over the REAL slot (a root-made loop or zram mount): this reading used a tmpfs made
  inside the namespace. The bind of an existing host directory is the same call; the difference is which
  filesystem it shows. Instrument: the first real slot, luthen 0b.
- That bazel's linux-sandbox works as a process inside this namespace (nested user namespaces, its own mount
  set up): UNVERIFIED; instrument: one bazel build in it, slot word.
