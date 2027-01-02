# W3446: a pinned ruff and mypy environment for a snapshot that has no venv

Status: design note, nothing built. Read at main 18c76fdc2: `pycheck.analyze` (pycheck.py:189-212),
`project_root.venv_python_for` (project_root.py:120-137), `worktree_venv.main_tree_venv_python`
(worktree_venv.py:80-94). Card: mtools:W3446 (summit ask: pycheck renders a verdict in a snapshot from a
pinned tool environment the snapshot's lock selects). The ask goes to github (the host session).

## What happens today, read from source

`analyze(content, path)` finds the governing project root, then its interpreter:
`<root>/.venv/bin/python3` if it exists, else the MAIN tree's one for a linked worktree, else
`None`, and a `None` is the INERT refusal ("this hook is ARMED and cannot render a verdict ... uv sync"). A
snapshot (`/var/tmp/mikemol/gate/<repo>/tree`, snapshot.py:38) is neither: it is a copy of tracked files, so it
holds no `.venv` (untracked), and it is not a linked worktree. So an edit whose path is in a snapshot is
refused as inert, or (the summit ask) the verdict has to come from somewhere the snapshot's own lock selects.

## The decision: three candidates, one chosen

(a) A content-addressed environment built by `uv sync --frozen` and READ by the hook. CHOSEN.
(b) A bazel target over the snapshot supplying ruff and mypy. REJECTED for the edit hook: the hook runs per
    edit, must answer in seconds, and a bazel run needs a slot word and the one output base per repo; the gate
    already runs ruff and mypy as bazel targets, so nothing is missing at commit time, only at edit time.
(c) Point the hook at the live checkout's `.venv` for the same dist. REJECTED: that is the sibling-path read
    the fleet forbids, and it judges the snapshot by whatever the live venv holds, not by the snapshot's lock
    (the exact defect the summit ask names).

## Shape of (a)

1. KEY (host ruling 2027-01-02: drop the root path). `key = sha256(<root>/pyproject.toml bytes + <root>/uv.lock
   bytes)[:16]`: paths are metadata and identical content shares one key. The lock selects the tools and every
   typed dependency mypy imports (a tools-only environment cannot resolve a dist's third-party imports, so ruff
   and mypy alone would not be a verdict). The environment is synced with `--no-install-project`, so it holds the
   LOCKED DEPENDENCIES ONLY; mypy reads the dist's own source from the tree under check (MYPYPATH or the checked
   root), not from an editable install. That is W482's parity question (mypy runs from the atom and resolves
   sibling imports), which is now the first UNVERIFIED read below.
2. LOCATION. `/var/tmp/mikemol/pycheck-env/<key>/`, beside the snapshot namespace (same filesystem class, same
   operator ruling on the fixed temp path); created with `uv sync --frozen --project <root>` and
   `UV_PROJECT_ENVIRONMENT=<location>`, never `uv pip install` into an existing venv (memory: never hand `uv pip
   install` into a live venv).
3. THE HOOK IS A READER. A third resolver after the worktree one: `snapshot_env.python_for(root)` returns
   `<location>/bin/python3` when it EXISTS and a completion marker beside it does (the build writes the marker
   last, so a half-built environment reads as absent), else `None`, so a missing environment still says INERT with
   the command that builds it. The hook builds nothing (it must stay fast and must not start network).
4. THE BUILDER is a separate entry point: `mikemol-snapshot-env ROOT` builds the environment for a root once,
   offline when the uv cache is warm (`--offline`), and is called where a snapshot is made (the snapshot step
   already runs once per gate; the environment is built once per distinct key across repos and snapshots).
5. GROWTH IS BOUNDED BY THE BUILDER (host ruling: a new key per lock change, and nothing removing one, is the
   accumulation class behind the inode incidents). CHOSEN: the builder keeps ONLY THE CURRENT KEY PER DIST and
   removes the previous one. That removal is destructive, so it ships with: a DRY-RUN that prints the exact set
   it would remove (paths and sizes) and changes nothing; a REHEARSAL over a scratch directory (two keys, run,
   exactly the older one gone, the current one and a key of another dist untouched); and a refusal to remove
   anything not under the environment root, not named by a marker, or a key another dist still uses (keys are
   content-addressed, so two dists with one lock share a key; a key is removed only when NO dist's current key
   names it). The slot alternative (the environment lives on the slot and dies with it) is not available yet
   (no slot), so it is named as the later form, not the chosen one. Card the reaper/remover as its own entry.

## What this leaves unread (each is an item, not a claim)

- UNVERIFIED: that `uv sync --frozen --offline` completes from the existing uv cache for every dist (the cache
  holds wheels for the locks synced on this host; a lock never synced here needs the network). Instrument: run
  the builder against each dist's snapshot once and record exit and seconds; a dist that needs the network is a
  finding, not a skip.
- UNVERIFIED: that mypy, run from the checked tree with the dist source on MYPYPATH (or as the checked root)
  and the locked dependencies from a `--no-install-project` environment, resolves sibling imports as it does
  from the live venv (W482: mypy runs FROM the atom under its `mypy.ini`). Instrument: the same dist's verdict
  from the live venv and from the content-addressed one on one fixed edit must be equal; a dist whose verdict
  differs names what the editable install supplied that the tree does not.
- ORDER (host): both UNVERIFIED reads come BEFORE any code.
- NOT DECIDED: whether the builder belongs in hooks or in the gate prelude. It reads only a tree and writes under
  `/var/tmp/mikemol/`, so either; hooks is the lane that owns snapshot.py, so it goes there unless the host says
  otherwise.
- NOT A CLAIM: that the gate needs it. The gate's ruff and mypy targets already exist and are authoritative; this
  is the EDIT-TIME verdict in a snapshot only.

## The realizability reading (the four gates)

Constructible: uv sync of a frozen lock is a defined operation. Reachable: a snapshot's root has its own lock, so
the key exists with no venv. Observable: the marker and the interpreter path are files; the verdict carries the key
in its refusal text. Coverable: the UNVERIFIED items above are the uncovered part, each with its instrument.

## Next steps (cards, not chat)

1. Build `snapshot_env` (resolver, pure, tested over a temp tree with and without the marker) and the builder
   entry point; measure the first UNVERIFIED item over the dists that have a lock.
2. Wire the third resolver into `pycheck.analyze` after `main_tree_venv_python`, with the INERT text naming the
   builder command.
3. The reaper for old keys.
