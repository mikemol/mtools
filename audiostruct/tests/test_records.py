# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for stage 1: every WhisperX segment in exactly one record, no default ever substituted.

Every input is a synthetic, WhisperX-shaped list written here. No audio and no real transcript
enters this tree.
"""

from __future__ import annotations

import json
import math
from typing import cast

import pytest
from mikemol.expect import That, instance

from mikemol.audiostruct.records import Segment, Unplaced, Word, normalize

_SOURCE = "synthetic call"

_GOOD: dict[str, object] = {
    "start": 1.5,
    "end": 3.25,
    "text": " Synthetic hello.",
    "speaker": "SPEAKER_00",
    "words": [
        {"word": "Synthetic", "start": 1.5, "end": 2.0, "score": 0.9},
        {"word": "42", "speaker": "SPEAKER_00"},
    ],
}


def test_one_record_per_segment_in_order() -> None:
    """A list mixing good and bad segments yields exactly one record each, `index` its position.

    ⚑ The count invariant: Segment + Unplaced == len(input), so a count over the output is a
    count over the input.
    """
    given: list[object] = [_GOOD, {"end": 1.0, "text": "no start"}, _GOOD, "not a segment"]
    records = normalize(_SOURCE, given)
    That([(type(r), r.index) for r in records]).equals(
        [(Segment, 0), (Unplaced, 1), (Segment, 2), (Unplaced, 3)]
    )
    That({r.source for r in records}).equals({_SOURCE})


def test_well_formed_segment_keeps_every_field() -> None:
    """Timing, text verbatim, speaker and words all come through; an untimed word is None, not 0.0.

    ⚑ WhisperX's aligner leaves digits and symbols untimed; the baseline would have read 0.0.
    """
    (record,) = normalize(_SOURCE, [_GOOD])
    That(record).equals(
        Segment(
            source=_SOURCE,
            index=0,
            start=1.5,
            end=3.25,
            speaker="SPEAKER_00",
            text=" Synthetic hello.",
            words=(
                Word(text="Synthetic", start=1.5, end=2.0, score=0.9, speaker=None),
                Word(text="42", start=None, end=None, score=None, speaker="SPEAKER_00"),
            ),
        )
    )


def test_a_real_whisperx_segment_is_placed() -> None:
    """A segment in the shape WhisperX really emits becomes a Segment, its words keyed by "word".

    ⚑⚑ CUT FROM A REAL RUN, NOT GUESSED (W296): the first diarized segment of the public-domain
    jfk.flac (whisper's test clip) from the 2026-09-30 GPU run, words truncated to three. The
    synthetic fixtures had keyed word text as "text", and that run's transcript came out wholly
    Unplaced. Only the shape is under test here, so the truncation loses nothing.
    """
    real: dict[str, object] = {
        "start": 0.421,
        "end": 7.456,
        "text": " And so, my fellow Americans, ask not what your country can do for you.",
        "words": [
            {"word": "And", "start": 0.421, "end": 0.541, "score": 0.646, "speaker": "SPEAKER_00"},
            {"word": "so,", "start": 0.642, "end": 0.962, "score": 0.94, "speaker": "SPEAKER_00"},
            {"word": "my", "start": 1.022, "end": 1.243, "score": 0.983, "speaker": "SPEAKER_00"},
        ],
        "speaker": "SPEAKER_00",
    }
    (record,) = normalize("jfk", [real])
    record = instance(record, Segment)
    That([w.text for w in record.words]).equals(["And", "so,", "my"])
    That(record.speaker).equals("SPEAKER_00")


def test_undiarized_segment_has_no_speaker() -> None:
    """A segment diarization assigned no one is `speaker=None`, never a stand-in like UNKNOWN."""
    (record,) = normalize(_SOURCE, [{"start": 0, "end": 1, "text": "x"}])
    record = instance(record, Segment)
    That((record.speaker, record.words, record.start)).equals((None, (), 0.0))


def test_a_zero_length_segment_is_placed_not_refused() -> None:
    """A segment ending where it starts is placed: only an end BEFORE the start is refused."""
    (record,) = normalize(_SOURCE, [{"start": 1.0, "end": 1.0, "text": "x"}])
    record = instance(record, Segment)
    That((record.start, record.end)).equals((1.0, 1.0))


@pytest.mark.parametrize(
    ("segment", "reason"),
    [
        ({"end": 1.0, "text": "x"}, "no start"),
        ({"start": 0.0, "text": "x"}, "no end"),
        ({"start": "0.0", "end": 1.0, "text": "x"}, "start is not a finite number"),
        ({"start": True, "end": 1.0, "text": "x"}, "start is not a finite number"),
        ({"start": 0.0, "end": math.inf, "text": "x"}, "end is not a finite number"),
        ({"start": 2.0, "end": 1.0, "text": "x"}, "end is before start"),
        ({"start": 0.0, "end": 1.0}, "text is absent or not a string"),
        ({"start": 0.0, "end": 1.0, "text": "x", "speaker": 3}, "speaker is not a string"),
        ({"start": 0.0, "end": 1.0, "text": "x", "words": {}}, "words is not a list"),
        (
            {"start": 0.0, "end": 1.0, "text": "x", "words": [{"word": "a"}, {}]},
            "word 1: word is absent or not a string",
        ),
        (
            {"start": 0.0, "end": 1.0, "text": "x", "words": [{"text": "a"}]},
            "word 0: word is absent or not a string",
        ),
        ({"start": 0.0, "end": 1.0, "text": "x", "words": ["a"]}, "word 0: it is not an object"),
        (
            {"start": 0.0, "end": 1.0, "text": "x", "words": [{"word": "a", "score": "high"}]},
            "word 0: score is not a finite number",
        ),
        ("a bare string", "segment is not an object"),
    ],
)
def test_unplaceable_segment_is_carried_with_its_reason(segment: object, reason: str) -> None:
    """Each shape the baseline would have defaulted is an `Unplaced` record naming what is wrong."""
    (record,) = normalize(_SOURCE, [segment])
    record = instance(record, Unplaced)
    That(record.reason).equals(reason)


def test_unplaced_raw_is_the_segment_verbatim() -> None:
    """`raw` is the segment's JSON with keys sorted, so it parses back to exactly the input."""
    segment: dict[str, object] = {"text": "x", "end": 1.0, "extra": [1, 2]}
    (record,) = normalize(_SOURCE, [segment])
    record = instance(record, Unplaced)
    # ⚑ cast, as //transcriptstruct's records does: json.loads is typed Any.
    That(cast("object", json.loads(record.raw))).equals(segment)
    That(record.raw).equals(json.dumps(segment, sort_keys=True))
