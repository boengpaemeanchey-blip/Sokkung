"""Persistent application settings stored safely in user AppData or fallback dir."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path


def get_settings_path() -> Path:
    """Return writable settings.json path inside %LOCALAPPDATA%/%APPDATA% with fallback."""
    candidates: list[Path] = []
    for env_key in ("LOCALAPPDATA", "APPDATA"):
        val = os.environ.get(env_key)
        if val:
            candidates.append(Path(val) / "ONC Caption Studio")
    candidates.append(Path(tempfile.gettempdir()) / "ONC Caption Studio")

    for cfg_dir in candidates:
        try:
            cfg_dir.mkdir(parents=True, exist_ok=True)
            test_path = cfg_dir / "settings.json"
            if os.access(cfg_dir, os.W_OK):
                return test_path
        except OSError:
            continue
    return Path(tempfile.gettempdir()) / "onc_caption_studio_settings.json"


@dataclass
class AppSettings:
    """User preferences persisted across app launches."""

    language: str = "km"
    default_font: str = "AKbalthom Freedom Plus"
    default_output_dir: str = ""
    default_encoder: str = "auto"
    auto_check_updates: bool = True
    last_checked_at: str = ""
    safe_zone: str = "all"  # "" hides the guide; see app/safe_zones.py


def load_app_settings() -> AppSettings:
    """Load AppSettings from disk, returning defaults if missing or inaccessible."""
    try:
        path = get_settings_path()
        if not path.is_file():
            return AppSettings()
        raw = json.loads(path.read_text(encoding="utf-8"))
        valid = {k: v for k, v in raw.items() if k in AppSettings.__dataclass_fields__}
        return AppSettings(**valid)
    except Exception:
        return AppSettings()


def save_app_settings(settings: AppSettings) -> None:
    """Persist AppSettings to disk as UTF-8 JSON without crashing on permission issues."""
    try:
        path = get_settings_path()
        path.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
