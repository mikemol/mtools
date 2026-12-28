# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The house mypy flag set is complete, ordered and spelled as mypy takes it (W1536)."""

from mikemol.expect import Having, That

from mikemol.hooks import pycheck_house

_FLAG_COUNT = 14


def test_every_house_key_is_one_double_dash_word() -> None:
    """Each boolean key becomes its own flag, with underscores as hyphens."""
    words = pycheck_house.mypy_flags()
    for key in pycheck_house.MYPY_HOUSE_KEYS:
        Having(words).contains("--" + key.replace("_", "-"))
    Having(words).contains("--disallow-any-expr")
    Having(words).contains("--strict")


def test_each_error_code_follows_its_enable_flag() -> None:
    """An error code is passed as a pair, so no code is read as a flag of its own."""
    words = pycheck_house.mypy_flags()
    for code in pycheck_house.ERROR_CODES:
        at = words.index(code)
        That(words[at - 1]).equals("--enable-error-code")


def test_the_set_is_stable_and_has_no_repeats() -> None:
    """The same call gives the same words in the same order, and none twice but the flag name."""
    first = pycheck_house.mypy_flags()
    That(first).equals(pycheck_house.mypy_flags())
    booleans = [word for word in first if word != "--enable-error-code"]
    That(len(booleans)).equals(len(set(booleans)))
    That(len(first)).equals(_FLAG_COUNT)
