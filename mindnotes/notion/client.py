"""Notion API integration client."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from mindnotes.config import load_config
from mindnotes.notion.blocks import (
    make_bullet_block,
    make_callout_block,
    make_divider_block,
    make_heading_block,
    make_paragraph_block,
    make_quote_block,
    make_rich_text,
    make_toggle_block,
    markdown_to_notion_blocks,
)
from mindnotes.structuring.content import StructuredContent
from mindnotes.structuring.notes import StructuredNote


class NotionIntegrationError(Exception):
    """Raised on Notion API connection or schema failure."""
    pass


class NotionSyncClient:
    """Client for writing structured notes to Notion databases."""

    def __init__(self, token: Optional[str] = None):
        load_config()
        self.token = token or os.getenv("NOTION_API_KEY")
        if not self.token:
            raise NotionIntegrationError(
                "NOTION_API_KEY is not set. Set it in ~/Mindnotes/.env or run 'mindnotes setup'."
            )
        try:
            from notion_client import Client
            self.client = Client(auth=self.token)
        except ImportError:
            raise NotionIntegrationError(
                "notion-client is not installed. Run 'pip install notion-client'."
            )

    def _get_database_properties(self, db_meta: Dict[str, Any]) -> Dict[str, Any]:
        """Extract properties from database metadata or associated data source."""
        props = db_meta.get("properties")
        if props:
            return props

        # Support Notion API v2025+ data_sources
        data_sources = db_meta.get("data_sources")
        if data_sources and isinstance(data_sources, list) and len(data_sources) > 0:
            ds_id = data_sources[0].get("id")
            if ds_id and hasattr(self.client, "data_sources"):
                try:
                    ds_meta = self.client.data_sources.retrieve(ds_id)
                    return ds_meta.get("properties", {})
                except Exception:
                    pass

        return {}

    def test_connection(self) -> Dict[str, Any]:
        """Verify Notion token validity and database schema accessibility."""
        config = load_config()
        results: Dict[str, Any] = {
            "authenticated": False,
            "bot_user": None,
            "notes_db": {"id": config.get("notion", {}).get("notes_db_id"), "valid": False, "error": None},
            "content_db": {"id": config.get("notion", {}).get("content_db_id"), "valid": False, "error": None},
        }

        try:
            bot_info = self.client.users.me()
            results["authenticated"] = True
            results["bot_user"] = bot_info.get("name") or bot_info.get("id")
        except Exception as e:
            results["error"] = f"Failed to authenticate with Notion: {e}"
            return results

        notes_db_id = results["notes_db"]["id"]
        if notes_db_id:
            try:
                db_info = self.client.databases.retrieve(database_id=notes_db_id)
                props = self._get_database_properties(db_info)
                results["notes_db"]["valid"] = True
                results["notes_db"]["title"] = db_info.get("title", [{}])[0].get("plain_text", "Untitled")
                results["notes_db"]["properties"] = list(props.keys())
            except Exception as e:
                results["notes_db"]["error"] = str(e)
        else:
            results["notes_db"]["error"] = "NOTION_NOTES_DB_ID not configured."

        content_db_id = results["content_db"]["id"]
        if content_db_id:
            try:
                db_info = self.client.databases.retrieve(database_id=content_db_id)
                props = self._get_database_properties(db_info)
                results["content_db"]["valid"] = True
                results["content_db"]["title"] = db_info.get("title", [{}])[0].get("plain_text", "Untitled")
                results["content_db"]["properties"] = list(props.keys())
            except Exception as e:
                results["content_db"]["error"] = str(e)
        else:
            results["content_db"]["error"] = "NOTION_CONTENT_DB_ID not configured."

        return results

    def push_quick_note(
        self,
        note: StructuredNote,
        source_audio: str,
        database_id: Optional[str] = None,
    ) -> Dict[str, str]:
        """
        Create a new page in the Notion Notes DB for a Quick Note.
        Includes structured body and a collapsible toggle containing verbatim transcript.
        """
        config = load_config()
        db_id = database_id or config.get("notion", {}).get("notes_db_id")
        if not db_id:
            raise NotionIntegrationError(
                "No Notes Database ID provided or configured. Set NOTION_NOTES_DB_ID."
            )

        try:
            db_meta = self.client.databases.retrieve(database_id=db_id)
            existing_props = self._get_database_properties(db_meta)
        except Exception as e:
            raise NotionIntegrationError(f"Could not access Notes DB ({db_id}): {e}")

        # Find title property
        title_prop_name = None
        for prop_name, prop_data in existing_props.items():
            if prop_data.get("type") == "title":
                title_prop_name = prop_name
                break
        if not title_prop_name:
            if "Name" in existing_props:
                title_prop_name = "Name"
            elif "Title" in existing_props:
                title_prop_name = "Title"
            else:
                title_prop_name = "Name"

        properties: Dict[str, Any] = {
            title_prop_name: {
                "title": [{"type": "text", "text": {"content": note.title or "Untitled Note"}}]
            }
        }

        # Multi-select: Tags
        if "Tags" in existing_props and existing_props["Tags"].get("type") == "multi_select":
            properties["Tags"] = {
                "multi_select": [{"name": t} for t in note.tags[:5]]
            }

        # Rich text: Source Audio
        if "Source Audio" in existing_props and existing_props["Source Audio"].get("type") == "rich_text":
            properties["Source Audio"] = {
                "rich_text": make_rich_text(source_audio)
            }

        # Date: Created
        if "Created" in existing_props and existing_props["Created"].get("type") == "date":
            now_iso = datetime.now(timezone.utc).date().isoformat()
            properties["Created"] = {"date": {"start": now_iso}}

        # Status: Status
        if "Status" in existing_props:
            prop_type = existing_props["Status"].get("type")
            if prop_type == "status":
                properties["Status"] = {"status": {"name": "Draft"}}
            elif prop_type == "select":
                properties["Status"] = {"select": {"name": "Draft"}}

        body_blocks = markdown_to_notion_blocks(note.body_markdown)
        toggle_block = make_toggle_block("Full Transcript", note.verbatim_transcript)
        all_blocks = body_blocks + [toggle_block]
        initial_children = all_blocks[:100]

        try:
            page = self.client.pages.create(
                parent={"database_id": db_id},
                properties=properties,
                children=initial_children,
            )
            page_id = page["id"]
            url = page.get("url", f"https://notion.so/{page_id.replace('-', '')}")
            return {"page_id": page_id, "url": url}
        except Exception as e:
            # If status name doesn't match predefined options in user's DB, retry without status
            if "Status" in properties and ("status" in str(e).lower() or "select" in str(e).lower() or "option" in str(e).lower()):
                del properties["Status"]
                try:
                    page = self.client.pages.create(
                        parent={"database_id": db_id},
                        properties=properties,
                        children=initial_children,
                    )
                    page_id = page["id"]
                    url = page.get("url", f"https://notion.so/{page_id.replace('-', '')}")
                    return {"page_id": page_id, "url": url}
                except Exception as inner_e:
                    raise NotionIntegrationError(f"Failed to create Notion page: {inner_e}")
            raise NotionIntegrationError(f"Failed to create Notion page: {e}")

    def push_content_entry(
        self,
        content: StructuredContent,
        source_audio: str,
        project: Optional[str] = None,
        database_id: Optional[str] = None,
    ) -> Dict[str, str]:
        """
        Create a new page in the Notion Content DB for a multi-speaker Content Mode item.
        Includes Show Notes, Pull Quotes, Social Media Ideas, and full Diarized Transcript.
        """
        config = load_config()
        db_id = database_id or config.get("notion", {}).get("content_db_id")
        if not db_id:
            raise NotionIntegrationError(
                "No Content Database ID provided or configured. Set NOTION_CONTENT_DB_ID."
            )

        try:
            db_meta = self.client.databases.retrieve(database_id=db_id)
            existing_props = self._get_database_properties(db_meta)
        except Exception as e:
            raise NotionIntegrationError(f"Could not access Content DB ({db_id}): {e}")

        # Find title property
        title_prop_name = None
        for prop_name, prop_data in existing_props.items():
            if prop_data.get("type") == "title":
                title_prop_name = prop_name
                break
        if not title_prop_name:
            title_prop_name = "Name" if "Name" in existing_props else "Title"

        entry_title = content.top_pick_title or content.title or "Untitled Content"
        properties: Dict[str, Any] = {
            title_prop_name: {
                "title": [{"type": "text", "text": {"content": entry_title}}]
            }
        }

        # Project property
        proj_val = project or content.project or "Other"
        if "Project" in existing_props:
            ptype = existing_props["Project"].get("type")
            if ptype == "select":
                properties["Project"] = {"select": {"name": proj_val}}
            elif ptype == "multi_select":
                properties["Project"] = {"multi_select": [{"name": proj_val}]}
            elif ptype == "rich_text":
                properties["Project"] = {"rich_text": make_rich_text(proj_val)}

        # Tags
        if "Tags" in existing_props and existing_props["Tags"].get("type") == "multi_select":
            properties["Tags"] = {
                "multi_select": [{"name": t} for t in content.tags[:5]]
            }

        # Source Audio / Recording
        source_prop = "Source Audio" if "Source Audio" in existing_props else ("Source" if "Source" in existing_props else None)
        if source_prop and existing_props[source_prop].get("type") == "rich_text":
            properties[source_prop] = {"rich_text": make_rich_text(source_audio)}

        # Date / Created
        date_prop = "Created" if "Created" in existing_props else ("Date" if "Date" in existing_props else None)
        if date_prop and existing_props[date_prop].get("type") == "date":
            now_iso = datetime.now(timezone.utc).date().isoformat()
            properties[date_prop] = {"date": {"start": now_iso}}

        # Status
        if "Status" in existing_props:
            prop_type = existing_props["Status"].get("type")
            if prop_type == "status":
                properties["Status"] = {"status": {"name": "Draft"}}
            elif prop_type == "select":
                properties["Status"] = {"select": {"name": "Draft"}}

        # Build blocks
        blocks = self._build_content_blocks(content)
        initial_children = blocks[:100]

        def _append_subsequent_chunks(pid: str):
            for i in range(100, len(blocks), 100):
                chunk = blocks[i : i + 100]
                self.client.blocks.children.append(block_id=pid, children=chunk)

        try:
            page = self.client.pages.create(
                parent={"database_id": db_id},
                properties=properties,
                children=initial_children,
            )
            page_id = page["id"]
            _append_subsequent_chunks(page_id)
            url = page.get("url", f"https://notion.so/{page_id.replace('-', '')}")
            return {"page_id": page_id, "url": url}
        except Exception as e:
            if "Status" in properties and ("status" in str(e).lower() or "select" in str(e).lower() or "option" in str(e).lower()):
                del properties["Status"]
                try:
                    page = self.client.pages.create(
                        parent={"database_id": db_id},
                        properties=properties,
                        children=initial_children,
                    )
                    page_id = page["id"]
                    _append_subsequent_chunks(page_id)
                    url = page.get("url", f"https://notion.so/{page_id.replace('-', '')}")
                    return {"page_id": page_id, "url": url}
                except Exception as inner_e:
                    raise NotionIntegrationError(f"Failed to create Notion content page: {inner_e}")
            raise NotionIntegrationError(f"Failed to create Notion content page: {e}")

    def resync_content_entry(
        self,
        page_id: str,
        content: StructuredContent,
        title: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Resync an existing Notion Content page with updated StructuredContent.
        Updates page title properties, removes old blocks, and appends fresh LIAS blocks.
        """
        # 1. Update page properties (title)
        target_title = title or content.top_pick_title or content.title or "Untitled Content"
        title_prop_name = None
        try:
            page_meta = self.client.pages.retrieve(page_id=page_id)
            for prop_name, prop_data in page_meta.get("properties", {}).items():
                if prop_data.get("type") == "title":
                    title_prop_name = prop_name
                    break
        except Exception:
            pass

        if not title_prop_name:
            title_prop_name = "Name"

        update_props = {
            title_prop_name: {
                "title": [{"type": "text", "text": {"content": target_title}}]
            }
        }
        try:
            self.client.pages.update(page_id=page_id, properties=update_props)
        except Exception as e:
            if title_prop_name == "Name" and ("property" in str(e).lower() or "validation" in str(e).lower()):
                update_props = {
                    "Title": {
                        "title": [{"type": "text", "text": {"content": target_title}}]
                    }
                }
                try:
                    self.client.pages.update(page_id=page_id, properties=update_props)
                except Exception as inner_e:
                    raise NotionIntegrationError(f"Failed to update page properties ({page_id}): {inner_e}")
            else:
                raise NotionIntegrationError(f"Failed to update page properties ({page_id}): {e}")

        # 2. Retrieve existing child blocks and delete them
        try:
            cursor = None
            while True:
                list_kwargs: Dict[str, Any] = {"block_id": page_id}
                if cursor:
                    list_kwargs["start_cursor"] = cursor
                children_resp = self.client.blocks.children.list(**list_kwargs)
                for child in children_resp.get("results", []):
                    child_id = child.get("id")
                    if child_id:
                        try:
                            self.client.blocks.delete(block_id=child_id)
                        except Exception:
                            pass
                if not children_resp.get("has_more"):
                    break
                cursor = children_resp.get("next_cursor")
        except Exception as e:
            raise NotionIntegrationError(f"Failed to clear existing blocks ({page_id}): {e}")

        # 3. Append freshly updated LIAS packaging blocks in batches of 100
        blocks = self._build_content_blocks(content)
        try:
            for i in range(0, len(blocks), 100):
                chunk = blocks[i : i + 100]
                self.client.blocks.children.append(block_id=page_id, children=chunk)
        except Exception as e:
            raise NotionIntegrationError(f"Failed to append updated blocks ({page_id}): {e}")

        url = f"https://notion.so/{page_id.replace('-', '')}"
        return {"page_id": page_id, "url": url}

    def _build_content_blocks(self, content: StructuredContent) -> List[Dict[str, Any]]:
        """Format all 12 LIAS packaging sections as rich Notion blocks."""
        blocks: List[Dict[str, Any]] = []

        # 1. Callout with Logline if present (emoji "💡")
        if content.one_liner:
            blocks.append(make_callout_block(f"Logline: {content.one_liner}", emoji="💡"))

        # 2. Heading 2 "Episode Overview & Logline"
        overview_blocks: List[Dict[str, Any]] = []
        if content.description:
            overview_blocks.extend(markdown_to_notion_blocks(content.description))
        if content.actual_big_question:
            overview_blocks.append(make_bullet_block(f"The Big Question: {content.actual_big_question}"))
        if content.actual_core_takeaway:
            overview_blocks.append(make_bullet_block(f"Core Takeaway: {content.actual_core_takeaway}"))
        if content.plan_vs_actual:
            overview_blocks.append(make_bullet_block(f"Plan vs. Actual: {content.plan_vs_actual}"))

        if overview_blocks or not content.one_liner:
            blocks.append(make_heading_block("Episode Overview & Logline", level=2))
            blocks.extend(overview_blocks)

        # 3. Heading 2 "Title Options & Packaging"
        if content.top_pick_title or content.youtube_pick or content.podcast_pick or content.titles:
            blocks.append(make_heading_block("Title Options & Packaging", level=2))
            if content.top_pick_title:
                blocks.append(make_callout_block(f"Top Pick: {content.top_pick_title}", emoji="⭐"))
            if content.youtube_pick:
                blocks.append(make_bullet_block(f"Best for YouTube: {content.youtube_pick}"))
            if content.podcast_pick:
                blocks.append(make_bullet_block(f"Best for Podcasts: {content.podcast_pick}"))
            for t in content.titles:
                t_title = getattr(t, "title", None) or (t.get("title") if isinstance(t, dict) else str(t))
                t_style = getattr(t, "style", None) or (t.get("style") if isinstance(t, dict) else "")
                t_reason = getattr(t, "reason", None) or (t.get("reason") if isinstance(t, dict) else "")
                item = f"{t_title}"
                if t_style:
                    item += f" [{t_style}]"
                if t_reason:
                    item += f" — {t_reason}"
                blocks.append(make_bullet_block(item))

        # 4. Heading 2 "Cold Opens & Hooks"
        if content.cold_opens or content.intro_hooks or content.show_open_lines:
            blocks.append(make_heading_block("Cold Opens & Hooks", level=2))
            if content.cold_opens:
                blocks.append(make_heading_block("Cold Open Candidates", level=3))
                for co in content.cold_opens:
                    co_text = getattr(co, "text", None) or (co.get("text") if isinstance(co, dict) else "")
                    co_ts = getattr(co, "timestamp_range", None) or (co.get("timestamp_range") if isinstance(co, dict) else "")
                    co_why = getattr(co, "why_it_hooks", None) or (co.get("why_it_hooks") if isinstance(co, dict) else "")
                    co_rec = getattr(co, "is_recommended", False) or (co.get("is_recommended", False) if isinstance(co, dict) else False)
                    badge = " ⭐ (Recommended)" if co_rec else ""
                    prefix = f"{co_ts}{badge}: " if (co_ts or badge) else ""
                    line = f"{prefix}\"{co_text}\""
                    if co_why:
                        line += f" (Why it hooks: {co_why})"
                    blocks.append(make_bullet_block(line))

            if content.intro_hooks:
                blocks.append(make_heading_block("Pre-Recording Intro Hooks", level=3))
                for ih in content.intro_hooks:
                    hook_text = getattr(ih, "hook_text", None) or (ih.get("hook_text") if isinstance(ih, dict) else str(ih))
                    blocks.append(make_bullet_block(hook_text))

            if content.show_open_lines:
                blocks.append(make_heading_block("Show Open Lines", level=3))
                for sol in content.show_open_lines:
                    blocks.append(make_bullet_block(f"\"{sol}\""))

        # 5. Heading 2 "Outro Call-To-Actions (CTAs)"
        if content.outros:
            blocks.append(make_heading_block("Outro Call-To-Actions (CTAs)", level=2))
            for out in content.outros:
                cta_text = getattr(out, "cta_text", None) or (out.get("cta_text") if isinstance(out, dict) else str(out))
                mechanic = getattr(out, "mechanic", None) or (out.get("mechanic") if isinstance(out, dict) else "")
                prefix = f"[{mechanic.upper()}] " if mechanic else ""
                blocks.append(make_bullet_block(f"{prefix}\"{cta_text}\""))

        # 6. Heading 2 "Story & Conversation Map"
        if content.conversation_map:
            blocks.append(make_heading_block("Story & Conversation Map", level=2))
            for stage in content.conversation_map:
                s_name = getattr(stage, "stage", None) or (stage.get("stage") if isinstance(stage, dict) else "")
                s_ts = getattr(stage, "timestamp_range", None) or (stage.get("timestamp_range") if isinstance(stage, dict) else "")
                s_desc = getattr(stage, "description", None) or (stage.get("description") if isinstance(stage, dict) else "")
                ts_part = f" ({s_ts})" if s_ts else ""
                blocks.append(make_bullet_block(f"{s_name}{ts_part}: {s_desc}"))

        # 7. Heading 2 "Memorable Quotes"
        quotes = content.memorable_lines or getattr(content, "pull_quotes", [])
        if quotes:
            blocks.append(make_heading_block("Memorable Quotes", level=2))
            for q in quotes:
                text_val = (
                    getattr(q, "text", None)
                    or getattr(q, "quote", None)
                    or (q.get("text") if isinstance(q, dict) else None)
                    or (q.get("quote") if isinstance(q, dict) else str(q))
                )
                speaker_val = getattr(q, "speaker", None) or (q.get("speaker") if isinstance(q, dict) else "")
                ts_val = getattr(q, "timestamp", None) or (q.get("timestamp") if isinstance(q, dict) else "")
                tag_val = getattr(q, "tag", None) or (q.get("tag") if isinstance(q, dict) else "")
                needs_consent = getattr(q, "needs_consent", False) or (q.get("needs_consent", False) if isinstance(q, dict) else False)

                quote_text = f'"{text_val}"'
                attribution = f"— {speaker_val}" if speaker_val else ""
                if ts_val:
                    attribution += f" {ts_val}"
                if tag_val:
                    attribution += f" #{tag_val}"
                if needs_consent:
                    attribution += " (Requires Consent)"
                if attribution:
                    quote_text += f"\n{attribution}"
                blocks.append(make_quote_block(quote_text.strip()))

        # 8. Heading 2 "Short-Form Clip Candidates"
        if content.clip_candidates:
            blocks.append(make_heading_block("Short-Form Clip Candidates", level=2))
            for c in content.clip_candidates:
                st = getattr(c, "start_time", None) or (c.get("start_time") if isinstance(c, dict) else "")
                et = getattr(c, "end_time", None) or (c.get("end_time") if isinstance(c, dict) else "")
                cap = getattr(c, "working_caption", None) or (c.get("working_caption") if isinstance(c, dict) else "")
                why = getattr(c, "why_it_works", None) or (c.get("why_it_works") if isinstance(c, dict) else "")
                rec_len = getattr(c, "recommended_length", "") or (c.get("recommended_length", "") if isinstance(c, dict) else "")
                ctx = getattr(c, "needs_context", False) or (c.get("needs_context", False) if isinstance(c, dict) else False)

                time_part = f"[{st} - {et}]" if (st or et) else ""
                len_part = f" ({rec_len})" if rec_len else ""
                ctx_part = " [Needs Context]" if ctx else ""
                header = f"{time_part}{len_part}{ctx_part}".strip()
                line = f"{header}: {cap}" if header else cap
                if why:
                    line += f" (Why: {why})"
                blocks.append(make_bullet_block(line))

        # 9. Heading 2 "Social Media & Community Lab"
        if content.engagement:
            eng = content.engagement
            comm_post = getattr(eng, "community_post", None) or (eng.get("community_post") if isinstance(eng, dict) else "")
            news_angle = getattr(eng, "newsletter_angle", None) or (eng.get("newsletter_angle") if isinstance(eng, dict) else "")
            news_first = getattr(eng, "newsletter_first_line", None) or (eng.get("newsletter_first_line") if isinstance(eng, dict) else "")
            carousel = getattr(eng, "carousel", None) or (eng.get("carousel") if isinstance(eng, dict) else [])

            if comm_post or news_angle or news_first or carousel:
                blocks.append(make_heading_block("Social Media & Community Lab", level=2))
                if comm_post:
                    blocks.append(make_heading_block("YouTube & Instagram Community Post", level=3))
                    blocks.extend(markdown_to_notion_blocks(comm_post))
                if news_angle or news_first:
                    blocks.append(make_heading_block("Newsletter Angle", level=3))
                    if news_first:
                        blocks.append(make_quote_block(f"\"{news_first}\""))
                    if news_angle:
                        blocks.extend(markdown_to_notion_blocks(news_angle))
                if carousel:
                    blocks.append(make_heading_block("Instagram Carousel Outline", level=3))
                    for s in carousel:
                        s_num = getattr(s, "slide_number", None) or (s.get("slide_number") if isinstance(s, dict) else "")
                        s_title = getattr(s, "title", None) or (s.get("title") if isinstance(s, dict) else "")
                        s_content = getattr(s, "content", None) or (s.get("content") if isinstance(s, dict) else "")
                        num_part = f"Slide {s_num}" if s_num else "Slide"
                        title_part = f" ({s_title})" if s_title else ""
                        blocks.append(make_bullet_block(f"{num_part}{title_part}: {s_content}"))

        # 10. Heading 2 "Future Episode Seeds"
        if content.future_seeds:
            blocks.append(make_heading_block("Future Episode Seeds", level=2))
            for fs in content.future_seeds:
                fs_title = getattr(fs, "title", None) or (fs.get("title", "Idea") if isinstance(fs, dict) else str(fs))
                fs_ts = getattr(fs, "timestamp", None) or (fs.get("timestamp", "") if isinstance(fs, dict) else "")
                fs_note = getattr(fs, "note", None) or (fs.get("note", "") if isinstance(fs, dict) else "")
                ts_part = f" ({fs_ts})" if fs_ts else ""
                note_part = f": {fs_note}" if fs_note else ""
                blocks.append(make_bullet_block(f"{fs_title}{ts_part}{note_part}"))

        # 11. Heading 2 "Production Flags & Editorial Notes"
        if content.flags:
            flg = content.flags
            sensitive = getattr(flg, "sensitive_moments", None) or (flg.get("sensitive_moments") if isinstance(flg, dict) else [])
            facts = getattr(flg, "factual_claims_to_verify", None) or (flg.get("factual_claims_to_verify") if isinstance(flg, dict) else [])
            audio_notes = getattr(flg, "audio_edit_notes", None) or (flg.get("audio_edit_notes") if isinstance(flg, dict) else [])
            guest_notes = getattr(flg, "guest_review_items", None) or (flg.get("guest_review_items") if isinstance(flg, dict) else [])

            if any([sensitive, facts, audio_notes, guest_notes]):
                blocks.append(make_heading_block("Production Flags & Editorial Notes", level=2))
                if sensitive:
                    blocks.append(make_bullet_block(f"Sensitive Moments: {', '.join(sensitive)}"))
                if facts:
                    blocks.append(make_bullet_block(f"Fact Check / Verify: {', '.join(facts)}"))
                if audio_notes:
                    blocks.append(make_bullet_block(f"Audio Edit Cues: {', '.join(audio_notes)}"))
                if guest_notes:
                    blocks.append(make_bullet_block(f"Guest Review: {', '.join(guest_notes)}"))

        # 12. Full Transcript Toggle
        blocks.append(make_divider_block())
        transcript = content.diarized_transcript or "No transcript available."
        blocks.append(make_toggle_block("Full Transcript", transcript))

        return blocks
