<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright (c) 2026 Mike Mol -->

# mikemol-endpoints

Resolve a named endpoint to a URL through the host's own MIKEMOL_ENDPOINTS file

Also, `mikemol.endpoints.pinned`: name the pinned install of a fleet tool, `live/<tool>/bin/<executable>`,
from luthen's tools manifest (MIKEMOL_TOOLS_MANIFEST names its path). The caller names the tool and the
executable; a missing manifest, tool or executable is a refusal that says what was missing, and there is
no fallback.
