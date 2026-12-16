"""Voice profile storage and audio normalization helper for VoxCPM cloning."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from app.ffmpeg_utils import _subprocess_kwargs, resolve_binary


def get_voice_profiles_dir() -> Path:
    """Return writable directory for saved personal voice profiles."""
    for env_key in ("LOCALAPPDATA", "APPDATA"):
        val = os.environ.get(env_key)
        if val:
            d = Path(val) / "ONC Caption Studio" / "voice_profiles"
            try:
                d.mkdir(parents=True, exist_ok=True)
                if os.access(d, os.W_OK):
                    return d
            except OSError:
                pass
    d = Path(tempfile.gettempdir()) / "ONC Caption Studio" / "voice_profiles"
    d.mkdir(parents=True, exist_ok=True)
    return d


@dataclass
class VoiceProfile:
    """A saved speaker voice sample + optional verbatim transcript."""

    name: str
    wav_path: str
    transcript: str = ""
    created_at: str = ""


def _safe_slug(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name.strip())
    return cleaned or f"voice_{datetime.now().strftime('%Y%m%d_%H%M%S')}"


def convert_to_clean_wav(src_media: str | Path, out_wav: str | Path) -> Path:
    """Extract/convert any audio or video file into a clean 48kHz mono PCM WAV for VoxCPM."""
    out = Path(out_wav)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        resolve_binary("ffmpeg"),
        "-y",
        "-i",
        str(src_media),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "48000",
        "-c:a",
        "pcm_s16le",
        str(out),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, **_subprocess_kwargs())
    if res.returncode != 0 or not out.is_file():
        raise RuntimeError(f"Audio conversion failed: {res.stderr[-400:]}")
    return out


def list_voice_profiles() -> list[VoiceProfile]:
    """Load all saved VoiceProfile items from disk."""
    root = get_voice_profiles_dir()
    profiles: list[VoiceProfile] = []
    for meta_file in sorted(root.glob("*.json")):
        try:
            data = json.loads(meta_file.read_text(encoding="utf-8"))
            wav_p = Path(data.get("wav_path", ""))
            if wav_p.is_file():
                profiles.append(
                    VoiceProfile(
                        name=data.get("name", meta_file.stem),
                        wav_path=str(wav_p),
                        transcript=data.get("transcript", ""),
                        created_at=data.get("created_at", ""),
                    )
                )
        except Exception:
            continue
    return profiles


def save_voice_profile(name: str, src_audio_path: str | Path, transcript: str = "") -> VoiceProfile:
    """Convert src_audio_path to WAV and persist a VoiceProfile."""
    root = get_voice_profiles_dir()
    slug = _safe_slug(name)
    wav_path = root / f"{slug}.wav"
    if Path(src_audio_path).resolve() != wav_path.resolve():
        convert_to_clean_wav(src_audio_path, wav_path)

    profile = VoiceProfile(
        name=name.strip() or slug,
        wav_path=str(wav_path),
        transcript=transcript.strip(),
        created_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
    )
    meta_path = root / f"{slug}.json"
    meta_path.write_text(json.dumps(asdict(profile), ensure_ascii=False, indent=2), encoding="utf-8")
    return profile


def delete_voice_profile(profile: VoiceProfile) -> None:
    """Remove a saved VoiceProfile and its audio file."""
    wav_p = Path(profile.wav_path)
    meta_p = wav_p.with_suffix(".json")
    wav_p.unlink(missing_ok=True)
    meta_p.unlink(missing_ok=True)
