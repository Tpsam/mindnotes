"""Content Mode structuring using the LIAS ('Life Is a Skit') 3-pass cascaded LLM chain."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from mindnotes.llm.client import LLMClient
from mindnotes.structuring.notes import extract_json_payload


@dataclass
class EpisodeContext:
    """Optional user-supplied context for an episode."""
    working_title: str = ""
    format: str = "discussion"  # discussion | draft/ranking | narrative audio essay | solo
    big_question: str = ""
    core_takeaway: str = ""
    audience: str = ""
    anonymity_notes: str = ""
    planned_segments: str = ""
    running_bits: str = ""

    def format_for_prompt(self) -> str:
        lines = [
            f"- Working title: {self.working_title or 'NOT PROVIDED'}",
            f"- Format: {self.format or 'discussion'}",
            f"- Big Question: {self.big_question or 'NOT PROVIDED'}",
            f"- Core Takeaway: {self.core_takeaway or 'NOT PROVIDED'}",
            f"- Audience: {self.audience or 'Young adults navigating modern life and culture'}",
            f"- Anonymity notes: {self.anonymity_notes or 'None'}",
        ]
        if self.planned_segments:
            lines.append(f"- Planned segments: {self.planned_segments}")
        if self.running_bits:
            lines.append(f"- Running bits to preserve: {self.running_bits}")
        return "\n".join(lines)


@dataclass
class TitleOption:
    title: str
    style: str  # witty/skit-like | plain and searchable | quote-based | question-style | odd
    reason: str


@dataclass
class ColdOpen:
    text: str
    timestamp_range: str
    why_it_hooks: str
    trimming_needed: str = ""
    is_recommended: bool = False


@dataclass
class IntroHook:
    hook_text: str
    show_open_line: str = ""


@dataclass
class OutroOption:
    cta_text: str
    mechanic: str = ""  # comment | share | screenshot | send to friend | teaser


@dataclass
class ConversationStage:
    stage: str  # Hook | Relatability | Exploration | Tension | Resolution | Invitation
    timestamp_range: str
    description: str


@dataclass
class MemorableLine:
    text: str
    speaker: str
    timestamp: str
    tag: str = "insightful"  # funny | insightful | quotable-clip | disagreement | vulnerable
    needs_consent: bool = False


@dataclass
class ClipCandidate:
    start_time: str
    end_time: str
    working_caption: str
    why_it_works: str
    recommended_length: str = "30-60s"
    needs_context: bool = False


@dataclass
class AudioCue:
    moment: str
    timestamp: str
    idea: str


@dataclass
class CarouselSlide:
    slide_number: int
    title: str
    content: str


@dataclass
class EngagementPackage:
    carousel: List[CarouselSlide] = field(default_factory=list)
    community_post: str = ""
    newsletter_angle: str = ""
    newsletter_first_line: str = ""


@dataclass
class ProductionFlags:
    sensitive_moments: List[str] = field(default_factory=list)
    factual_claims_to_verify: List[str] = field(default_factory=list)
    audio_edit_notes: List[str] = field(default_factory=list)
    guest_review_items: List[str] = field(default_factory=list)


@dataclass
class StructuredContent:
    """Complete LIAS ('Life Is a Skit') production packaging."""
    title: str
    top_pick_title: str = ""
    titles: List[TitleOption] = field(default_factory=list)
    youtube_pick: str = ""
    podcast_pick: str = ""

    # Summary
    one_liner: str = ""
    description: str = ""
    actual_big_question: str = ""
    actual_core_takeaway: str = ""
    plan_vs_actual: str = ""

    # Hooks & Script
    cold_opens: List[ColdOpen] = field(default_factory=list)
    intro_hooks: List[IntroHook] = field(default_factory=list)
    show_open_lines: List[str] = field(default_factory=list)
    outros: List[OutroOption] = field(default_factory=list)

    # Audio & Story map
    conversation_map: List[ConversationStage] = field(default_factory=list)
    memorable_lines: List[MemorableLine] = field(default_factory=list)
    clip_candidates: List[ClipCandidate] = field(default_factory=list)
    audio_ideas: List[AudioCue] = field(default_factory=list)

    # Social & Growth
    engagement: Optional[EngagementPackage] = None
    future_seeds: List[Dict[str, str]] = field(default_factory=list)

    # Editorial flags
    flags: Optional[ProductionFlags] = None

    tags: List[str] = field(default_factory=list)
    project: str = "LIAS S2"
    diarized_transcript: str = ""

    # Backward compatibility properties
    @property
    def show_notes(self) -> str:
        parts = []
        if self.one_liner:
            parts.append(f"**Logline:** {self.one_liner}\n")
        if self.description:
            parts.append(f"## Episode Overview\n{self.description}\n")
        if self.actual_big_question:
            parts.append(f"**The Big Question:** {self.actual_big_question}")
        if self.actual_core_takeaway:
            parts.append(f"**Core Takeaway:** {self.actual_core_takeaway}\n")
        if self.plan_vs_actual:
            parts.append(f"**Plan vs. Actual Drift:** {self.plan_vs_actual}")
        return "\n\n".join(parts) if parts else self.description

    @property
    def pull_quotes(self) -> List[Any]:
        # Formats memorable lines into compatible quote objects
        from mindnotes.structuring.content import PullQuote
        return [
            PullQuote(quote=line.text, speaker=line.speaker, timestamp=line.timestamp)
            for line in self.memorable_lines
        ]

    @property
    def social_posts(self) -> List[str]:
        posts = []
        if self.engagement:
            if self.engagement.community_post:
                posts.append(f"**YouTube / Instagram Community Post:**\n\n{self.engagement.community_post}")
            if self.engagement.newsletter_angle:
                posts.append(f"**Newsletter Spinoff Angle:**\n\n*{self.engagement.newsletter_first_line}*\n\n{self.engagement.newsletter_angle}")
            if self.engagement.carousel:
                carousel_text = ["**Instagram Carousel Outline:**\n"]
                for s in self.engagement.carousel:
                    carousel_text.append(f"- **Slide {s.slide_number} ({s.title}):** {s.content}")
                posts.append("\n".join(carousel_text))
        return posts

    def to_markdown(self) -> str:
        """Render complete production document in clean GitHub-flavored Markdown."""
        lines = [f"# {self.top_pick_title or self.title}\n"]

        meta_parts = [f"**Project:** `{self.project}`"]
        if self.tags:
            meta_parts.append(f"**Tags:** {' '.join(f'`#{t}`' for t in self.tags)}")
        lines.append(" | ".join(meta_parts) + "\n\n")

        # 1. Summary
        lines.append("## 1. Episode Summary\n")
        if self.one_liner:
            lines.append(f"> **Logline:** {self.one_liner}\n")
        if self.description:
            lines.append(f"{self.description}\n")
        if self.actual_big_question:
            lines.append(f"* **The Big Question:** {self.actual_big_question}")
        if self.actual_core_takeaway:
            lines.append(f"* **Core Takeaway:** {self.actual_core_takeaway}")
        if self.plan_vs_actual:
            lines.append(f"* **Plan vs. Actual:** {self.plan_vs_actual}\n")

        # 2. Titles
        if self.titles:
            lines.append("\n## 2. Title Options\n")
            if self.top_pick_title:
                lines.append(f"**★ Recommended Top Pick:** `{self.top_pick_title}`\n")
            if self.youtube_pick:
                lines.append(f"* **Best for YouTube:** `{self.youtube_pick}`")
            if self.podcast_pick:
                lines.append(f"* **Best for Podcasts:** `{self.podcast_pick}`\n")
            lines.append("| Title | Style | Why It Works |")
            lines.append("| :--- | :--- | :--- |")
            for t in self.titles:
                lines.append(f"| {t.title} | `{t.style}` | {t.reason} |")
            lines.append("\n")

        # 3. Cold Opens & Hooks
        if self.cold_opens or self.intro_hooks:
            lines.append("## 3. Cold Opens & Show Hooks\n")
            if self.cold_opens:
                lines.append("### Cold Open Candidates")
                for co in self.cold_opens:
                    rec_badge = " **(Recommended)**" if co.is_recommended else ""
                    lines.append(f"* **{co.timestamp_range}{rec_badge}:** \"{co.text}\"\n  *Why it hooks:* {co.why_it_hooks}")
                lines.append("")
            if self.intro_hooks:
                lines.append("### Pre-Recording Intro Hooks")
                for ih in self.intro_hooks:
                    lines.append(f"* {ih.hook_text}")
                lines.append("")
            if self.show_open_lines:
                lines.append("### Show Open Lines")
                for sol in self.show_open_lines:
                    lines.append(f"* \"{sol}\"")
                lines.append("")

        # 4. Outros
        if self.outros:
            lines.append("## 4. Outro Call-To-Actions (CTAs)\n")
            for out in self.outros:
                lines.append(f"* **[{out.mechanic.upper()}]:** \"{out.cta_text}\"")
            lines.append("\n")

        # 5. Conversation Map
        if self.conversation_map:
            lines.append("## 5. Conversation Map\n")
            for stage in self.conversation_map:
                lines.append(f"* **{stage.stage} ({stage.timestamp_range}):** {stage.description}")
            lines.append("\n")

        # 6. Memorable Lines
        if self.memorable_lines:
            lines.append("## 6. Memorable Quotes\n")
            for ml in self.memorable_lines:
                consent = " *(Requires Consent)*" if ml.needs_consent else ""
                lines.append(f"> \"{ml.text}\"\n> — **{ml.speaker}** {ml.timestamp} `#{ml.tag}`{consent}\n")
            lines.append("\n")

        # 7. Clip Candidates
        if self.clip_candidates:
            lines.append("## 7. Short-Form Clip Candidates\n")
            for c in self.clip_candidates:
                ctx = " *(Needs context)*" if c.needs_context else ""
                lines.append(f"* **[{c.start_time} - {c.end_time}] ({c.recommended_length}){ctx}:** {c.working_caption}\n  *Why:* {c.why_it_works}")
            lines.append("\n")

        # 8. Engagement & Social Lab
        if self.engagement:
            lines.append("## 8. Social Media & Community Lab\n")
            if self.engagement.community_post:
                lines.append(f"### YouTube / Instagram Community Post\n{self.engagement.community_post}\n")
            if self.engagement.newsletter_angle:
                lines.append(f"### Newsletter Spinoff\n*{self.engagement.newsletter_first_line}*\n\n{self.engagement.newsletter_angle}\n")
            if self.engagement.carousel:
                lines.append("### Instagram Carousel Outline")
                for s in self.engagement.carousel:
                    lines.append(f"* **Slide {s.slide_number} ({s.title}):** {s.content}")
                lines.append("\n")

        # 9. Future Seeds & Flags
        if self.future_seeds:
            lines.append("## 9. Future Episode Seeds\n")
            for fs in self.future_seeds:
                lines.append(f"* **{fs.get('title', 'Idea')}** ({fs.get('timestamp', '')}): {fs.get('note', '')}")
            lines.append("\n")

        if self.flags and any([self.flags.sensitive_moments, self.flags.audio_edit_notes, self.flags.factual_claims_to_verify]):
            lines.append("## 10. Production Flags & Editorial Notes\n")
            if self.flags.sensitive_moments:
                lines.append(f"* **Sensitive Moments:** {', '.join(self.flags.sensitive_moments)}")
            if self.flags.audio_edit_notes:
                lines.append(f"* **Audio Edit Cues:** {', '.join(self.flags.audio_edit_notes)}")
            if self.flags.factual_claims_to_verify:
                lines.append(f"* **Verify Before Publishing:** {', '.join(self.flags.factual_claims_to_verify)}")
            lines.append("\n")

        # 11. Full Transcript
        lines.append("---\n")
        lines.append("<details>\n<summary><b>Full Transcript</b></summary>\n\n")
        lines.append(self.diarized_transcript.strip())
        lines.append("\n\n</details>\n")

        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        """Convert StructuredContent to a serializable dictionary."""
        return {
            "title": self.title,
            "top_pick_title": self.top_pick_title,
            "titles": [
                {"title": t.title, "style": t.style, "reason": t.reason}
                for t in self.titles
            ],
            "youtube_pick": self.youtube_pick,
            "podcast_pick": self.podcast_pick,
            "one_liner": self.one_liner,
            "description": self.description,
            "actual_big_question": self.actual_big_question,
            "actual_core_takeaway": self.actual_core_takeaway,
            "plan_vs_actual": self.plan_vs_actual,
            "cold_opens": [
                {
                    "text": co.text,
                    "timestamp_range": co.timestamp_range,
                    "why_it_hooks": co.why_it_hooks,
                    "trimming_needed": co.trimming_needed,
                    "is_recommended": co.is_recommended,
                }
                for co in self.cold_opens
            ],
            "intro_hooks": [
                {"hook_text": ih.hook_text, "show_open_line": ih.show_open_line}
                for ih in self.intro_hooks
            ],
            "show_open_lines": list(self.show_open_lines),
            "outros": [
                {"cta_text": o.cta_text, "mechanic": o.mechanic}
                for o in self.outros
            ],
            "conversation_map": [
                {"stage": cm.stage, "timestamp_range": cm.timestamp_range, "description": cm.description}
                for cm in self.conversation_map
            ],
            "memorable_lines": [
                {
                    "text": ml.text,
                    "speaker": ml.speaker,
                    "timestamp": ml.timestamp,
                    "tag": ml.tag,
                    "needs_consent": ml.needs_consent,
                }
                for ml in self.memorable_lines
            ],
            "clip_candidates": [
                {
                    "start_time": cc.start_time,
                    "end_time": cc.end_time,
                    "working_caption": cc.working_caption,
                    "why_it_works": cc.why_it_works,
                    "recommended_length": cc.recommended_length,
                    "needs_context": cc.needs_context,
                }
                for cc in self.clip_candidates
            ],
            "audio_ideas": [
                {"moment": ai.moment, "timestamp": ai.timestamp, "idea": ai.idea}
                for ai in self.audio_ideas
            ],
            "engagement": {
                "carousel": [
                    {"slide_number": cs.slide_number, "title": cs.title, "content": cs.content}
                    for cs in (self.engagement.carousel if self.engagement else [])
                ],
                "community_post": self.engagement.community_post if self.engagement else "",
                "newsletter_angle": self.engagement.newsletter_angle if self.engagement else "",
                "newsletter_first_line": self.engagement.newsletter_first_line if self.engagement else "",
            } if self.engagement else None,
            "future_seeds": list(self.future_seeds),
            "flags": {
                "sensitive_moments": self.flags.sensitive_moments if self.flags else [],
                "factual_claims_to_verify": self.flags.factual_claims_to_verify if self.flags else [],
                "audio_edit_notes": self.flags.audio_edit_notes if self.flags else [],
                "guest_review_items": self.flags.guest_review_items if self.flags else [],
            } if self.flags else None,
            "tags": list(self.tags),
            "project": self.project,
            "diarized_transcript": self.diarized_transcript,
            # Backward-compatible fields
            "show_notes": self.show_notes,
            "pull_quotes": [
                {"quote": q.quote, "speaker": q.speaker, "timestamp": q.timestamp}
                for q in self.pull_quotes
            ],
            "social_posts": self.social_posts,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> StructuredContent:
        """Construct StructuredContent from a dictionary."""
        titles = [
            TitleOption(
                title=t.get("title", ""),
                style=t.get("style", ""),
                reason=t.get("reason", ""),
            )
            for t in data.get("titles", [])
            if isinstance(t, dict)
        ]
        cold_opens = [
            ColdOpen(
                text=co.get("text", ""),
                timestamp_range=co.get("timestamp_range", ""),
                why_it_hooks=co.get("why_it_hooks", ""),
                trimming_needed=co.get("trimming_needed", ""),
                is_recommended=co.get("is_recommended", False),
            )
            for co in data.get("cold_opens", [])
            if isinstance(co, dict)
        ]
        intro_hooks = [
            IntroHook(
                hook_text=ih.get("hook_text", ""),
                show_open_line=ih.get("show_open_line", ""),
            )
            for ih in data.get("intro_hooks", [])
            if isinstance(ih, dict)
        ]
        outros = [
            OutroOption(
                cta_text=o.get("cta_text", ""),
                mechanic=o.get("mechanic", ""),
            )
            for o in data.get("outros", [])
            if isinstance(o, dict)
        ]
        conversation_map = [
            ConversationStage(
                stage=cm.get("stage", ""),
                timestamp_range=cm.get("timestamp_range", ""),
                description=cm.get("description", ""),
            )
            for cm in data.get("conversation_map", [])
            if isinstance(cm, dict)
        ]
        memorable_lines = [
            MemorableLine(
                text=ml.get("text", ""),
                speaker=ml.get("speaker", ""),
                timestamp=ml.get("timestamp", ""),
                tag=ml.get("tag", "insightful"),
                needs_consent=ml.get("needs_consent", False),
            )
            for ml in data.get("memorable_lines", [])
            if isinstance(ml, dict)
        ]
        clip_candidates = [
            ClipCandidate(
                start_time=cc.get("start_time", ""),
                end_time=cc.get("end_time", ""),
                working_caption=cc.get("working_caption", ""),
                why_it_works=cc.get("why_it_works", ""),
                recommended_length=cc.get("recommended_length", "30-60s"),
                needs_context=cc.get("needs_context", False),
            )
            for cc in data.get("clip_candidates", [])
            if isinstance(cc, dict)
        ]
        audio_ideas = [
            AudioCue(
                moment=ai.get("moment", ""),
                timestamp=ai.get("timestamp", ""),
                idea=ai.get("idea", ""),
            )
            for ai in data.get("audio_ideas", [])
            if isinstance(ai, dict)
        ]
        eng_raw = data.get("engagement")
        engagement = None
        if isinstance(eng_raw, dict):
            carousel = [
                CarouselSlide(
                    slide_number=cs.get("slide_number", i + 1),
                    title=cs.get("title", ""),
                    content=cs.get("content", ""),
                )
                for i, cs in enumerate(eng_raw.get("carousel", []))
                if isinstance(cs, dict)
            ]
            engagement = EngagementPackage(
                carousel=carousel,
                community_post=eng_raw.get("community_post", ""),
                newsletter_angle=eng_raw.get("newsletter_angle", ""),
                newsletter_first_line=eng_raw.get("newsletter_first_line", ""),
            )
        flags_raw = data.get("flags")
        flags = None
        if isinstance(flags_raw, dict):
            flags = ProductionFlags(
                sensitive_moments=flags_raw.get("sensitive_moments", []),
                factual_claims_to_verify=flags_raw.get("factual_claims_to_verify", []),
                audio_edit_notes=flags_raw.get("audio_edit_notes", []),
                guest_review_items=flags_raw.get("guest_review_items", []),
            )

        return cls(
            title=data.get("title", "Untitled Content"),
            top_pick_title=data.get("top_pick_title", data.get("title", "")),
            titles=titles,
            youtube_pick=data.get("youtube_pick", ""),
            podcast_pick=data.get("podcast_pick", ""),
            one_liner=data.get("one_liner", ""),
            description=data.get("description", ""),
            actual_big_question=data.get("actual_big_question", ""),
            actual_core_takeaway=data.get("actual_core_takeaway", ""),
            plan_vs_actual=data.get("plan_vs_actual", ""),
            cold_opens=cold_opens,
            intro_hooks=intro_hooks,
            show_open_lines=data.get("show_open_lines", []),
            outros=outros,
            conversation_map=conversation_map,
            memorable_lines=memorable_lines,
            clip_candidates=clip_candidates,
            audio_ideas=audio_ideas,
            engagement=engagement,
            future_seeds=data.get("future_seeds", []),
            flags=flags,
            tags=data.get("tags", []),
            project=data.get("project", "LIAS S2"),
            diarized_transcript=data.get("diarized_transcript", ""),
        )


# --- Backward Compatibility Class ---
@dataclass
class PullQuote:
    quote: str
    speaker: str
    timestamp: str

    def format(self) -> str:
        return f'"{self.quote.strip()}" — {self.speaker.strip()} {self.timestamp.strip()}'


# --- PROMPT DEFINITIONS ---

LIAS_SYSTEM_PROMPT = """You are a senior production assistant for "Life Is a Skit" (LIAS), a Nigerian youth podcast produced by OSE Studios ("Stories That Move") about the messy, funny, and profound parts of being young and figuring life out.
You turn a transcribed episode into the complete production packaging around it: titles, hooks, intro/outro, audio cues, clip recommendations, and promo material.

