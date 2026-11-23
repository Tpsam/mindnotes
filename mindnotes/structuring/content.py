"""Content Mode structuring using a 3-pass cascaded LLM chain."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from mindnotes.llm.client import LLMClient
from mindnotes.structuring.notes import extract_json_payload


@dataclass
class PullQuote:
    """A high-impact verbatim quote with speaker and timestamp attribution."""
    quote: str
    speaker: str
    timestamp: str

    def format(self) -> str:
        return f'"{self.quote.strip()}" — {self.speaker.strip()} {self.timestamp.strip()}'


@dataclass
class StructuredContent:
    """Structured representation of a multi-speaker Content Mode output."""
    title: str
    show_notes: str
    pull_quotes: List[PullQuote] = field(default_factory=list)
    social_posts: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    project: str = "Other"
    diarized_transcript: str = ""

    def to_markdown(self) -> str:
        """Render complete content document in clean GitHub-flavored Markdown."""
        lines = [f"# {self.title}\n"]

        meta_parts = [f"**Project:** `{self.project}`"]
        if self.tags:
            meta_parts.append(f"**Tags:** {' '.join(f'`#{t}`' for t in self.tags)}")
        lines.append(" | ".join(meta_parts) + "\n\n")

        lines.append("## Show Notes\n")
        lines.append(self.show_notes.strip() + "\n\n")

        if self.pull_quotes:
            lines.append("## Memorable Quotes\n")
            for q in self.pull_quotes:
                lines.append(f"> \"{q.quote}\"\n> — **{q.speaker}** {q.timestamp}\n")
            lines.append("\n")

        if self.social_posts:
            lines.append("## Social Media Content\n")
            for i, post in enumerate(self.social_posts, 1):
                lines.append(f"### Post {i}\n")
                lines.append(post.strip() + "\n\n")

        lines.append("---\n")
        lines.append("<details>\n<summary><b>Full Diarized Transcript</b></summary>\n\n")
        lines.append(self.diarized_transcript.strip())
        lines.append("\n\n</details>\n")

        return "\n".join(lines)


# --- 3-Pass Prompt Definitions ---

PASS1_PROMPT = """You are an executive media and podcast producer at OSE Studios ("Stories That Move").
Your job is to transform a raw spoken interview/conversation transcript into a premium episode title and comprehensive show notes.

Return a STRICT JSON object with:
1. "title": An engaging, high-contrast, story-first episode title (5 to 10 words).
2. "show_notes": Clear, structured Markdown (150 to 300 words). Include an executive summary paragraph followed by 3 to 5 key conversational takeaways / discussion highlights.
3. "tags": 3 to 4 relevant topical tags (e.g. ["Storytelling", "Leadership", "Media"]).

Output ONLY the JSON object. Do not wrap with conversational commentary.
"""

PASS2_PROMPT = """You are an expert editorial quote curator at OSE Studios.
Read the transcript and extract 3 to 5 of the most powerful, memorable, and high-impact verbatim pull quotes.
Every quote must capture a strong insight, emotional hook, or central thesis.

Return a STRICT JSON object with:
"pull_quotes": A list of objects, each containing:
  - "quote": The verbatim statement (edited slightly only for readability if stuttered, without changing meaning).
  - "speaker": The name or label of who said it.
  - "timestamp": The start timestamp (e.g. "[14:22]" or "[02:15]").

Output ONLY the JSON object.
"""

PASS3_PROMPT = """You are a senior social media strategist at OSE Studios.
Using the provided show notes and memorable quotes, draft 3 to 4 compelling social media post ideas.
Make each post unique:
- One LinkedIn thought leadership post with hook, insights, and engagement question.
- One punchy X / Twitter post or short thread opener centering on a key quote.
- One provocative newsletter / community teaser.

Return a STRICT JSON object with:
"social_posts": A list of 3 to 4 post strings formatted in clean Markdown.

Output ONLY the JSON object.
"""


def structure_content_cascade(
    diarized_transcript: str,
    project: str = "Other",
    client: Optional[LLMClient] = None,
) -> StructuredContent:
    """
    Execute the 3-pass cascaded structuring chain:
    Pass 1: Transcript -> Title + Show Notes + Tags
    Pass 2: Transcript -> 3-5 Timestamped Pull Quotes
    Pass 3: Show Notes + Quotes -> 3-4 Social Media Post Ideas
    """
    if not diarized_transcript.strip():
        return StructuredContent(
            title="Empty Content",
            show_notes="No spoken content recorded.",
            project=project,
            diarized_transcript=diarized_transcript,
        )

    llm = client or LLMClient()

    # Pass 1: Episode Title & Show Notes
    pass1_input = f"Transcript:\n\"\"\"\n{diarized_transcript}\n\"\"\""
    pass1_resp = llm.complete(system_prompt=PASS1_PROMPT, user_message=pass1_input, max_tokens=1500)
    try:
        data1 = extract_json_payload(pass1_resp.raw)
        title = data1.get("title", "Conversation Highlights").strip()
        show_notes = data1.get("show_notes", "").strip()
        tags = [str(t).strip() for t in data1.get("tags", []) if str(t).strip()]
    except Exception:
        title = "Episode Notes"
        show_notes = pass1_resp.raw.strip()
        tags = [project, "Interview"]

    # Pass 2: Timestamped Pull Quotes
    pass2_input = f"Transcript:\n\"\"\"\n{diarized_transcript}\n\"\"\""
    pass2_resp = llm.complete(system_prompt=PASS2_PROMPT, user_message=pass2_input, max_tokens=1200)
    pull_quotes: List[PullQuote] = []
    try:
        data2 = extract_json_payload(pass2_resp.raw)
        for q in data2.get("pull_quotes", []):
            if isinstance(q, dict) and q.get("quote"):
                pull_quotes.append(
                    PullQuote(
                        quote=str(q.get("quote", "")).strip(),
                        speaker=str(q.get("speaker", "Speaker")).strip(),
                        timestamp=str(q.get("timestamp", "[00:00]")).strip(),
                    )
                )
    except Exception:
        pass

    # Pass 3: Social Media Posts (Takes Show Notes + Quotes, saving ~50% tokens)
    quotes_summary = "\n".join(f"- \"{q.quote}\" ({q.speaker} {q.timestamp})" for q in pull_quotes)
    pass3_input = f"Show Notes:\n{show_notes}\n\nTop Quotes:\n{quotes_summary}"
    pass3_resp = llm.complete(system_prompt=PASS3_PROMPT, user_message=pass3_input, max_tokens=1500)
    social_posts: List[str] = []
    try:
        data3 = extract_json_payload(pass3_resp.raw)
        raw_posts = data3.get("social_posts", [])
        if isinstance(raw_posts, list):
            social_posts = [str(p).strip() for p in raw_posts if str(p).strip()]
    except Exception:
        if pass3_resp.raw.strip():
            social_posts = [pass3_resp.raw.strip()]

    return StructuredContent(
        title=title,
        show_notes=show_notes,
        pull_quotes=pull_quotes,
        social_posts=social_posts,
        tags=tags,
        project=project,
        diarized_transcript=diarized_transcript,
    )
