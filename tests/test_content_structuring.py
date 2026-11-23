from unittest.mock import MagicMock
from mindnotes.llm.client import LLMResponse
from mindnotes.structuring.content import (
    PullQuote,
    StructuredContent,
    structure_content_cascade,
)


def test_structured_content_to_markdown():
    sc = StructuredContent(
        title="Building Community in Media",
        show_notes="A deep dive into story-first production.",
        pull_quotes=[
            PullQuote(quote="Stories are what move people.", speaker="Host", timestamp="[04:12]")
        ],
        social_posts=["Excited to share insights from our latest session!"],
        tags=["Community", "Media"],
        project="LIAS S2",
        diarized_transcript="Host [00:00]: Hello!\n\nGuest [00:10]: Hi!",
    )
    md = sc.to_markdown()
    assert "# Building Community in Media" in md
    assert "**Project:** `LIAS S2`" in md
    assert "## Show Notes" in md
    assert "## Memorable Quotes" in md
    assert "> \"Stories are what move people.\"" in md
    assert "## Social Media Content" in md
    assert "<summary><b>Full Diarized Transcript</b></summary>" in md


def test_structure_content_cascade_mock():
    mock_llm = MagicMock()
    # 3 responses for 3 passes
    mock_llm.complete.side_effect = [
        LLMResponse(
            raw='{"title": "The Power of Audio", "show_notes": "Great episode about voice.", "tags": ["Audio", "Production"]}',
            provider="deepseek",
            model="deepseek-chat",
            latency_ms=500,
        ),
        LLMResponse(
            raw='{"pull_quotes": [{"quote": "Voice carries intent.", "speaker": "Speaker 1", "timestamp": "[02:30]"}]}',
            provider="deepseek",
            model="deepseek-chat",
            latency_ms=400,
        ),
        LLMResponse(
            raw='{"social_posts": ["Here is why voice matters on LinkedIn.", "Check out our thread on X."]}',
            provider="deepseek",
            model="deepseek-chat",
            latency_ms=600,
        ),
    ]

    res = structure_content_cascade(
        diarized_transcript="Speaker 1 [00:00]: Welcome.\nSpeaker 2 [00:30]: Thanks.",
        project="LIAS S2",
        client=mock_llm,
    )

    assert res.title == "The Power of Audio"
    assert res.show_notes == "Great episode about voice."
    assert len(res.pull_quotes) == 1
    assert res.pull_quotes[0].quote == "Voice carries intent."
    assert len(res.social_posts) == 2
    assert mock_llm.complete.call_count == 3
