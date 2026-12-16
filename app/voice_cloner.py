"""VoxCPM2 AI environment manager and QThread workers for Khmer voice cloning."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.ffmpeg_utils import _subprocess_kwargs


def _app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def get_ai_base_dir() -> Path:
    """Return writable base directory for AI environment & HuggingFace model cache."""
    if not getattr(sys, "frozen", False):
        return _app_root()
    for env_key in ("LOCALAPPDATA", "APPDATA"):
        val = os.environ.get(env_key)
        if val:
            d = Path(val) / "ONC Caption Studio" / "ai_engine"
            try:
                d.mkdir(parents=True, exist_ok=True)
                if os.access(d, os.W_OK):
                    return d
            except OSError:
                pass
    return Path(tempfile.gettempdir()) / "ONC Caption Studio" / "ai_engine"


def get_voxcpm_venv_dir() -> Path:
    """Return path to the dedicated VoxCPM Python virtual environment."""
    # Check project-local .venv_voxcpm first even when running installed .exe on same dev machine
    local_dev = Path(__file__).resolve().parent.parent / ".venv_voxcpm"
    if (local_dev / "Scripts" / "python.exe").is_file():
        return local_dev
    return get_ai_base_dir() / ".venv_voxcpm"


def get_voxcpm_python() -> Path | None:
    """Return path to python.exe inside the VoxCPM venv if present."""
    py = get_voxcpm_venv_dir() / "Scripts" / "python.exe"
    return py if py.is_file() else None


def is_voxcpm_installed() -> bool:
    """Return True if voxcpm + torch are importable inside the AI venv."""
    py = get_voxcpm_python()
    if py is None:
        return False
    try:
        r = subprocess.run(
            [str(py), "-c", "import torch, voxcpm, soundfile"],
            capture_output=True,
            timeout=15,
            **_subprocess_kwargs(),
        )
        return r.returncode == 0
    except Exception:
        return False


def get_hf_home_dir() -> Path:
    """Return HuggingFace cache folder for VoxCPM2 weights."""
    d = get_ai_base_dir() / "ai_models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_runner_script_path() -> Path:
    """Return absolute path to app/voxcpm_runner.py in source or frozen bundle."""
    candidate = _app_root() / "app" / "voxcpm_runner.py"
    if candidate.is_file():
        return candidate
    return Path(__file__).resolve().parent / "voxcpm_runner.py"


@dataclass
class VoiceJobItem:
    """A single speech synthesis item for VoxCPM2."""

    text: str
    output_wav: str
    reference_wav_path: str = ""
    prompt_wav_path: str = ""
    prompt_text: str = ""
    style_prompt: str = ""
    cfg_value: float = 2.0
    inference_timesteps: int = 10
    denoise: bool = False
    tag: str = ""


VOICE_STYLE_PRESETS: list[dict[str, object]] = [
    {
        "id": "default",
        "label_km": "ធម្មតា / ធម្មជាតិ (Natural)",
        "label_en": "Natural / Default",
        "clone_prompt": "",
        "design_prompt": "A clear, warm, natural adult speaking voice with steady natural pace",
        "cfg": 2.0,
        "steps": 10,
    },
    {
        "id": "promo_ad",
        "label_km": "ឃោសនា / លក់ដូរ (Promo)",
        "label_en": "Commercial / Promo Ad",
        "clone_prompt": "energetic commercial announcer, enthusiastic, bright upbeat tone, persuasive, slightly faster pace",
        "design_prompt": "An energetic, enthusiastic commercial announcer with a bright, confident, upbeat and persuasive voice",
        "cfg": 2.2,
        "steps": 12,
    },
    {
        "id": "male_host",
        "label_km": "ពិធីករប្រុស (Male Host / MC)",
        "label_en": "Male Host / MC",
        "clone_prompt": "confident formal male broadcast host, warm deep resonant tone, authoritative, clear articulation",
        "design_prompt": "A charismatic, confident adult male MC and TV host with a warm, deep, resonant, authoritative voice",
        "cfg": 2.1,
        "steps": 12,
    },
    {
        "id": "female_host",
        "label_km": "ពិធីការនីស្រី (Female Host / MC)",
        "label_en": "Female Host / MC",
        "clone_prompt": "elegant poised female broadcast host, bright warm polite tone, clear articulation",
        "design_prompt": "An elegant, poised young adult female TV host and MC with a bright, warm, gentle, and welcoming voice",
        "cfg": 2.1,
        "steps": 12,
    },
    {
        "id": "creator",
        "label_km": "Creator (TikTok / Reels)",
        "label_en": "Content Creator (Casual)",
        "clone_prompt": "friendly casual social media content creator, expressive, lively, engaging, modern upbeat rhythm",
        "design_prompt": "A young, expressive social media creator with a friendly, casual, lively, and engaging conversational tone",
        "cfg": 2.0,
        "steps": 10,
    },
    {
        "id": "news_anchor",
        "label_km": "អ្នកអានព័ត៌មាន (News Anchor)",
        "label_en": "News Anchor / Formal",
        "clone_prompt": "calm professional news anchor, serious, steady measured pace, crisp formal pronunciation",
        "design_prompt": "A calm, composed professional news anchor with a steady, clear, objective, formal broadcast voice",
        "cfg": 2.2,
        "steps": 12,
    },
    {
        "id": "storyteller",
        "label_km": "និទានរឿង / អប់រំ (Storyteller)",
        "label_en": "Storyteller / Warm Narration",
        "clone_prompt": "warm gentle expressive storyteller, soothing calm pace, emotional narration",
        "design_prompt": "A warm, gentle, expressive storyteller with a soothing, calm, emotional voice and measured pacing",
        "cfg": 1.9,
        "steps": 12,
    },
    {
        "id": "excited_sports",
        "label_km": "អត្ថាធិប្បាយក្លៀវក្លា (High Energy)",
        "label_en": "High Energy / Commentator",
        "clone_prompt": "very excited, passionate, high energy, fast dynamic pace, strong projection",
        "design_prompt": "A passionate, high-energy commentator with an excited, dynamic, fast-paced voice",
        "cfg": 2.3,
        "steps": 10,
    },
    {
        "id": "calm_soft",
        "label_km": "សុភាព / ស្រទន់ (Calm & Soft)",
        "label_en": "Calm & Gentle",
        "clone_prompt": "soft, gentle, relaxed, calm soothing tone, slightly slower pace",
        "design_prompt": "A soft-spoken, calm, gentle voice with a relaxed, soothing, and unhurried delivery",
        "cfg": 1.8,
        "steps": 12,
    },
]


class VoxCpmInstallWorker(QThread):
    """Installs PyTorch CUDA + voxcpm + soundfile into an isolated venv."""

    log_line = Signal(str)
    finished_install = Signal(bool, str)

    def run(self) -> None:
        try:
            sys_py = shutil.which("python") or shutil.which("py")
            if not sys_py:
                raise RuntimeError("Python 3.10–3.12 is required to install VoxCPM AI Engine.")

            venv_dir = get_voxcpm_venv_dir()
            py_exe = venv_dir / "Scripts" / "python.exe"
            pip_exe = venv_dir / "Scripts" / "pip.exe"

            if not py_exe.is_file():
                self.log_line.emit(f"Creating AI environment at {venv_dir}...")
                r = subprocess.run(
                    [sys_py, "-m", "venv", str(venv_dir)],
                    capture_output=True,
                    text=True,
                    **_subprocess_kwargs(),
                )
                if r.returncode != 0:
                    raise RuntimeError(r.stderr or r.stdout)

            # Check if NVIDIA GPU exists
            has_nvidia = False
            try:
                nv = subprocess.run(["nvidia-smi"], capture_output=True, timeout=5, **_subprocess_kwargs())
                has_nvidia = nv.returncode == 0
            except Exception:
                pass

            if has_nvidia:
                self.log_line.emit("NVIDIA GPU detected — installing PyTorch with CUDA 12.6...")
                torch_cmd = [
                    str(pip_exe),
                    "install",
                    "torch",
                    "torchaudio",
                    "--index-url",
                    "https://download.pytorch.org/whl/cu126",
                ]
            else:
                self.log_line.emit("Installing PyTorch (CPU)...")
                torch_cmd = [str(pip_exe), "install", "torch", "torchaudio"]

            self._run_streamed(torch_cmd)
            self.log_line.emit("Installing voxcpm & soundfile...")
            self._run_streamed([str(pip_exe), "install", "voxcpm", "soundfile"])
            self.finished_install.emit(True, "VoxCPM2 AI Engine installed successfully!")
        except Exception as exc:
            self.finished_install.emit(False, str(exc))

    def _run_streamed(self, cmd: list[str]) -> None:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **_subprocess_kwargs(),
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            ln = line.strip()
            if ln:
                self.log_line.emit(ln)
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"Command failed with exit code {ret}")


class VoiceCloneWorker(QThread):
    """Runs VoxCPM2 synthesis in a background subprocess and streams status."""

    status_update = Signal(str)
    finished_clone = Signal(bool, object)  # success, list[dict] | error_str

    def __init__(
        self,
        items: list[VoiceJobItem],
        load_denoiser: bool = False,
        model_id: str = "openbmb/VoxCPM2",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.items = items
        self.load_denoiser = load_denoiser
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
            self.finished_clone.emit(False, "VoxCPM AI Engine is not installed yet.")
            return

        tmp_job = Path(tempfile.gettempdir()) / f"voxcpm_job_{uuid.uuid4().hex[:8]}.json"
        payload = {
            "model_id": self.model_id,
            "load_denoiser": self.load_denoiser,
            "hf_home": str(get_hf_home_dir()),
            "items": [
                {
                    "text": it.text,
                    "output_wav": it.output_wav,
                    "reference_wav_path": it.reference_wav_path,
                    "prompt_wav_path": it.prompt_wav_path,
                    "prompt_text": it.prompt_text,
                    "style_prompt": it.style_prompt,
                    "cfg_value": it.cfg_value,
                    "inference_timesteps": it.inference_timesteps,
                    "denoise": it.denoise,
                    "tag": it.tag,
                }
                for it in self.items
            ],
        }
        tmp_job.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        results: list[dict] = []
        last_err = ""
        tail_lines: list[str] = []
        try:
            runner = get_runner_script_path()
            self._proc = subprocess.Popen(
                [str(py), str(runner), str(tmp_job)],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                **_subprocess_kwargs(),
            )
            assert self._proc.stdout is not None
            for line in self._proc.stdout:
                if self._cancelled:
                    break
                ln = line.strip()
                if not ln:
                    continue
                if ln.startswith("{"):
                    try:
                        ev = json.loads(ln)
                        st = ev.get("status")
                        if st in ("loading", "ready"):
                            self.status_update.emit(ev.get("message", "Model ready..."))
                        elif st == "generating":
                            idx = int(ev.get("index", 0)) + 1
                            tot = int(ev.get("total", 1))
                            self.status_update.emit(f"Generating voice ({idx}/{tot})...")
                        elif st == "done":
                            results = ev.get("results", [])
                        elif st == "error":
                            last_err = ev.get("message", "Unknown VoxCPM error")
                        continue
                    except json.JSONDecodeError:
                        pass
                tail_lines.append(ln)
                if len(tail_lines) > 25:
                    tail_lines.pop(0)
                self.status_update.emit(ln)

            ret = self._proc.wait()
            if self._cancelled:
                self.finished_clone.emit(False, "Cancelled")
                return
            if ret != 0 or last_err:
                stderr_tail = "\n".join(tail_lines[-12:])
                self.finished_clone.emit(False, last_err or stderr_tail or f"VoxCPM exited ({ret})")
                return

            self.finished_clone.emit(True, results)
        except Exception as exc:
            self.finished_clone.emit(False, str(exc))
        finally:
            tmp_job.unlink(missing_ok=True)
