# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The cycle check: a wait graph that could block its own cards is found and named."""

from __future__ import annotations

from mikemol.expect import That

from mikemol.debtplan.cycle import find_cycle


def test_an_empty_graph_has_no_cycle() -> None:
    """Nothing waits on anything."""
    That(find_cycle({})).equals([])


def test_a_diamond_is_not_a_cycle() -> None:
    """Two paths to one file are not a loop."""
    diamond: dict[str, tuple[str, ...]] = {"a": ("b", "c"), "b": ("d",), "c": ("d",), "d": ()}
    That(find_cycle(diamond)).equals([])


def test_a_wait_on_a_file_with_no_row_is_not_a_cycle() -> None:
    """A wait target absent from the graph has no waits of its own."""
    That(find_cycle({"a": ("ghost",)})).equals([])


def test_a_ring_is_found_and_ends_where_it_began() -> None:
    """The path names the files of the ring and repeats the first at the end."""
    got = find_cycle({"a": ("b",), "b": ("c",), "c": ("a",)})
    That(got).equals(["a", "b", "c", "a"])


def test_a_file_waiting_on_itself_is_a_cycle() -> None:
    """A file that waits on itself can never be edited."""
    That(find_cycle({"a": ("a",)})).equals(["a", "a"])


def test_the_cycle_starts_at_the_repeated_file_not_at_the_walk_start() -> None:
    """Where a leads into the loop b, c, the cycle is b, c, b, without a."""
    That(find_cycle({"a": ("b",), "b": ("c",), "c": ("b",)})).equals(["b", "c", "b"])


def test_with_two_cycles_the_one_that_sorts_first_wins_whatever_the_build_order() -> None:
    """The walk starts in name order, so the answer does not depend on how the graph was built."""
    graph: dict[str, tuple[str, ...]] = {"y": ("z",), "z": ("y",), "a": ("b",), "b": ("a",)}
    That(find_cycle(graph)).equals(["a", "b", "a"])


def test_a_finished_branch_is_not_part_of_a_later_cycle() -> None:
    """Where x waits on a dead end y and on z, and z waits on x, the loop is x, z, x without y."""
    graph: dict[str, tuple[str, ...]] = {"x": ("y", "z"), "y": (), "z": ("x",)}
    That(find_cycle(graph)).equals(["x", "z", "x"])


def test_a_cycle_is_found_from_a_later_start() -> None:
    """The walk covers every file, so a loop apart from the first file's component is found."""
    graph: dict[str, tuple[str, ...]] = {"a": ("b",), "b": (), "c": ("d",), "d": ("c",)}
    That(find_cycle(graph)).equals(["c", "d", "c"])
