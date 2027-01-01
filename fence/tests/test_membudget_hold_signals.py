# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for what `membudget hold` does with a signal it is sent alone (W5068, W3416).

⚑ THE HOLD IS RUN AS A PROCESS, NOT CALLED: a signal to the test's own process would reach pytest.
The command is a Python child that says one word when a signal reaches it: `lease-held` for a
SIGTERM, read from the ledger at that moment, `interrupted` for a SIGINT and `hung-up` for a
SIGHUP. Its first line is its own pid, printed after its handlers are in place, so the test sends
nothing before the command can answer. The bound on each read is silence, not a clock.
"""

from __future__ import annotations

import contextlib
import os
import signal
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from mikemol.expect import Having, That
from mikemol.procrun.proc import spawn_piped

from mikemol.fence import membudget_cli

if TYPE_CHECKING:
    from collections.abc import Sequence

_SRC = Path(membudget_cli.__file__).resolve().parents[2]
_SILENCE_S = 10.0
_TOTAL = "TOTAL_MB 1000\n"
_COMMAND = (
    "import os, signal, sys\n"
    "ledger = sys.argv[1]\n"
    "def held(_n, _f):\n"
    "    print('lease-held' if 'LEASE' in open(ledger).read() else 'lease-gone', flush=True)\n"
    "    sys.exit(0)\n"
    "def said(word):\n"
    "    def handler(_n, _f):\n"
    "        print(word, flush=True)\n"
    "        sys.exit(0)\n"
    "    return handler\n"
    "signal.signal(signal.SIGTERM, held)\n"
    "signal.signal(signal.SIGINT, said('interrupted'))\n"
    "signal.signal(signal.SIGHUP, said('hung-up'))\n"
    "print(os.getpid(), flush=True)\n"
    "signal.pause()\n"
)


def _signalled(tmp_path: Path, signums: Sequence[int]) -> tuple[str, int, str]:
    """Run a hold over the command, send the hold alone each signal in turn, and read the end.

    Returns:
        the word the command said, the hold's exit status and the ledger once the hold is gone.

    """
    ledger = tmp_path / "ledger"
    ledger.write_text(_TOTAL, encoding="utf-8")
    env = {**os.environ, "MEMBUDGET_FILE": str(ledger), "PYTHONPATH": str(_SRC)}
    env.pop("MEMBUDGET_PARENT", None)
    argv = [sys.executable, "-m", "mikemol.fence.membudget_cli", "hold", "10", "probe", "--"]
    argv += [sys.executable, "-c", _COMMAND, str(ledger)]
    with spawn_piped(argv, env=env, stderr="discard") as hold:
        command = int(hold.first_line(_SILENCE_S))
        try:
            for signum in signums:
                hold.send_signal(signum)
            said = hold.first_line(_SILENCE_S)
            code = hold.wait(_SILENCE_S)
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.kill(command, signal.SIGKILL)
    return said, code, ledger.read_text(encoding="utf-8")


def test_a_sigterm_to_the_hold_reaches_the_command_while_the_lease_is_held(tmp_path: Path) -> None:
    """The command gets the SIGTERM, the lease is still in the ledger then and gone after.

    ⚑ BEFORE THE FIX the hold died of the SIGTERM at once: the command was never told, and its
    lease stayed in the ledger until the next reap, so the read of the command's first word after
    the signal went quiet.
    """
    said, code, ledger = _signalled(tmp_path, [signal.SIGTERM])
    That(said).equals("lease-held")
    That(code).equals(0)
    Having(ledger).lacks("LEASE")


def test_a_sigint_and_a_sighup_to_the_hold_are_not_passed_on_and_do_not_end_it(
    tmp_path: Path,
) -> None:
    """The terminal sends both to the command itself, so the hold takes them and waits.

    The three signals go in order, SIGHUP, SIGINT, SIGTERM. A hold that passed all three on would
    have the command say `hung-up` first; one that died of the first would never tell it of the
    SIGTERM. Only the SIGTERM is passed on, so the command says `lease-held`.
    """
    said, code, ledger = _signalled(tmp_path, [signal.SIGHUP, signal.SIGINT, signal.SIGTERM])
    That(said).equals("lease-held")
    That(code).equals(0)
    Having(ledger).lacks("LEASE")