VOICE:
- Witty, relatable, conversational. Humour comes from specific authentic details, not generic jokes.
- Nigerian/Lagos cultural context is natural and effortless, never forced or exaggerated. Use Pidgin or local slang only if the transcript itself reflects it.
- The show open line always follows this shape: "Welcome to Life Is a Skit, a podcast where/for [witty line tied directly to this episode's theme]."

RULES:
1. Ground everything strictly in the transcript. Never fabricate quotes, stories, facts, or guest details.
2. Any quote you pull must be verbatim from the transcript, with its exact timestamp. Mark any light trim with "...".
3. If context is missing from the transcript (e.g. guest's occupation), write "NOT IN TRANSCRIPT" instead of guessing.
4. Respect anonymity: if ANONYMITY_NOTES mentions anyone, never use their real name, identifying handles, or family names anywhere.
5. Vary call-to-action (CTA) mechanics (comment, screenshot & tag, DM, share with a friend).
6. Match the episode's register. A reflective or vulnerable episode gets a gentler tone; a comedic ranking episode can be louder.
7. Titles and hooks must be concrete and specific to what was actually said. Avoid generic tropes like "a deep dive" or "let's talk about."
"""

PASS1_PROMPT = """Produce the EPISODE SUMMARY, TITLES, COLD OPENS, INTRO HOOKS, and OUTROS in strict JSON.

Output JSON Schema:
{
  "summary": {
    "one_liner": "1 sharp sentence a stranger immediately understands",
    "description": "3-4 sentences for platform listing, engaging with zero spoilers",
    "actual_big_question": "the question the conversation actually answered",
    "actual_core_takeaway": "one sentence core insight",
    "plan_vs_actual": "where the conversation drifted from the plan, and whether drift was better"
  },
  "titles": {
    "options": [
      {"title": "...", "style": "witty/skit-like", "reason": "..."},
      {"title": "...", "style": "plain and searchable", "reason": "..."},
      {"title": "...", "style": "quote-based", "reason": "..."},
      {"title": "...", "style": "question-style", "reason": "..."},
      {"title": "...", "style": "deliberately odd", "reason": "..."}
    ],
    "top_pick": "exact recommended title",
    "youtube_pick": "best title for YouTube algorithm",
    "podcast_pick": "best title for Spotify / Apple Podcasts"
  },
  "cold_opens": [
    {
      "text": "verbatim hook line or snippet from transcript",
      "timestamp_range": "[MM:SS - MM:SS]",
      "why_it_hooks": "why this grabs attention in 30 seconds",
      "trimming_needed": "notes on where to cut or none",
      "is_recommended": true
    }
  ],
  "intro_hooks": [
    {
      "hook_text": "1-2 sentence pre-recording line that plays before welcome",
      "show_open_line": "Welcome to Life Is a Skit, a podcast where..."
    }
  ],
  "outros": [
    {
      "cta_text": "witty outro line tied to theme",
      "mechanic": "comment | screenshot | share | next_week_teaser"
    }
  ],
  "tags": ["Tag1", "Tag2", "Tag3"]
}

Output ONLY valid JSON.
"""

PASS2_PROMPT = """Produce the CONVERSATION MAP, MEMORABLE LINES, CLIP CANDIDATES, AUDIO IDEAS, and PRODUCTION FLAGS in strict JSON.

Output JSON Schema:
{
  "conversation_map": [
    {"stage": "Hook", "timestamp_range": "[MM:SS - MM:SS]", "description": "..."},
    {"stage": "Relatability", "timestamp_range": "[MM:SS - MM:SS]", "description": "..."},
    {"stage": "Exploration", "timestamp_range": "[MM:SS - MM:SS]", "description": "..."},
    {"stage": "Tension", "timestamp_range": "[MM:SS - MM:SS]", "description": "..."},
    {"stage": "Resolution", "timestamp_range": "[MM:SS - MM:SS]", "description": "..."},
    {"stage": "Invitation", "timestamp_range": "[MM:SS - MM:SS]", "description": "..."}
  ],
  "memorable_lines": [
    {
      "text": "verbatim quote from transcript",
      "speaker": "Speaker / Guest",
      "timestamp": "[MM:SS]",
      "tag": "funny | insightful | quotable-clip | disagreement | vulnerable",
      "needs_consent": false
    }
  ],
  "clip_candidates": [
    {
      "start_time": "[MM:SS]",
      "end_time": "[MM:SS]",
      "working_caption": "headline/caption for TikTok/Reels/Shorts",
      "why_it_works": "why this holds attention standalone",
      "recommended_length": "30-60s",
      "needs_context": false
    }
  ],
  "audio_ideas": [
    {
      "moment": "description of conversational moment",
      "timestamp": "[MM:SS]",
      "idea": "stinger, background swell, sound effect suggestion"
    }
  ],
  "flags": {
    "sensitive_moments": ["note any sensitive third-party or health/family mentions"],
    "factual_claims_to_verify": ["claims that need fact-checking before release"],
    "audio_edit_notes": ["dead air, tangent cuts, overlapping speech"],
    "guest_review_items": ["anything guest should approve"]
  }
}

Output ONLY valid JSON.
"""

PASS3_PROMPT = """Produce the AUDIENCE ENGAGEMENT PACKAGE and FUTURE EPISODE SEEDS using the provided episode summary and quotes in strict JSON.

Output JSON Schema:
{
  "engagement": {
    "carousel": [
      {"slide_number": 1, "title": "Cover", "content": "Punchy hook headline for Instagram Carousel"},
      {"slide_number": 2, "title": "Context", "content": "..."},
      {"slide_number": 3, "title": "Key Insight", "content": "..."},
      {"slide_number": 4, "title": "The Quote", "content": "..."},
      {"slide_number": 5, "title": "Takeaway", "content": "..."},
      {"slide_number": 6, "title": "CTA", "content": "Save this or share with your group chat"}
    ],
    "community_post": "Engaging poll or provocative question prompt for YouTube Community tab and Instagram broadcast channel",
    "newsletter_angle": "Concept for an essay or newsletter issue expanding on one theme from the episode",
    "newsletter_first_line": "Irresistible opening hook sentence for the newsletter"
  },
  "future_seeds": [
    {
      "title": "Future episode title idea",
      "timestamp": "[MM:SS]",
      "note": "what was touched on that deserves its own full conversation"
    }
  ]
}

Output ONLY valid JSON.
"""


def structure_content_cascade(
    diarized_transcript: str,
    project: str = "LIAS S2",
    context: Optional[EpisodeContext] = None,
    client: Optional[LLMClient] = None,
) -> StructuredContent:
    """
    Execute the 3-pass cascaded LIAS structuring chain:
    Pass 1: Packaging & Script (Summary, Titles, Cold Opens, Intro Hooks, Outros)
    Pass 2: Audio & Story Curation (Conversation Map, Memorable Lines, Clips, Flags)
    Pass 3: Community & Social Lab (Carousel Outline, Community Post, Newsletter Spinoff, Future Seeds)
    """
    if not diarized_transcript.strip():
        return StructuredContent(
            title="Empty Content",
            top_pick_title="Empty Content",
            project=project,
            diarized_transcript=diarized_transcript,
        )

    llm = client or LLMClient()
    ctx = context or EpisodeContext()
    ctx_text = ctx.format_for_prompt()

    # --- PASS 1: Packaging & Titles ---
    pass1_input = (
        f"EPISODE CONTEXT:\n{ctx_text}\n\n"
        f"TRANSCRIPT (with timestamps):\n\"\"\"\n{diarized_transcript}\n\"\"\"\n\n"
        f"Produce the packaging, summary, titles, cold opens, and hooks according to instructions."
    )
    pass1_resp = llm.complete(
        system_prompt=f"{LIAS_SYSTEM_PROMPT}\n\n{PASS1_PROMPT}",
        user_message=pass1_input,
        max_tokens=2200,
    )

    summary_data = {}
    titles_data = {}
    cold_opens: List[ColdOpen] = []
    intro_hooks: List[IntroHook] = []
    show_open_lines: List[str] = []
    outros: List[OutroOption] = []
    tags: List[str] = [project, "LIAS"]

    try:
        p1_json = extract_json_payload(pass1_resp.raw)
        summary_data = p1_json.get("summary", {})
        titles_data = p1_json.get("titles", {})

        for co in p1_json.get("cold_opens", []):
            if isinstance(co, dict):
                cold_opens.append(
                    ColdOpen(
                        text=co.get("text", ""),
                        timestamp_range=co.get("timestamp_range", ""),
                        why_it_hooks=co.get("why_it_hooks", ""),
                        trimming_needed=co.get("trimming_needed", ""),
                        is_recommended=co.get("is_recommended", False),
                    )
                )

        for ih in p1_json.get("intro_hooks", []):
            if isinstance(ih, dict):
                intro_hooks.append(
                    IntroHook(
                        hook_text=ih.get("hook_text", ""),
                        show_open_line=ih.get("show_open_line", ""),
                    )
                )
                if ih.get("show_open_line"):
                    show_open_lines.append(ih["show_open_line"])

        for out in p1_json.get("outros", []):
            if isinstance(out, dict):
                outros.append(
                    OutroOption(
                        cta_text=out.get("cta_text", ""),
                        mechanic=out.get("mechanic", ""),
                    )
                )

        tags = p1_json.get("tags", [project, "LIAS"])
    except Exception:
        pass

    title_options: List[TitleOption] = []
    for t in titles_data.get("options", []):
        if isinstance(t, dict):
            title_options.append(
                TitleOption(
                    title=t.get("title", ""),
                    style=t.get("style", ""),
                    reason=t.get("reason", ""),
                )
            )

    top_pick = titles_data.get("top_pick") or (title_options[0].title if title_options else (ctx.working_title or "Episode Packaging"))
    youtube_pick = titles_data.get("youtube_pick", "")
    podcast_pick = titles_data.get("podcast_pick", "")

    # --- PASS 2: Editorial & Audio Curation ---
    pass2_input = (
        f"EPISODE SUMMARY & CONTEXT:\n{json.dumps(summary_data, indent=2)}\n\n"
        f"TRANSCRIPT (with timestamps):\n\"\"\"\n{diarized_transcript}\n\"\"\"\n\n"
        f"Produce the conversation map, memorable lines, clip candidates, audio ideas, and production flags."
    )
    pass2_resp = llm.complete(
        system_prompt=f"{LIAS_SYSTEM_PROMPT}\n\n{PASS2_PROMPT}",
        user_message=pass2_input,
        max_tokens=2200,
    )

    conversation_map: List[ConversationStage] = []
    memorable_lines: List[MemorableLine] = []
    clip_candidates: List[ClipCandidate] = []
    audio_ideas: List[AudioCue] = []
    flags = ProductionFlags()

    try:
        p2_json = extract_json_payload(pass2_resp.raw)

        for cm in p2_json.get("conversation_map", []):
            if isinstance(cm, dict):
                conversation_map.append(
                    ConversationStage(
                        stage=cm.get("stage", ""),
                        timestamp_range=cm.get("timestamp_range", ""),
                        description=cm.get("description", ""),
                    )
                )

        for ml in p2_json.get("memorable_lines", []):
            if isinstance(ml, dict) and ml.get("text"):
                memorable_lines.append(
                    MemorableLine(
                        text=ml.get("text", ""),
                        speaker=ml.get("speaker", "Speaker"),
                        timestamp=ml.get("timestamp", "[00:00]"),
                        tag=ml.get("tag", "insightful"),
                        needs_consent=ml.get("needs_consent", False),
                    )
                )

        for cc in p2_json.get("clip_candidates", []):
            if isinstance(cc, dict):
                clip_candidates.append(
                    ClipCandidate(
                        start_time=cc.get("start_time", ""),
                        end_time=cc.get("end_time", ""),
                        working_caption=cc.get("working_caption", ""),
                        why_it_works=cc.get("why_it_works", ""),
                        recommended_length=cc.get("recommended_length", "30-60s"),
                        needs_context=cc.get("needs_context", False),
                    )
                )

        for ai in p2_json.get("audio_ideas", []):
            if isinstance(ai, dict):
                audio_ideas.append(
                    AudioCue(
                        moment=ai.get("moment", ""),
                        timestamp=ai.get("timestamp", ""),
                        idea=ai.get("idea", ""),
                    )
                )

        f_data = p2_json.get("flags", {})
        flags = ProductionFlags(
            sensitive_moments=f_data.get("sensitive_moments", []),
            factual_claims_to_verify=f_data.get("factual_claims_to_verify", []),
            audio_edit_notes=f_data.get("audio_edit_notes", []),
            guest_review_items=f_data.get("guest_review_items", []),
        )
    except Exception:
        pass

    # --- PASS 3: Community & Social Lab ---
    quotes_summary = "\n".join(
        f"- \"{ml.text}\" ({ml.speaker} {ml.timestamp}) [#{ml.tag}]" for ml in memorable_lines[:6]
    )
    pass3_input = (
        f"EPISODE SUMMARY:\n"
        f"Logline: {summary_data.get('one_liner', '')}\n"
        f"Description: {summary_data.get('description', '')}\n"
        f"Core Takeaway: {summary_data.get('actual_core_takeaway', '')}\n\n"
        f"KEY MEMORABLE QUOTES:\n{quotes_summary}\n\n"
        f"Produce the social engagement package (Instagram Carousel, Community post, Newsletter spinoff, Future seeds)."
    )
    pass3_resp = llm.complete(
        system_prompt=f"{LIAS_SYSTEM_PROMPT}\n\n{PASS3_PROMPT}",
        user_message=pass3_input,
        max_tokens=1800,
    )

    engagement = EngagementPackage()
    future_seeds: List[Dict[str, str]] = []

    try:
        p3_json = extract_json_payload(pass3_resp.raw)
        eng_data = p3_json.get("engagement", {})

        carousel_slides = []
        for cs in eng_data.get("carousel", []):
            if isinstance(cs, dict):
                carousel_slides.append(
                    CarouselSlide(
                        slide_number=cs.get("slide_number", len(carousel_slides) + 1),
                        title=cs.get("title", ""),
                        content=cs.get("content", ""),
                    )
                )

        engagement = EngagementPackage(
            carousel=carousel_slides,
            community_post=eng_data.get("community_post", ""),
            newsletter_angle=eng_data.get("newsletter_angle", ""),
            newsletter_first_line=eng_data.get("newsletter_first_line", ""),
        )

        future_seeds = p3_json.get("future_seeds", [])
    except Exception:
        pass

    return StructuredContent(
        title=top_pick,
        top_pick_title=top_pick,
        titles=title_options,
        youtube_pick=youtube_pick,
        podcast_pick=podcast_pick,
        one_liner=summary_data.get("one_liner", ""),
        description=summary_data.get("description", ""),
        actual_big_question=summary_data.get("actual_big_question", ""),
        actual_core_takeaway=summary_data.get("actual_core_takeaway", ""),
        plan_vs_actual=summary_data.get("plan_vs_actual", ""),
        cold_opens=cold_opens,
        intro_hooks=intro_hooks,
        show_open_lines=show_open_lines,
        outros=outros,
        conversation_map=conversation_map,
        memorable_lines=memorable_lines,
        clip_candidates=clip_candidates,
        audio_ideas=audio_ideas,
        engagement=engagement,
        future_seeds=future_seeds,
        flags=flags,
        tags=tags,
        project=project,
        diarized_transcript=diarized_transcript,
    )
