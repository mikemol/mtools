# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Lines that grant a permission or lift a rule are flagged for review first (W1543)."""

from mikemol.expect import That

from mikemol.transcriptstruct import memgrants

_NOTE = """name: batch-per-tick
Swarm anything actionable; swarming was lifted again.
An agent may commit when unattended.
Plain advice with nothing granted.
"""
_SECOND_LINE = 2
_THIRD_LINE = 3


def test_a_line_that_lifts_a_rule_is_flagged_with_every_word_it_matched() -> None:
    """The words are distinct, lower-cased and sorted, so the row is stable."""
    found = memgrants.grants(_NOTE)
    That(found[0].line).equals(_SECOND_LINE)
    That(found[0].words).equals(("lifted", "swarm", "swarming"))


def test_may_and_unattended_are_grant_words() -> None:
    """The operator named them, so a line with either is flagged."""
    third = next(g for g in memgrants.grants(_NOTE) if g.line == _THIRD_LINE)
    That(third.words).equals(("may", "unattended"))


def test_a_grant_word_in_a_restriction_clause_is_not_a_grant() -> None:
    """The no-swarming note names the same words a grant does, and is not flagged for them."""
    That(memgrants.grants("NO SWARMING: agents may not swarm, never allowed.\n")).equals([])
    That(memgrants.grants("Agents don't swarm and are not permitted to.\n")).equals([])


def test_a_grant_in_a_clause_of_its_own_survives_a_negation_in_another() -> None:
    """Clauses split at punctuation, so 'never swarm, but an agent may commit' still flags may."""
    found = memgrants.grants("Never swarm, but an agent may commit.\n")
    That([g.words for g in found]).equals([("may",)])


def test_an_imperative_negation_anywhere_in_the_sentence_restricts_the_whole_sentence() -> None:
    """'Never propose ... a permission rule' and a colon-led 'No swarming: ...' grant nothing."""
    That(
        memgrants.grants("Never propose, in a draft, a permission rule that is allowed.\n")
    ).equals([])
    That(memgrants.grants("No swarming: an agent may only run one subagent at a time.\n")).equals(
        []
    )


def test_a_grant_word_used_as_a_noun_names_a_thing_and_grants_nothing() -> None:
    """An allowed set, an allow-list and a permission rule are things, not permissions."""
    That(memgrants.grants("The allowed set and the allow-lists are in settings.\n")).equals([])
    That(memgrants.grants("Draft a permission rule for the operator to apply.\n")).equals([])


def test_a_short_quoted_phrase_is_mentioned_not_used_and_a_limit_word_restricts() -> None:
    """The no-swarming note names the phrases the operator says and limits what they allow."""
    mention = "Exceed the limit only when the operator says 'dispatch a subagent' or 'swarm this'."
    That(memgrants.grants(mention)).equals([])
    That(memgrants.grants('Occasionally they dictate "swarm this" (uncommon).\n')).equals([])
    That(memgrants.grants("At most one subagent is allowed at a time.\n")).equals([])


def test_a_long_quoted_grant_is_still_a_grant() -> None:
    """A whole quoted utterance is the operator's grant, not a mention of a phrase."""
    said = 'Operator: "Swarm anything actionable, fold as many waypoints as you can per tick."\n'
    That([g.words for g in memgrants.grants(said)]).equals([("swarm",)])


def test_the_gap_between_two_long_quotes_is_not_a_quoted_mention() -> None:
    """Pairing is by shape, so words between two quotes stay outside any quote, then are judged."""
    line = (
        'Operator said "That does not mean no subagents, it means no concurrent ones." '
        'Occasionally they dictate "swarm this" (uncommon).\n'
    )
    That(memgrants.grants(line)).equals([])


def test_permission_is_a_grant_only_as_permission_to_and_links_and_names_are_skipped() -> None:
    """A noun use, a [[link]] to a note named for a grant word, and a name: line grant nothing."""
    That(memgrants.grants("An apply needs a permission and a decision.\n")).equals([])
    That(memgrants.grants("Related: [[feedback-unattended-deletes-rehearsed]].\n")).equals([])
    That(memgrants.grants("name: feedback-unattended-deletes\n")).equals([])
    given = memgrants.grants("The agent was given permission to commit.\n")
    That([g.words for g in given]).equals([("permission to",)])


def test_a_contrast_word_starts_a_new_clause() -> None:
    """'but', 'however', 'except' and 'unless' open a clause the earlier negation does not reach."""
    found = memgrants.grants("Never swarm unless allowed.\n")
    That([g.words for g in found]).equals([("allowed",)])


def test_a_line_with_no_grant_word_is_not_flagged_and_words_match_whole() -> None:
    """Plain text is skipped, and a word inside another (mayor, allowance) does not match."""
    That(memgrants.grants("Plain advice with nothing granted.\n")).equals([])
    That(memgrants.grants("The mayor kept an allowance.\n")).equals([])
