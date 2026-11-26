"""FastAPI application for Mindnotes Local Web UI."""

from __future__ import annotations

import asyncio
import json
import os
import queue
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from mindnotes.config import OUTPUT_DIR, load_config
from mindnotes.notion.client import NotionSyncClient
from mindnotes.pipeline import process_audio
from mindnotes.storage.cache import load_run_cache
from mindnotes.structuring.content import EpisodeContext, StructuredContent

app = FastAPI(title="Mindnotes by OSE Studios")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static assets for OSE Studios branding
static_dir = Path(__file__).parent / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

# In-memory job state store
JOBS: Dict[str, Dict[str, Any]] = {}
JOB_QUEUES: Dict[str, queue.Queue] = {}


def run_pipeline_task(
    job_id: str,
    temp_file: Path,
    mode: str,
    profile: str,
    project: Optional[str],
    speaker_names: Optional[List[str]],
    skip_diarization: bool = False,
    context: Optional[EpisodeContext] = None,
):
    """Background worker running the pipeline and dispatching SSE events."""
    q = JOB_QUEUES[job_id]

    def progress_callback(step: str, pct: float):
        q.put({"type": "progress", "step": step, "percent": int(pct * 100)})

    try:
        q.put({"type": "progress", "step": "starting", "percent": 5})
        result = process_audio(
            file_path=temp_file,
            mode=mode,
            model_profile=profile,
            project=project,
            speaker_names=speaker_names,
            move_file=False,
            progress_callback=progress_callback,
            skip_diarization=skip_diarization,
            context=context,
        )
        JOBS[job_id]["status"] = "completed"
        JOBS[job_id]["result"] = result
        q.put({"type": "completed", "result": result})
    except Exception as e:
        JOBS[job_id]["status"] = "failed"
        JOBS[job_id]["error"] = str(e)
        q.put({"type": "error", "message": str(e)})
    finally:
        try:
            if temp_file.exists():
                temp_file.unlink()
        except Exception:
            pass


@app.get("/", response_class=HTMLResponse)
def serve_index():
    """Serve the single-page application."""
    html_path = Path(__file__).parent / "templates" / "index.html"
    if not html_path.exists():
        raise HTTPException(status_code=404, detail="Template not found")
    return HTMLResponse(content=html_path.read_text(encoding="utf-8"))


@app.post("/api/upload")
async def upload_audio(
    file: UploadFile = File(...),
    mode: str = Form("notes"),
    profile: str = Form("fast"),
    project: str = Form("Other"),
    speakers: str = Form(""),
    skip_diarization: bool = Form(False),
    working_title: str = Form(""),
    format: str = Form("discussion"),
    big_question: str = Form(""),
    core_takeaway: str = Form(""),
    audience: str = Form(""),
    anonymity_notes: str = Form(""),
):
    """Upload an audio file and initiate transcription in background."""
    job_id = str(uuid.uuid4())[:8]

    temp_dir = Path(tempfile.gettempdir()) / "mindnotes_ui"
    temp_dir.mkdir(parents=True, exist_ok=True)
    temp_path = temp_dir / f"{job_id}_{file.filename}"

    with open(temp_path, "wb") as f:
        content = await file.read()
        f.write(content)

    speaker_list = [s.strip() for s in speakers.split(",") if s.strip()] if speakers else None

    context = None
    if mode == "content":
        context = EpisodeContext(
            working_title=working_title,
            format=format,
            big_question=big_question,
            core_takeaway=core_takeaway,
            audience=audience,
            anonymity_notes=anonymity_notes,
        )

    JOBS[job_id] = {
        "status": "processing",
        "filename": file.filename,
        "mode": mode,
        "profile": profile,
        "project": project,
        "skip_diarization": skip_diarization,
        "context": context,
        "result": None,
        "error": None,
    }
    JOB_QUEUES[job_id] = queue.Queue()

    # Launch background thread
    t = threading.Thread(
        target=run_pipeline_task,
        args=(job_id, temp_path, mode, profile, project, speaker_list, skip_diarization, context),
        daemon=True,
    )
    t.start()

    return {"job_id": job_id, "status": "processing"}


@app.post("/api/resync")
async def resync_notion(payload: Dict[str, Any]):
    """
    Re-sync edited packaging back to Notion and update local cache.
    """
    job_id = payload.get("job_id")
    page_id = payload.get("page_id")
    edited_data = payload.get("data", {})
    edited_title = payload.get("title")

    if not page_id:
        if job_id and job_id in JOBS and JOBS[job_id].get("result"):
            page_id = JOBS[job_id]["result"].get("notion_page_id")
        if not page_id and job_id:
            for p in OUTPUT_DIR.glob(f"*{job_id}*.json"):
                try:
                    cdata = json.loads(p.read_text(encoding="utf-8"))
                    page_id = cdata.get("notion_page_id")
                    if page_id:
                        break
                except Exception:
                    pass

    if not page_id:
        raise HTTPException(
            status_code=400,
            detail="Notion Page ID not found. Ensure the page was synced to Notion first, or configure NOTION_CONTENT_DB_ID.",
        )

    try:
        content_obj = StructuredContent.from_dict(edited_data)
        if edited_title:
            content_obj.title = edited_title
            content_obj.top_pick_title = edited_title

        client = NotionSyncClient()
        res = client.resync_content_entry(page_id=page_id, content=content_obj, title=edited_title)

        # Update local cache JSON record if present
        if job_id:
            for p in OUTPUT_DIR.glob(f"*{job_id}*.json"):
                try:
                    cdata = json.loads(p.read_text(encoding="utf-8"))
                    cdata["title"] = content_obj.title
                    cdata["structured_data"] = content_obj.to_dict()
                    p.write_text(json.dumps(cdata, indent=2, ensure_ascii=False), encoding="utf-8")
                except Exception:
                    pass

        return {"success": True, "page_id": page_id, "url": res.get("url")}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/progress/{job_id}")
async def sse_progress(job_id: str):
    """Server-Sent Events endpoint streaming progress to UI."""
    if job_id not in JOB_QUEUES:
        raise HTTPException(status_code=404, detail="Job not found")

    q = JOB_QUEUES[job_id]

    async def event_generator():
        while True:
            try:
                # Poll queue without blocking the event loop
                event = q.get_nowait()
                yield f"data: {json.dumps(event)}\n\n"
                if event.get("type") in ("completed", "error"):
                    break
            except queue.Empty:
                await asyncio.sleep(0.3)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.get("/api/result/{job_id}")
async def get_result(job_id: str):
    """Retrieve result for a completed job."""
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    if job.get("result") and job["result"].get("cache_file"):
        cache_p = Path(job["result"]["cache_file"])
        if cache_p.exists():
            data = load_run_cache(cache_p)
            return {"job_id": job_id, "data": data, "meta": job["result"]}

    return job


@app.get("/api/history")
def get_history():
    """Return recent transcription runs from output cache."""
    runs = []
    if OUTPUT_DIR.exists():
        for p in sorted(OUTPUT_DIR.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)[:15]:
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                runs.append({
                    "id": data.get("id"),
                    "title": data.get("title"),
                    "mode": data.get("mode"),
                    "timestamp": data.get("timestamp"),
                    "synced": data.get("synced", False),
                    "notion_url": data.get("notion_url"),
                    "duration": data.get("duration_seconds", 0),
                })
            except Exception:
                pass
    return {"runs": runs}
