# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The one place importdag starts a child process (W3493).

Four modules ask a child a question: `trackednames` (git), `costcli` (the metrics store),
`dagnames` (a child interpreter) and `closure_census` (the closure tool). Each used to carry the
same two lint exemptions for it. The debt is isolated here instead, behind one function, so a
caller never imports `subprocess` and the counted exemptions live on this module alone.

⚑ NO MORE POWER THAN THE FOUR HAD: the argv is a list and never a shell string, the child's output
is captured as text, a non-zero exit is the caller's to read (`check=False`), and `cwd`, `env` and
`timeout` are passed through exactly as given (none by default, as `subprocess.run` has them).
A caller that wants the child's failure to start (`OSError`) or to time out (`TimedOut`) catches it.

⚑ THE END STATE IS `mikemol.procrun` AS A RUNTIME DEPENDENCY, which deletes this module's two
exemptions; it needs paperkit's repin of importdag first (paperkit/pyproject.toml:374), so it is a
separate card (W3495).

CONSUMED BY: `trackednames.of`, `costcli.run_query`, `dagnames.unresolvable`,
`closure_census.declared`.
"""

import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

TimedOut = subprocess.TimeoutExpired


def capture(
    argv: Sequence[str],
    *,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command with its output captured as text, and leave its exit status to the caller.

    Returns:
        the finished process: its `returncode`, `stdout` and `stderr`.

    """
    return subprocess.run(
        list(argv),
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
