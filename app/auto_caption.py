"""Khmer auto-captions: turn a video's speech into timed caption segments.

The heavy speech model runs in the same isolated AI environment as VoxCPM2
(see voice_cloner.py), through app/asr_runner.py.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.caption_animation import split_spoken_syllables, split_units
from app.ffmpeg_utils import _subprocess_kwargs, resolve_binary
from app.models import CaptionSegment, VideoEditSettings, VideoItem
from app.voice_cloner import _app_root, explain_cuda_error, get_hf_home_dir, get_voxcpm_python

# Whisper-small fine-tuned for Khmer (MIT licence, ~1 GB download on first use).
AUTO_CAPTION_MODEL_ID = "Thareah/Tha-ASR"


def get_asr_runner_path() -> Path:
    """Return absolute path to app/asr_runner.py in source or frozen bundle."""
    candidate = _app_root() / "app" / "asr_runner.py"
    if candidate.is_file():
        return candidate
    return Path(__file__).resolve().parent / "asr_runner.py"


def extract_speech_wav(video_path: str | Path, out_wav: str | Path) -> Path:
    """Extract the video's audio as 16 kHz mono WAV for speech recognition."""
    out_wav = Path(out_wav)
    cmd = [
        resolve_binary("ffmpeg"), "-y", "-i", str(video_path),
        "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out_wav),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **_subprocess_kwargs())
    if r.returncode != 0 or not out_wav.is_file():
        raise RuntimeError(f"Could not extract audio: {r.stderr[-400:]}")
    return out_wav


MAX_PHRASE_CHARS = 22  # about one line of Khmer at the default caption size
MIN_PHRASE_SEC = 0.6


def _break_long_token(token: str, max_chars: int) -> list[str]:
    """Split a token that is too long at Khmer syllable boundaries."""
    if len(token) <= max_chars:
        return [token]
    parts, cur = [], ""
    for a, b in split_spoken_syllables(token):
        syl = token[a:b]
        if cur and len(cur) + len(syl) > max_chars:
            parts.append(cur)
            cur = ""
        cur += syl
    if cur:
        parts.append(cur)
    return parts or [token]


def split_into_phrases(raw: list[dict], max_chars: int = MAX_PHRASE_CHARS) -> list[dict]:
    """Cut each recognised chunk into short phrases shown one after another.

    Phrases break at spaces (or zero-width spaces) when they exist, else at
    syllables, and share the chunk's time in proportion to their length.
    """
    out: list[dict] = []
    for seg in raw:
        text = str(seg.get("text", "")).strip()
        s0, e0 = float(seg.get("start", 0.0)), float(seg.get("end", 0.0))
        if not text or e0 <= s0:
            continue
        tokens: list[str] = []
        for a, b in split_units(text, syllables_per_group=10**6):  # spaces only
            tokens.extend(_break_long_token(text[a:b], max_chars))
        phrases: list[str] = []
        for tok in tokens:
            if phrases and len(phrases[-1]) + 1 + len(tok) <= max_chars:
                phrases[-1] += " " + tok
            else:
                phrases.append(tok)
        # Fold a too-short tail phrase into the one before it
        dur = e0 - s0
        total = float(sum(len(p) for p in phrases)) or 1.0
        if len(phrases) > 1 and dur * len(phrases[-1]) / total < MIN_PHRASE_SEC:
            tail = phrases.pop()
            if len(phrases[-1]) + 1 + len(tail) <= max_chars * 1.5:
                phrases[-1] += " " + tail
            else:
                phrases.append(tail)
        total = float(sum(len(p) for p in phrases)) or 1.0
        t = s0
        for i, ph in enumerate(phrases):
            end = e0 if i == len(phrases) - 1 else t + dur * len(ph) / total
            out.append({"start": round(t, 3), "end": round(end, 3), "text": ph})
            t = end
    return out


def map_to_output_timeline(
    raw: list[dict], item: VideoItem, edit: VideoEditSettings
) -> list[CaptionSegment]:
    """Convert source-time speech segments into captions on the exported timeline.

    Exported video starts after trim_start, ends trim_end_cut before the end,
    and plays at edit.speed, so caption times must be shifted and scaled the
    same way. Speech that falls entirely in a trimmed part is dropped.
    """
    trim_start = max(0.0, edit.trim_start_sec)
    src_end = item.duration - max(0.0, edit.trim_end_cut_sec) if item.duration > 0 else float("inf")
    speed = edit.speed if edit.speed > 0 else 1.0
    out: list[CaptionSegment] = []
    for seg in raw:
        text = str(seg.get("text", "")).strip()
        s = max(float(seg.get("start", 0.0)), trim_start)
        e = min(float(seg.get("end", 0.0)), src_end)
        if not text or e - s < 0.05:
            continue
        out.append(
            CaptionSegment(
                text=text,
                start_sec=round((s - trim_start) / speed, 2),
                end_sec=round((e - trim_start) / speed, 2),
            )
        )
    return out


class AutoCaptionWorker(QThread):
    """Extracts audio and runs Khmer speech recognition for a list of videos."""

    status_update = Signal(str)
    video_done = Signal(int, object)  # row_index, list[CaptionSegment]
    finished_all = Signal(bool, str)  # success, message

    def __init__(
        self,
        items: list[tuple[int, VideoItem]],
        edit: VideoEditSettings,
        model_id: str = AUTO_CAPTION_MODEL_ID,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.items = items
        self.edit = edit
        self.model_id = model_id
        self._cancelled = False
        self._proc: subprocess.Popen | None = None

    def request_cancel(self) -> None:
        self._cancelled = True
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()

    def run(self) -> None:
        py = get_voxcpm_python()
        if py is None:
            self.finished_all.emit(False, "AI Engine is not installed yet. Install it from the Voice tab first.")
            return

        tmp_dir = Path(tempfile.mkdtemp(prefix="onc_asr_"))
        job_file = tmp_dir / f"asr_job_{uuid.uuid4().hex[:8]}.json"
        by_tag = {str(row): item for row, item in self.items}
        done_count = 0
        errors: list[str] = []
        last_err = ""
        tail: list[str] = []
        try:
            job_items = []
            for n, (row, item) in enumerate(self.items, start=1):
                if self._cancelled:
                    raise InterruptedError
                self.status_update.emit(f"Extracting audio ({n}/{len(self.items)}): {item.filename}")
                if not item.has_audio:
                    errors.append(f"{item.filename}: no audio track")
                    continue
                wav = extract_speech_wav(item.path, tmp_dir / f"speech_{row}.wav")
                job_items.append({"wav": str(wav), "tag": str(row)})
            if not job_items:
                self.finished_all.emit(False, "\n".join(errors) or "No videos with audio.")
                return

            payload = {
                "model_id": self.model_id,
                "hf_home": str(get_hf_home_dir()),
                "options": {"language": "km", "max_chunk_sec": 6.0, "top_db": 35, "num_beams": 3},
                "items": job_items,
            }
            job_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
            self._proc = subprocess.Popen(
                [str(py), str(get_asr_runner_path()), str(job_file)],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                **_subprocess_kwargs(),
            )
            assert self._proc.stdout is not None
            current = ""
            for line in self._proc.stdout:
                if self._cancelled:
                    break
                ln = line.strip()
                if not ln:
                    continue
                ev = None
                if ln.startswith("{"):
                    try:
                        ev = json.loads(ln)
                    except json.JSONDecodeError:
                        ev = None
                if ev is None:
                    tail = (tail + [ln])[-25:]
                    self.status_update.emit(ln[:160])
                    continue
                st = ev.get("status")
                if st in ("loading", "ready"):
                    self.status_update.emit(str(ev.get("message", "")))
                elif st == "transcribing":
                    it = by_tag.get(str(ev.get("tag")))
                    current = f"({int(ev.get('index', 0)) + 1}/{ev.get('total', 1)}) {it.filename if it else ''}"
                    self.status_update.emit(f"Transcribing {current}...")
                elif st == "chunk":
                    self.status_update.emit(f"Transcribing {current} — {ev.get('done')}/{ev.get('total')}")
                elif st == "result":
                    tag = str(ev.get("tag"))
                    it = by_tag.get(tag)
                    if it is not None:
                        phrases = split_into_phrases(ev.get("segments", []))
                        segs = map_to_output_timeline(phrases, it, self.edit)
                        self.video_done.emit(int(tag), segs)
                        done_count += 1
                elif st == "item_error":
                    it = by_tag.get(str(ev.get("tag")))
                    errors.append(f"{it.filename if it else ev.get('tag')}: {ev.get('message')}")
                elif st == "error":
                    last_err = str(ev.get("message", "Unknown speech recognition error"))

            ret = self._proc.wait()
            if self._cancelled:
                raise InterruptedError
            if ret != 0 or last_err:
                self.finished_all.emit(False, explain_cuda_error(last_err or "\n".join(tail[-12:]) or f"ASR exited ({ret})"))
                return
            msg = f"{done_count} video(s) captioned."
            if errors:
                msg += "\n" + "\n".join(errors)
            self.finished_all.emit(done_count > 0, msg)
        except InterruptedError:
            self.finished_all.emit(False, "Cancelled")
        except Exception as exc:
            self.finished_all.emit(False, str(exc))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
