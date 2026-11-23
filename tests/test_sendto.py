from unittest.mock import patch
from pathlib import Path
from mindnotes.watcher.sendto import enable_sendto, disable_sendto, is_sendto_enabled


def test_sendto_lifecycle(tmp_path, monkeypatch):
    sendto_dir = tmp_path / "SendTo"
    sendto_dir.mkdir(parents=True)

    monkeypatch.setattr("mindnotes.watcher.sendto.get_sendto_dir", lambda: sendto_dir)

    assert not is_sendto_enabled()

    shortcuts = enable_sendto()
    assert is_sendto_enabled()
    assert shortcuts["notes"].is_file()
    assert shortcuts["content"].is_file()

    notes_content = shortcuts["notes"].read_text(encoding="utf-8")
    assert "--mode notes" in notes_content

    disable_sendto()
    assert not is_sendto_enabled()
