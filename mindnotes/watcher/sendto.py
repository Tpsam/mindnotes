"""Windows Explorer 'Send To' context menu integration for Mindnotes."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional


def get_sendto_dir() -> Optional[Path]:
    """Return the Windows Shell SendTo directory."""
    if os.name != "nt":
        return None
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    p = Path(appdata) / "Microsoft" / "Windows" / "SendTo"
    return p if p.is_dir() else None


def get_sendto_shortcuts() -> dict[str, Path]:
    """Return paths to the SendTo launcher scripts."""
    sendto_dir = get_sendto_dir()
    if not sendto_dir:
        return {}
    return {
        "notes": sendto_dir / "Mindnotes - Quick Notes.cmd",
        "content": sendto_dir / "Mindnotes - Content Mode.cmd",
    }


def is_sendto_enabled() -> bool:
    """Check if Mindnotes SendTo shortcuts exist."""
    shortcuts = get_sendto_shortcuts()
    if not shortcuts:
        return False
    return shortcuts["notes"].is_file() and shortcuts["content"].is_file()


def enable_sendto() -> dict[str, Path]:
    """Create right-click 'Send To' shortcuts for Mindnotes."""
    shortcuts = get_sendto_shortcuts()
    if not shortcuts:
        raise RuntimeError("SendTo directory not available on this system.")

    python_exe = sys.executable

    # 1. Quick Notes Launcher
    notes_cmd = f"""@echo off
title Mindnotes - Processing Quick Note
"{python_exe}" -m mindnotes.cli run "%~1" --mode notes
echo.
echo Press any key to close this window...
pause >nul
"""
    shortcuts["notes"].write_text(notes_cmd, encoding="utf-8")

    # 2. Content Mode Launcher
    content_cmd = f"""@echo off
title Mindnotes - Processing Content
"{python_exe}" -m mindnotes.cli run "%~1" --mode content
echo.
echo Press any key to close this window...
pause >nul
"""
    shortcuts["content"].write_text(content_cmd, encoding="utf-8")

    return shortcuts


def disable_sendto() -> None:
    """Remove right-click 'Send To' shortcuts."""
    shortcuts = get_sendto_shortcuts()
    for p in shortcuts.values():
        if p.is_file():
            try:
                p.unlink()
            except Exception:
                pass
