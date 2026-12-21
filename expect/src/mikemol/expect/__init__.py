# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Explicit-raise assertion helpers for tests: `That(a).equals(b)` where a test wrote `assert`.

See `mikemol.expect.checks` for what each helper requires, what a failure prints, and why a
comparison is a method on a receiver rather than a function of two arguments (W4075, W4102).
"""

from mikemol.expect.checks import Having, That, holds, instance, needed, present

__all__ = ["Having", "That", "holds", "instance", "needed", "present"]
