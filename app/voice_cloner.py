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
        "icon": "🎙️",
        "short_km": "ធម្មតា",
        "short_en": "Natural",
        "label_km": "ធម្មតា / ធម្មជាតិ (Natural)",
        "label_en": "Natural / Default",
        "desc_km": "សម្លេងធម្មជាតិ ស្មើស្អាត ដូចការនិយាយប្រចាំថ្ងៃ",
        "accent": "#64748b",
        "energy": 0.45,
        "default_gender": "male",
        "sample_text_km": "សួស្ដីបងប្អូន នេះជាសម្លេងគំរូធម្មជាតិ សម្រាប់ប្រើប្រាស់ក្នុងវីដេអូ។",
        "clone_prompt": "",
        "design_prompt": "A clear, warm, natural adult speaking voice with steady natural pace",
        "design_prompt_male": "A clear, warm, natural adult male speaking voice with steady natural pace",
        "design_prompt_female": "A clear, gentle, natural young adult female speaking voice with steady pace",
        "cfg": 2.0,
        "steps": 10,
    },
    {
        "id": "promo_ad",
        "icon": "📢",
        "short_km": "ឃោសនា",
        "short_en": "Promo",
        "label_km": "ឃោសនា / លក់ដូរ (Promo)",
        "label_en": "Commercial / Promo Ad",
        "desc_km": "សម្លេងរស់រវើក ស្វាហាប់ បែបផ្សព្វផ្សាយលក់ផលិតផល",
        "accent": "#f59e0b",
        "energy": 0.92,
        "default_gender": "male",
        "sample_text_km": "ប្រូម៉ូសិនពិសេសថ្ងៃនេះ បញ្ចុះតម្លៃ ៥០ ភាគរយ ចំនួនមានកំណត់!",
        "clone_prompt": "energetic commercial announcer, enthusiastic, bright upbeat tone, persuasive, slightly faster pace",
        "design_prompt": "An energetic, enthusiastic commercial announcer with a bright, confident, upbeat and persuasive voice",
        "design_prompt_male": "An energetic, enthusiastic adult male commercial announcer with a bright, punchy, upbeat and persuasive voice",
        "design_prompt_female": "An energetic, cheerful young adult female commercial announcer with a bright, bubbly, persuasive voice",
        "cfg": 2.2,
        "steps": 12,
    },
    {
        "id": "male_host",
        "icon": "🤵",
        "short_km": "ពិធីករ",
        "short_en": "Male Host",
        "label_km": "ពិធីករប្រុស (Male Host / MC)",
        "label_en": "Male Host / MC",
        "desc_km": "សម្លេងប្រុសរឹងមាំ កក់ក្ដៅ មានទំនុកចិត្ត បែប MC",
        "accent": "#38bdf8",
        "energy": 0.72,
        "default_gender": "male",
        "sample_text_km": "សូមគោរពជម្រាបសួរ និងស្វាគមន៍បងប្អូនមកកាន់កម្មវិធីពិសេសរបស់យើង!",
        "clone_prompt": "confident formal broadcast host, warm deep resonant tone, authoritative, clear articulation",
        "design_prompt": "A charismatic, confident adult male MC and TV host with a warm, deep, resonant, authoritative voice",
        "design_prompt_male": "A charismatic, confident adult male MC and TV host with a warm, deep, resonant, authoritative voice",
        "design_prompt_female": "A charismatic, confident adult female MC and stage host with a strong, warm, clear voice",
        "cfg": 2.1,
        "steps": 12,
    },
    {
        "id": "female_host",
        "icon": "👗",
        "short_km": "ពិធីការនី",
        "short_en": "Female Host",
        "label_km": "ពិធីការនីស្រី (Female Host / MC)",
        "label_en": "Female Host / MC",
        "desc_km": "សម្លេងស្រីភ្លឺថ្លា សុភាពរាបសា ផ្អែមល្ហែម បែប MC",
        "accent": "#ec4899",
        "energy": 0.68,
        "default_gender": "female",
        "sample_text_km": "សួស្ដីបងប្អូនទាំងអស់គ្នា រីករាយដែលបានជួបគ្នាក្នុងកម្មវិធីថ្ងៃនេះចាស៎។",
        "clone_prompt": "elegant poised broadcast host, bright warm polite tone, clear articulation",
        "design_prompt": "An elegant, poised young adult female TV host and MC with a bright, warm, gentle, and welcoming voice",
        "design_prompt_male": "A warm, polite, poised young adult male TV host with a bright, welcoming, and articulate voice",
        "design_prompt_female": "An elegant, poised young adult female TV host and MC with a bright, warm, gentle, and welcoming voice",
        "cfg": 2.1,
        "steps": 12,
    },
    {
        "id": "creator",
        "icon": "🎬",
        "short_km": "Creator",
        "short_en": "Creator",
        "label_km": "Creator (TikTok / Reels)",
        "label_en": "Content Creator (Casual)",
        "desc_km": "សម្លេងយុវវ័យ រាក់ទាក់ និយាយធម្មជាតិបែប TikTok/Reels",
        "accent": "#a855f7",
        "energy": 0.80,
        "default_gender": "male",
        "sample_text_km": "ហេឡូអ្នកទាំងអស់គ្នា ថ្ងៃនេះខ្ញុំមានតិចនិកល្អមួយចង់ចែករំលែក!",
        "clone_prompt": "friendly casual social media content creator, expressive, lively, engaging, modern upbeat rhythm",
        "design_prompt": "A young, expressive social media creator with a friendly, casual, lively, and engaging conversational tone",
        "design_prompt_male": "A young adult male social media creator with a friendly, casual, lively, and engaging conversational tone",
        "design_prompt_female": "A young adult female social media creator with a bright, lively, casual, and expressive conversational tone",
        "cfg": 2.0,
        "steps": 10,
    },
    {
        "id": "news_anchor",
        "icon": "📰",
        "short_km": "ព័ត៌មាន",
        "short_en": "News",
        "label_km": "អ្នកអានព័ត៌មាន (News Anchor)",
        "label_en": "News Anchor / Formal",
        "desc_km": "សម្លេងហ្មត់ចត់ ច្បាស់លាស់ ស្មើនឹងធឹង បែបទូរទស្សន៍",
        "accent": "#6366f1",
        "energy": 0.58,
        "default_gender": "male",
        "sample_text_km": "ជាបន្តទៅទៀតនេះ សូមប្រិយមិត្តតាមដានព័ត៌មានសំខាន់ៗប្រចាំថ្ងៃ។",
        "clone_prompt": "calm professional news anchor, serious, steady measured pace, crisp formal pronunciation",
        "design_prompt": "A calm, composed professional news anchor with a steady, clear, objective, formal broadcast voice",
        "design_prompt_male": "A calm, composed adult male news anchor with a steady, crisp, authoritative, formal broadcast voice",
        "design_prompt_female": "A calm, composed adult female news anchor with a clear, crisp, objective, formal broadcast voice",
        "cfg": 2.2,
        "steps": 12,
    },
    {
        "id": "storyteller",
        "icon": "📖",
        "short_km": "និទានរឿង",
        "short_en": "Story",
        "label_km": "និទានរឿង / អប់រំ (Storyteller)",
        "label_en": "Storyteller / Warm Narration",
        "desc_km": "សម្លេងកក់ក្ដៅ ស្រទន់ បែបនិទានរឿង ឬវីដេអូអប់រំ",
        "accent": "#10b981",
        "energy": 0.50,
        "default_gender": "female",
        "sample_text_km": "កាលពីព្រេងនាយ មានរឿងរ៉ាវដ៏គួរឲ្យចាប់អារម្មណ៍មួយនៅក្នុងភូមិដ៏ស្ងប់ស្ងាត់។",
        "clone_prompt": "warm gentle expressive storyteller, soothing calm pace, emotional narration",
        "design_prompt": "A warm, gentle, expressive storyteller with a soothing, calm, emotional voice and measured pacing",
        "design_prompt_male": "A warm, gentle adult male storyteller with a deep, soothing, expressive, and measured narrative voice",
        "design_prompt_female": "A warm, gentle adult female storyteller with a soft, soothing, expressive, and measured narrative voice",
        "cfg": 1.9,
        "steps": 12,
    },
    {
        "id": "excited_sports",
        "icon": "⚡",
        "short_km": "ក្លៀវក្លា",
        "short_en": "Excited",
        "label_km": "អត្ថាធិប្បាយក្លៀវក្លា (High Energy)",
        "label_en": "High Energy / Commentator",
        "desc_km": "សម្លេងរំភើប លឿន ខ្លាំងក្លា បែបកីឡា ឬព្រឹត្តិការណ៍",
        "accent": "#f43f5e",
        "energy": 1.0,
        "default_gender": "male",
        "sample_text_km": "អស្ចារ្យមែនទែនបងប្អូន! គ្រាន់តែប៉ុន្មានវិនាទីទៀតប៉ុណ្ណោះ ពិតជាគួរឲ្យរំភើបណាស់!",
        "clone_prompt": "very excited, passionate, high energy, fast dynamic pace, strong projection",
        "design_prompt": "A passionate, high-energy commentator with an excited, dynamic, fast-paced voice",
        "design_prompt_male": "A passionate, high-energy male sports commentator with an excited, powerful, fast-paced voice",
        "design_prompt_female": "A passionate, high-energy female live commentator with an excited, vibrant, fast-paced voice",
        "cfg": 2.3,
        "steps": 10,
    },
    {
        "id": "calm_soft",
        "icon": "🌙",
        "short_km": "ស្រទន់",
        "short_en": "Soft",
        "label_km": "សុភាព / ស្រទន់ (Calm & Soft)",
        "label_en": "Calm & Gentle",
        "desc_km": "សម្លេងស្រទន់ យឺតៗ ស្ងប់ស្ងាត់ ផ្អែមត្រជាក់ចិត្ត",
        "accent": "#14b8a6",
        "energy": 0.30,
        "default_gender": "female",
        "sample_text_km": "សម្រាកចិត្តឲ្យស្ងប់ ហើយស្តាប់រឿងល្អៗជាមួយគ្នានៅរាត្រីនេះណា។",
        "clone_prompt": "soft, gentle, relaxed, calm soothing tone, slightly slower pace",
        "design_prompt": "A soft-spoken, calm, gentle voice with a relaxed, soothing, and unhurried delivery",
        "design_prompt_male": "A soft-spoken, calm adult male voice with a warm, gentle, relaxed, and soothing delivery",
        "design_prompt_female": "A soft-spoken, calm young adult female voice with a sweet, gentle, relaxed, and soothing delivery",
        "cfg": 1.8,
        "steps": 12,
    },
]


def resolve_voice_style_prompt(preset: dict[str, object], is_clone: bool, gender: str = "male") -> str:
    """Return appropriate VoxCPM2 style description for mode + gender."""
    if is_clone:
        base = str(preset.get("clone_prompt", "")).strip()
        if not base:
            return ""
        return base
    g_key = "design_prompt_female" if gender == "female" else "design_prompt_male"
    return str(preset.get(g_key) or preset.get("design_prompt") or "").strip()


def get_voice_sample_path(style_id: str, gender: str = "male") -> Path | None:
    """Return path to bundled preview sample audio for (style_id, gender) if present."""
    g = "female" if gender == "female" else "male"
    samples_dir = _app_root() / "assets" / "voice_samples"
    for ext in ("mp3", "wav", "ogg"):
        p = samples_dir / f"{style_id}_{g}.{ext}"
        if p.is_file():
            return p
    return None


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
            self.log_line.emit("Installing voxcpm, soundfile & speech-to-text libraries...")
            self._run_streamed([str(pip_exe), "install", "voxcpm", "soundfile", "transformers", "librosa"])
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
