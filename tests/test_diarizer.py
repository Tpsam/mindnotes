from mindnotes.stt.diarizer import (
    DiarizationTurn,
    align_stt_with_diarization,
    format_diarized_transcript,
)
from mindnotes.stt.engine import TranscriptSegment


def test_align_stt_with_diarization_majority_overlap():
    stt_segments = [
        TranscriptSegment(start=0.0, end=10.0, text="Hello and welcome to the show."),
        TranscriptSegment(start=10.5, end=20.0, text="Thanks for having me, excited to be here."),
        TranscriptSegment(start=20.5, end=30.0, text="Let's dive into our first topic."),
    ]

    diarization_turns = [
        DiarizationTurn(speaker="Host", start=0.0, end=10.2),
        DiarizationTurn(speaker="Guest", start=10.4, end=20.2),
        DiarizationTurn(speaker="Host", start=20.4, end=35.0),
    ]

    aligned = align_stt_with_diarization(stt_segments, diarization_turns)
    assert len(aligned) == 3
    assert aligned[0].speaker == "Host"
    assert aligned[0].text == "Hello and welcome to the show."
    assert aligned[1].speaker == "Guest"
    assert aligned[1].text == "Thanks for having me, excited to be here."
    assert aligned[2].speaker == "Host"
    assert aligned[2].text == "Let's dive into our first topic."


def test_consecutive_speaker_merging():
    stt_segments = [
        TranscriptSegment(start=0.0, end=5.0, text="First point here."),
        TranscriptSegment(start=5.2, end=10.0, text="And the second follow up point."),
    ]
    diarization_turns = [
        DiarizationTurn(speaker="Host", start=0.0, end=12.0),
    ]

    aligned = align_stt_with_diarization(stt_segments, diarization_turns)
    assert len(aligned) == 1
    assert aligned[0].speaker == "Host"
    assert aligned[0].text == "First point here. And the second follow up point."
    assert aligned[0].start == 0.0
    assert aligned[0].end == 10.0


def test_format_diarized_transcript():
    turns = [
        DiarizationTurn(speaker="Host", start=0.0, end=5.0, text="Welcome!"),
        DiarizationTurn(speaker="Guest", start=65.0, end=70.0, text="Thank you!"),
    ]
    formatted = format_diarized_transcript(turns)
    assert "Host [00:00]: Welcome!" in formatted
    assert "Guest [01:05]: Thank you!" in formatted
