# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `idlewakes`: the count rises over idle wakes and resets on progress (W1899)."""

from mikemol.expect import That, holds

from mikemol.hooks import idlewakes

_THRESHOLD = 3
_LONG_RUN = 5


def test_the_count_rises_over_idle_wakes_with_the_ledger_unchanged() -> None:
    """Three wakes with ready work and no advanced line count one, two, three."""
    count = idlewakes.NO_WAKES
    seen: list[int] = []
    for _ in range(_THRESHOLD):
        count = idlewakes.next_count(count, ledger_advanced=False, ready=2)
        seen.append(count)
    That(seen).equals([1, 2, 3])


def test_an_advanced_ledger_line_resets_the_count() -> None:
    """Progress since the last wake sets the count back to zero."""
    That(idlewakes.next_count(_LONG_RUN, ledger_advanced=True, ready=2)).equals(idlewakes.NO_WAKES)


def test_no_ready_card_resets_the_count() -> None:
    """With nothing ready there is nothing to be idle about."""
    That(idlewakes.next_count(_LONG_RUN, ledger_advanced=False, ready=0)).equals(idlewakes.NO_WAKES)


def test_a_negative_ready_count_is_nothing_ready() -> None:
    """A reader that returns a negative count has not found ready work."""
    That(idlewakes.next_count(_LONG_RUN, ledger_advanced=False, ready=-1)).equals(
        idlewakes.NO_WAKES
    )


def test_the_alert_fires_at_the_threshold_and_not_under_it() -> None:
    """Two wakes under a threshold of three do not alert, the third does."""
    holds(not idlewakes.alert(_THRESHOLD - 1, _THRESHOLD))
    holds(idlewakes.alert(_THRESHOLD, _THRESHOLD))
    holds(idlewakes.alert(_THRESHOLD + 1, _THRESHOLD))


def test_a_threshold_below_one_never_alerts() -> None:
    """A zero or negative setting cannot make every wake an alert."""
    holds(not idlewakes.alert(1, 0))
    holds(not idlewakes.alert(1, -1))
