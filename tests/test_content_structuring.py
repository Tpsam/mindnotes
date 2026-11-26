from unittest.mock import MagicMock
from mindnotes.llm.client import LLMResponse
from mindnotes.structuring.content import (
    EpisodeContext,
    MemorableLine,
    StructuredContent,
    TitleOption,
    structure_content_cascade,
)


def test_structured_content_to_markdown():
    sc = StructuredContent(
        title="Building Community in Media",
        top_pick_title="Building Community in Media",
        one_liner="How young creators build authentic community in Lagos.",
        description="A deep dive into story-first production.",
        titles=[
            TitleOption(title="Building Community in Media", style="plain and searchable", reason="Clear and searchable")
        ],
        memorable_lines=[
            MemorableLine(text="Stories are what move people.", speaker="Host", timestamp="[04:12]", tag="insightful")
        ],
        tags=["Community", "Media"],
        project="LIAS S2",
        diarized_transcript="Host [00:00]: Hello!\n\nGuest [00:10]: Hi!",
    )
    md = sc.to_markdown()
    assert "# Building Community in Media" in md
    assert "**Project:** `LIAS S2`" in md
    assert "## 1. Episode Summary" in md
    assert "Stories are what move people." in md
    assert "<summary><b>Full Transcript</b></summary>" in md


def test_structured_content_serialization():
    sc = StructuredContent(
        title="Dating in Lagos: The Skit",
        top_pick_title="Dating in Lagos: The Skit",
        one_liner="Lagos dating is high-stakes comedy.",
        description="Exploring modern courtship in Lagos.",
        titles=[TitleOption(title="Dating in Lagos", style="witty/skit-like", reason="Fun and relatable")],
        memorable_lines=[MemorableLine(text="Nobody is normal in Lekki.", speaker="Samuel", timestamp="[02:15]", tag="funny")],
        project="LIAS S2",
    )
    d = sc.to_dict()
    assert d["title"] == "Dating in Lagos: The Skit"
    assert d["one_liner"] == "Lagos dating is high-stakes comedy."
    assert len(d["titles"]) == 1
    assert len(d["memorable_lines"]) == 1

    restored = StructuredContent.from_dict(d)
    assert restored.title == sc.title
    assert restored.one_liner == sc.one_liner
    assert restored.titles[0].title == "Dating in Lagos"
    assert restored.memorable_lines[0].text == "Nobody is normal in Lekki."


def test_episode_context_formatting():
    ctx = EpisodeContext(
        working_title="Ep 12: Lagos Rent Saga",
        format="discussion",
        big_question="Why is rent in Lagos a competitive sport?",
        core_takeaway="Landlords have no chill.",
    )
    prompt_str = ctx.format_for_prompt()
    assert "Ep 12: Lagos Rent Saga" in prompt_str
    assert "Why is rent in Lagos a competitive sport?" in prompt_str
    assert "Landlords have no chill." in prompt_str


def test_structure_content_cascade_mock():
    mock_llm = MagicMock()
    # 3 responses for 3 passes
    mock_llm.complete.side_effect = [
        LLMResponse(
            raw='{"summary": {"one_liner": "A deep look into audio storytelling.", "description": "Great episode about voice and youth culture.", "actual_big_question": "Does voice matter?", "actual_core_takeaway": "Voice carries intent."}, "titles": {"options": [{"title": "The Power of Audio", "style": "plain and searchable", "reason": "Clear"}], "top_pick": "The Power of Audio"}, "cold_opens": [], "intro_hooks": [], "outros": []}',
            provider="deepseek",
            model="deepseek-chat",
            latency_ms=500,
        ),
        LLMResponse(
            raw='{"conversation_map": [], "memorable_lines": [{"text": "Voice carries intent.", "speaker": "Speaker 1", "timestamp": "[02:30]", "tag": "insightful"}], "clip_candidates": [], "audio_ideas": [], "flags": {}}',
            provider="deepseek",
            model="deepseek-chat",
            latency_ms=400,
        ),
        LLMResponse(
            raw='{"engagement": {"community_post": "What makes audio special for you?", "newsletter_angle": "The hidden power of speaking.", "newsletter_first_line": "We heard you.", "carousel": []}, "future_seeds": []}',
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
    assert res.top_pick_title == "The Power of Audio"
    assert res.one_liner == "A deep look into audio storytelling."
    assert len(res.memorable_lines) == 1
    assert res.memorable_lines[0].text == "Voice carries intent."
    assert res.engagement is not None
    assert res.engagement.community_post == "What makes audio special for you?"
    assert mock_llm.complete.call_count == 3

