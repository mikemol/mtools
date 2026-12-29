# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Is the Build Event Protocol sink accepting a connection? The launcher; the code is gatecheck's.

    python3 bep_probe.py              # ask the directory, then connect
    python3 bep_probe.py HOST:PORT    # connect to a stated address (a control, or a peer's claim)

⚑ IN THE TREE, NOT THE SCRATCHPAD (its predecessor `await_bep.py` was erased by a directory move on
2026-09-19), AND THE WORK IS `mikemol.gatecheck.bepprobe` (W4841): this names the repository's own
source roots by this file's own path, never a sibling checkout and never a PATH lookup, and runs
that module. No process is started here, so the root keeps no subprocess exemption for it.
"""

import runpy
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE / "gatecheck/src"), str(_HERE / "procrun/src")]
runpy.run_module("mikemol.gatecheck.bepprobe", run_name="__main__", alter_sys=True)
