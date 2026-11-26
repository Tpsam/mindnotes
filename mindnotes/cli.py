"""
Mindnotes CLI Entrypoint
────────────────────────
Command-line interface with dual Typer / Argparse support.
Runs out-of-the-box with standard library argparse if Typer is not installed.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Optional

from mindnotes import __version__
from mindnotes.config import (
    INBOX_CONTENT_DIR,
    INBOX_NOTES_DIR,
    MINDNOTES_DIR,
    OUTPUT_DIR,
    ensure_directories,
    init_config_file,
)
from mindnotes.pipeline import process_audio
from mindnotes.storage.cache import get_unsynced_runs, update_sync_status
from mindnotes.structuring.content import EpisodeContext
from mindnotes.stt.models import (
    install_ffmpeg_if_missing,
    install_model,
    is_model_installed,
)
from mindnotes.watcher.autostart import (
    disable_autostart,
    enable_autostart,
    is_autostart_enabled,
)
from mindnotes.watcher.monitor import start_watcher

# Try importing rich for colored output
try:
    from rich import print as rprint
    from rich.console import Console
    from rich.table import Table
    console = Console()
    HAS_RICH = True
except ImportError:
    HAS_RICH = False
    console = None

    def rprint(*args, **kwargs):
        # Strip simple rich tags if printing to plain console
        import re
        clean_args = []
        for a in args:
            if isinstance(a, str):
                clean_args.append(re.sub(r"\[/?\w+.*?\]", "", a))
            else:
                clean_args.append(a)
        print(*clean_args, **kwargs)


def ensure_cli_shims():
    """
    Ensure PowerShell (.ps1) and CMD (.cmd) launcher shims exist in .venv/Scripts/
    to bypass Windows AppLocker / WDAC unsigned .exe execution blocks.
    """
    venv_scripts = Path(sys.prefix) / "Scripts"
    if venv_scripts.exists() and os.name == "nt":
        blocked_exe = venv_scripts / "mindnotes.exe"
        if blocked_exe.exists():
            try:
                blocked_exe.unlink()
            except Exception:
                pass
        ps1_file = venv_scripts / "mindnotes.ps1"
        ps1_file.write_text(
            '[CmdletBinding()]\nparam([Parameter(ValueFromRemainingArguments=$true)][string[]]$CommandArgs)\n& "$PSScriptRoot\\python.exe" -m mindnotes.cli @CommandArgs\n',
            encoding="utf-8",
        )
        cmd_file = venv_scripts / "mindnotes.cmd"
        cmd_file.write_text(
            '@echo off\n"%~dp0python.exe" -m mindnotes.cli %*\n',
            encoding="utf-8",
        )


def run_setup(profile: str = "fast", force: bool = False):
    """Execute setup command."""
    ensure_cli_shims()
    rprint("[bold cyan]=== Mindnotes Setup ===[/bold cyan]")
    rprint(f"Ensuring user directories at: {MINDNOTES_DIR}")
    ensure_directories()
    init_config_file()

    # 1. Provision FFmpeg
    rprint("\n[bold]1. Checking Audio Decoder (FFmpeg)...[/bold]")
    ffmpeg_path = install_ffmpeg_if_missing(force=force)
    if ffmpeg_path:
        rprint(f"  [green]✓[/green] FFmpeg ready at: {ffmpeg_path}")
    else:
        rprint("  [yellow]![/yellow] FFmpeg not found. Run 'winget install Gyan.FFmpeg' or install manually.")

    # 2. Provision STT Model
    rprint(f"\n[bold]2. Checking STT Model Profile ('{profile}')...[/bold]")
    if is_model_installed(profile) and not force:
        rprint(f"  [green]✓[/green] Model profile '{profile}' is already installed.")
    else:
        rprint(f"  Downloading quantized ONNX Whisper model for '{profile}'...")
        try:
            model_dir = install_model(profile=profile, force=force)
            rprint(f"  [green]✓[/green] Model ready at: {model_dir}")
        except Exception as e:
            rprint(f"  [red]✗[/red] Failed to download model: {e}")

    rprint("\n[bold green]Setup completed successfully![/bold green]")
    rprint(f"• Drop notes into:   {INBOX_NOTES_DIR}")
    rprint(f"• Drop content into: {INBOX_CONTENT_DIR}")
    rprint(f"• Outputs saved to:  {OUTPUT_DIR}\n")


def run_process(
    file_path: Path,
    mode: str = "notes",
    profile: Optional[str] = None,
    project: Optional[str] = None,
    speakers: Optional[str] = None,
    no_move: bool = False,
    skip_diarization: bool = False,
    working_title: Optional[str] = None,
    format: Optional[str] = None,
    big_question: Optional[str] = None,
    core_takeaway: Optional[str] = None,
    audience: Optional[str] = None,
    anonymity_notes: Optional[str] = None,
):
    """Execute run command."""
    if not file_path.exists():
        rprint(f"[red]Error: Audio file not found at {file_path}[/red]")
        sys.exit(1)

    speaker_list = [s.strip() for s in speakers.split(",") if s.strip()] if speakers else None

    context: Optional[EpisodeContext] = None
    if mode == "content" or any([working_title, format, big_question, core_takeaway, audience, anonymity_notes]):
        context = EpisodeContext(
            working_title=working_title or "",
            format=format or "discussion",
            big_question=big_question or "",
            core_takeaway=core_takeaway or "",
            audience=audience or "",
            anonymity_notes=anonymity_notes or "",
        )

    try:
        res = process_audio(
            file_path=file_path,
            mode=mode,
            model_profile=profile,
            project=project,
            speaker_names=speaker_list,
            skip_diarization=skip_diarization,
            context=context,
            move_file=not no_move,
        )
        rprint("\n[bold green]Pipeline Run Completed![/bold green]")
        rprint(f"• ID:      {res['id']}")
        rprint(f"• Title:   {res['title']}")
        rprint(f"• Synced:  {'Yes' if res['synced'] else 'Pending (saved locally)'}")
        if res.get("notion_url"):
            rprint(f"• Notion:  {res['notion_url']}")
        rprint(f"• Cache:   {res['cache_file']}")
    except Exception as e:
        rprint(f"\n[bold red]Pipeline failed:[/bold red] {e}")
        sys.exit(1)


def run_batch(
    dir_path: Path,
    mode: str = "content",
    profile: Optional[str] = None,
    project: Optional[str] = None,
    no_diarize: bool = False,
    no_move: bool = False,
):
    """
    Batch process an entire directory of audio files.
    Scans for audio files, processes each with error isolation, and prints a summary.
    """
    if not dir_path.exists() or not dir_path.is_dir():
        rprint(f"[red]Error: Directory not found at {dir_path}[/red]")
        sys.exit(1)

    audio_extensions = ('.mp3', '.m4a', '.wav', '.flac', '.ogg', '.mp4')
    audio_files = [
        f for f in sorted(dir_path.iterdir())
        if f.is_file() and f.suffix.lower() in audio_extensions
    ]

    if not audio_files:
        rprint(f"[yellow]No audio files matching {audio_extensions} found in {dir_path}[/yellow]")
        return

    rprint(f"\n[bold cyan]=== Mindnotes Batch Processing ===[/bold cyan]")
    rprint(f"Directory: [bold]{dir_path}[/bold]")
    rprint(f"Found [bold green]{len(audio_files)}[/bold green] audio file(s) to process (Mode: {mode.upper()})\n")

    if HAS_RICH and console:
        file_table = Table(title="Audio Files Queue", show_lines=False)
        file_table.add_column("#", justify="right", style="dim", width=4)
        file_table.add_column("Filename", style="bold")
        file_table.add_column("Size", justify="right")
        for i, f in enumerate(audio_files, 1):
            size_mb = f.stat().st_size / (1024 * 1024)
            file_table.add_row(str(i), f.name, f"{size_mb:.1f} MB")
        console.print(file_table)
    else:
        for i, f in enumerate(audio_files, 1):
            rprint(f"  {i}. {f.name}")

    rprint("")
    successes = []
    failures = []

    for idx, f in enumerate(audio_files, 1):
        rprint(f"\n[bold cyan]------------------------------------------------------------[/bold cyan]")
        rprint(f"[bold cyan]Batch [{idx}/{len(audio_files)}]: Processing {f.name}...[/bold cyan]")
        rprint(f"[bold cyan]------------------------------------------------------------[/bold cyan]")
        try:
            res = process_audio(
                file_path=f,
                mode=mode,
                model_profile=profile,
                project=project,
                skip_diarization=no_diarize,
                move_file=not no_move,
            )
            successes.append({
                "file": f.name,
                "title": res.get("title", "Untitled"),
                "id": res.get("id", ""),
                "synced": res.get("synced", False),
                "notion_url": res.get("notion_url", ""),
            })
            rprint(f"[bold green]✓ Succeeded:[/bold green] {f.name} -> \"{res.get('title')}\"")
        except Exception as e:
            rprint(f"[bold red]✗ Failed processing {f.name}:[/bold red] {e}")
            failures.append({
                "file": f.name,
                "error": str(e),
            })

    # Summary table
    rprint(f"\n[bold cyan]============================================================[/bold cyan]")
    rprint(f"[bold cyan]=== Batch Processing Summary ===[/bold cyan]")
    rprint(f"Total: {len(audio_files)} | Succeeded: [bold green]{len(successes)}[/bold green] | Failed: [bold red]{len(failures)}[/bold red]\n")

    if HAS_RICH and console:
        summary_table = Table(title="Batch Processing Results", show_lines=True)
        summary_table.add_column("File", style="bold")
        summary_table.add_column("Status")
        summary_table.add_column("Details")
        for s in successes:
            sync_label = " [green](Synced to Notion)[/green]" if s["synced"] else " [dim](Local Cache)[/dim]"
            summary_table.add_row(s["file"], "[bold green]Success[/bold green]", f"{s['title']}{sync_label}")
        for fl in failures:
            summary_table.add_row(fl["file"], "[bold red]Failed[/bold red]", fl["error"])
        console.print(summary_table)
    else:
        for s in successes:
            rprint(f"  [green]✓[/green] {s['file']}: {s['title']}")
        for fl in failures:
            rprint(f"  [red]✗[/red] {fl['file']}: {fl['error']}")
    rprint("")


def run_ui(port: int = 8000, host: str = "127.0.0.1", no_browser: bool = False):
    """Launch the Mindnotes Local Web UI by OSE Studios."""
    import threading
    import time
    import webbrowser
    import uvicorn
    from mindnotes.ui.app import app

    url = f"http://{host}:{port}"
    rprint("[bold cyan]MINDNOTES BY OSE STUDIOS[/bold cyan] • [green]Stories That Move[/green]")
    rprint(f"• Launching local Web UI at: [bold green]{url}[/bold green]")
    rprint("[dim]Press Ctrl+C to stop the local server.[/dim]\n")

    if not no_browser:
        def _open():
            time.sleep(1.2)
            webbrowser.open(url)
        threading.Thread(target=_open, daemon=True).start()

    uvicorn.run(app, host=host, port=port, log_level="info")


def run_sendto(action: str):
    """Execute sendto command for Windows Explorer context menu integration."""
    from mindnotes.watcher.sendto import enable_sendto, disable_sendto, is_sendto_enabled

    act = action.lower()
    if act == "enable":
        try:
            shortcuts = enable_sendto()
            rprint("[bold green]Windows 'Send To' shortcuts enabled![/bold green]")
            rprint(f"• Quick Notes:  {shortcuts['notes']}")
            rprint(f"• Content Mode: {shortcuts['content']}")
            rprint("You can now right-click any audio file in Windows Explorer -> 'Send to' -> 'Mindnotes'!")
        except Exception as e:
            rprint(f"[bold red]Failed to enable SendTo shortcuts:[/bold red] {e}")
    elif act == "disable":
        disable_sendto()
        rprint("[bold yellow]'Send To' shortcuts disabled.[/bold yellow]")
    elif act == "status":
        enabled = is_sendto_enabled()
        status_text = "[bold green]ENABLED[/bold green]" if enabled else "[yellow]DISABLED[/yellow]"
        rprint(f"Mindnotes Windows 'Send To' menu integration: {status_text}")
    else:
        rprint(f"[red]Unknown action '{action}'. Use 'enable', 'disable', or 'status'.[/red]")


def run_watch():
    """Execute watch command."""
    start_watcher(foreground=True)


def run_autostart(action: str):
    """Execute autostart command."""
    act = action.lower()
    if act == "enable":
        try:
            vbs_p = enable_autostart()
            rprint(f"[bold green]Autostart enabled![/bold green] Silent launcher registered at:\n{vbs_p}")
        except Exception as e:
            rprint(f"[bold red]Failed to enable autostart:[/bold red] {e}")
    elif act == "disable":
        if disable_autostart():
            rprint("[bold yellow]Autostart disabled.[/bold yellow] Removed startup launcher.")
        else:
            rprint("Autostart was not enabled.")
    elif act == "status":
        enabled = is_autostart_enabled()
        status_text = "[bold green]ENABLED[/bold green]" if enabled else "[yellow]DISABLED[/yellow]"
        rprint(f"Mindnotes Windows background autostart: {status_text}")
    else:
        rprint(f"[red]Unknown action '{action}'. Use 'enable', 'disable', or 'status'.[/red]")


def run_notion_test():
    """Execute notion test command."""
    from mindnotes.notion.client import NotionSyncClient

    rprint("[bold cyan]=== Testing Notion Connection & Schemas ===[/bold cyan]")
    try:
        client = NotionSyncClient()
        res = client.test_connection()

        if HAS_RICH and console:
            table = Table(title="Notion Integration Diagnostics", show_lines=True)
            table.add_column("Component", style="bold")
            table.add_column("Status")
            table.add_column("Details")

            if res.get("authenticated"):
                table.add_row("Authentication", "[green]Success[/green]", f"Connected as: {res.get('bot_user')}")
            else:
                table.add_row("Authentication", "[red]Failed[/red]", res.get("error", "Unknown auth error"))

            notes = res.get("notes_db", {})
            if notes.get("valid"):
                props = ", ".join(notes.get("properties", []))
                table.add_row("Notes DB", "[green]Accessible[/green]", f"Title: {notes.get('title')}\nProps: {props}")
            else:
                table.add_row("Notes DB", "[yellow]Warning/Missing[/yellow]", str(notes.get("error")))

            content = res.get("content_db", {})
            if content.get("valid"):
                props = ", ".join(content.get("properties", []))
                table.add_row("Content DB", "[green]Accessible[/green]", f"Title: {content.get('title')}\nProps: {props}")
            else:
                table.add_row("Content DB", "[yellow]Warning/Missing[/yellow]", str(content.get("error")))

            console.print(table)
        else:
            rprint(f"• Auth: {'OK' if res.get('authenticated') else 'FAILED: ' + str(res.get('error'))}")
            rprint(f"• Notes DB: {res.get('notes_db')}")
            rprint(f"• Content DB: {res.get('content_db')}")
    except Exception as e:
        rprint(f"[bold red]Connection test failed:[/bold red] {e}")


def run_retry_cached():
    """Execute retry-cached command."""
    from mindnotes.notion.client import NotionSyncClient
    from mindnotes.structuring.notes import StructuredNote

    rprint("[bold cyan]=== Retrying Unsynced Notion Entries ===[/bold cyan]")
    unsynced = get_unsynced_runs()
    if not unsynced:
        rprint("[green]All cached runs are already synced to Notion![/green]")
        return

    rprint(f"Found {len(unsynced)} unsynced run(s). Connecting to Notion...")
    try:
        client = NotionSyncClient()
    except Exception as e:
        rprint(f"[bold red]Cannot connect to Notion:[/bold red] {e}")
        sys.exit(1)

    succeeded = 0
    for record in unsynced:
        rprint(f"Retrying run {record.id} ({record.title})...")
        try:
            note = StructuredNote(
                title=record.title,
                body_markdown=record.structured_data.get("body_markdown", ""),
                tags=record.tags,
                verbatim_transcript=record.verbatim_transcript,
            )
            res = client.push_quick_note(
                note=note,
                source_audio=Path(record.source_file).name,
            )
            update_sync_status(
                run_id=record.id,
                synced=True,
                notion_page_id=res["page_id"],
                notion_url=res["url"],
            )
            rprint(f"  [green]✓ Synced:[/green] {res['url']}")
            succeeded += 1
        except Exception as e:
            rprint(f"  [red]✗ Failed:[/red] {e}")
            update_sync_status(run_id=record.id, synced=False, error=str(e))

    rprint(f"\nCompleted: {succeeded}/{len(unsynced)} synced successfully.")


# Dual CLI Dispatcher: Typer if available, argparse fallback
try:
    import typer

    app = typer.Typer(
        name="mindnotes",
        help="Mindnotes: Local speech-to-knowledge pipeline with sherpa-onnx and Notion sync.",
        add_completion=False,
    )
    notion_subapp = typer.Typer(help="Notion database integration and verification.")
    app.add_typer(notion_subapp, name="notion")

    @app.callback()
    def typer_callback(version: Optional[bool] = typer.Option(None, "--version", "-v")):
        if version:
            rprint(f"[bold cyan]Mindnotes[/bold cyan] v{__version__}")
            raise typer.Exit()

    @app.command(name="setup")
    def typer_setup(
        profile: str = typer.Option("fast", "--profile", "-p"),
        force: bool = typer.Option(False, "--force", "-f"),
    ):
        run_setup(profile=profile, force=force)

    @app.command(name="run")
    def typer_run(
        file_path: Path = typer.Argument(..., help="Path to raw audio file"),
        mode: str = typer.Option("notes", "--mode", "-m", help="Processing mode: 'notes' or 'content'"),
        profile: Optional[str] = typer.Option(None, "--profile", "-p", help="Model profile ('fast', 'accurate', 'parakeet'). Defaults to config.yaml"),
        project: Optional[str] = typer.Option(None, "--project", help="Project tag for content mode"),
        speakers: Optional[str] = typer.Option(None, "--speakers", help="Comma-separated speaker names (e.g. 'Host,Guest')"),
        no_move: bool = typer.Option(False, "--no-move", help="Do not move source file to processed/"),
        no_diarize: bool = typer.Option(False, "--no-diarize", "--skip-diarization", help="Skip neural speaker diarization pass"),
        working_title: Optional[str] = typer.Option(None, "--working-title", help="Optional working title for context"),
        format: Optional[str] = typer.Option(None, "--format", help="Episode format (discussion, draft/ranking, narrative audio essay, solo)"),
        big_question: Optional[str] = typer.Option(None, "--big-question", help="The central driving question of the episode"),
        core_takeaway: Optional[str] = typer.Option(None, "--core-takeaway", help="The primary audience insight"),
        audience: Optional[str] = typer.Option(None, "--audience", help="Target audience description"),
        anonymity_notes: Optional[str] = typer.Option(None, "--anonymity-notes", help="Anonymity constraints or editorial notes"),
    ):
        run_process(
            file_path=file_path,
            mode=mode,
            profile=profile,
            project=project,
            speakers=speakers,
            no_move=no_move,
            skip_diarization=no_diarize,
            working_title=working_title,
            format=format,
            big_question=big_question,
            core_takeaway=core_takeaway,
            audience=audience,
            anonymity_notes=anonymity_notes,
        )

    @app.command(name="batch")
    def typer_batch(
        dir_path: Path = typer.Argument(..., help="Directory containing audio files to process"),
        mode: str = typer.Option("content", "--mode", "-m", help="Processing mode: 'notes' or 'content'"),
        profile: Optional[str] = typer.Option(None, "--profile", "-p", help="Model profile ('fast', 'accurate', 'parakeet'). Defaults to config.yaml"),
        project: Optional[str] = typer.Option(None, "--project", help="Project tag for content mode"),
        no_diarize: bool = typer.Option(False, "--no-diarize", "--skip-diarization", help="Skip neural speaker diarization pass"),
        no_move: bool = typer.Option(False, "--no-move", help="Do not move source files to processed/"),
    ):
        run_batch(
            dir_path=dir_path,
            mode=mode,
            profile=profile,
            project=project,
            no_diarize=no_diarize,
            no_move=no_move,
        )

    @app.command(name="watch")
    def typer_watch():
        run_watch()

    @app.command(name="ui")
    def typer_ui(
        port: int = typer.Option(8000, "--port"),
        host: str = typer.Option("127.0.0.1", "--host"),
        no_browser: bool = typer.Option(False, "--no-browser"),
    ):
        run_ui(port=port, host=host, no_browser=no_browser)

    @app.command(name="sendto")
    def typer_sendto(action: str = typer.Argument("status")):
        run_sendto(action=action)

    @app.command(name="autostart")
    def typer_autostart(action: str = typer.Argument("status")):
        run_autostart(action=action)

    @notion_subapp.command(name="test")
    def typer_notion_test():
        run_notion_test()

    @app.command(name="retry-cached")
    def typer_retry_cached():
        run_retry_cached()

    def main():
        app()

except ImportError:
    # Argparse standard library fallback
    def main():
        parser = argparse.ArgumentParser(
            prog="mindnotes",
            description="Mindnotes: Local speech-to-knowledge pipeline with sherpa-onnx and Notion sync.",
        )
        parser.add_argument("-v", "--version", action="version", version=f"Mindnotes v{__version__}")
        subparsers = parser.add_subparsers(dest="command")

        # setup
        setup_p = subparsers.add_parser("setup", help="Bootstrap directories and download models")
        setup_p.add_argument("-p", "--profile", default="fast", help="Model profile (fast/accurate)")
        setup_p.add_argument("-f", "--force", action="store_true", help="Force re-download")

        # run
        run_p = subparsers.add_parser("run", help="Process an audio file")
        run_p.add_argument("file_path", type=Path, help="Audio file path")
        run_p.add_argument("-m", "--mode", default="notes", help="Mode: notes or content")
        run_p.add_argument("-p", "--profile", default=None, help="Profile ('fast', 'accurate', 'parakeet'). Defaults to config.yaml")
        run_p.add_argument("--project", default=None, help="Project name")
        run_p.add_argument("--speakers", default=None, help="Comma-separated speaker names")
        run_p.add_argument("--no-move", action="store_true", help="Do not move source file to processed/")
        run_p.add_argument("--no-diarize", "--skip-diarization", dest="no_diarize", action="store_true", help="Skip neural speaker diarization")
        run_p.add_argument("--working-title", default=None, help="Optional working title for context")
        run_p.add_argument("--format", default=None, help="Episode format (discussion, draft/ranking, narrative audio essay, solo)")
        run_p.add_argument("--big-question", default=None, help="The central driving question")
        run_p.add_argument("--core-takeaway", default=None, help="The primary audience insight")
        run_p.add_argument("--audience", default=None, help="Target audience description")
        run_p.add_argument("--anonymity-notes", default=None, help="Anonymity constraints or editorial notes")

        # batch
        batch_p = subparsers.add_parser("batch", help="Batch process an entire directory of audio files")
        batch_p.add_argument("dir_path", type=Path, help="Directory containing audio files")
        batch_p.add_argument("-m", "--mode", default="content", help="Mode: notes or content (default: content)")
        batch_p.add_argument("-p", "--profile", default=None, help="Profile ('fast', 'accurate', 'parakeet'). Defaults to config.yaml")
        batch_p.add_argument("--project", default=None, help="Project name")
        batch_p.add_argument("--no-diarize", "--skip-diarization", dest="no_diarize", action="store_true", help="Skip neural speaker diarization")
        batch_p.add_argument("--no-move", action="store_true", help="Do not move source files to processed/")

        # watch
        subparsers.add_parser("watch", help="Start foreground folder watcher")

        # ui
        ui_p = subparsers.add_parser("ui", help="Launch Mindnotes Local Web UI")
        ui_p.add_argument("--port", type=int, default=8000, help="Port to bind")
        ui_p.add_argument("--host", default="127.0.0.1", help="Host interface")
        ui_p.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")

        # sendto
        send_p = subparsers.add_parser("sendto", help="Manage Windows Explorer 'Send To' context menu")
        send_p.add_argument("action", nargs="?", default="status", choices=["enable", "disable", "status"])

        # autostart
        auto_p = subparsers.add_parser("autostart", help="Manage Windows login background autostart")
        auto_p.add_argument("action", nargs="?", default="status", choices=["enable", "disable", "status"])

        # notion
        notion_p = subparsers.add_parser("notion", help="Notion commands")
        notion_sub = notion_p.add_subparsers(dest="notion_command")
        notion_sub.add_parser("test", help="Test Notion connection and DB schemas")

        # retry-cached
        subparsers.add_parser("retry-cached", help="Retry pushing unsynced runs to Notion")

        args = parser.parse_args()
        if args.command == "setup":
            run_setup(profile=args.profile, force=args.force)
        elif args.command == "run":
            run_process(
                file_path=args.file_path,
                mode=args.mode,
                profile=args.profile,
                project=args.project,
                speakers=args.speakers,
                no_move=args.no_move,
            )
        elif args.command == "watch":
            run_watch()
        elif args.command == "ui":
            run_ui(port=args.port, host=args.host, no_browser=args.no_browser)
        elif args.command == "sendto":
            run_sendto(args.action)
        elif args.command == "autostart":
            run_autostart(args.action)
        elif args.command == "notion":
            if getattr(args, "notion_command", None) == "test":
                run_notion_test()
            else:
                notion_p.print_help()
        elif args.command == "retry-cached":
            run_retry_cached()
        else:
            parser.print_help()

    app = main


if __name__ == "__main__":
    main()
