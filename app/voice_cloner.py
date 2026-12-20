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
    expected_gender: str = ""  # "male" / "female" for Voice Design: redo results that sound like the other one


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


# ---------------------------------------------------------------------- GPU / PyTorch build
TORCH_INDEX = "https://download.pytorch.org/whl/{tag}"


@dataclass
class NvidiaGpu:
    name: str
    compute_cap: float | None  # e.g. 12.0 for RTX 50 (Blackwell), 8.6 for RTX 30; None if the driver can't say
    driver: str


@dataclass
class TorchBuild:
    """Which PyTorch wheel index fits this PC's GPU."""

    tag: str  # "cu130", "cu128", "cu126" or "cpu"
    reason: str
    below: str | None = None  # newest torch with this build is older than this version (e.g. "2.12")

    @property
    def index_url(self) -> str:
        return TORCH_INDEX.format(tag=self.tag)

    def requirements(self) -> list[str]:
        if self.below:
            return [f"torch<{self.below}", f"torchaudio<{self.below}"]
        return ["torch", "torchaudio"]


def _driver_major(driver: str) -> int:
    try:
        return int(str(driver).strip().split(".")[0])
    except (ValueError, IndexError):
        return 0


def parse_nvidia_smi(text: str) -> list[NvidiaGpu]:
    """Parse `nvidia-smi --query-gpu=name,compute_cap,driver_version --format=csv,noheader` output."""
    gpus: list[NvidiaGpu] = []
    for line in (text or "").splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) < 2 or not parts[0]:
            continue
        if len(parts) >= 3:
            name, cap_s, drv = parts[0], parts[1], parts[2]
        else:
            name, cap_s, drv = parts[0], "", parts[1]
        try:
            cap = float(cap_s)
        except ValueError:
            cap = None
        gpus.append(NvidiaGpu(name, cap, drv))
    return gpus


def query_nvidia_gpus() -> list[NvidiaGpu]:
    """NVIDIA GPUs on this PC (empty if there is none or no NVIDIA driver)."""
    for fields in ("name,compute_cap,driver_version", "name,driver_version"):
        try:
            r = subprocess.run(
                ["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader"],
                capture_output=True, text=True, timeout=10, **_subprocess_kwargs(),
            )
        except Exception:
            return []
        if r.returncode == 0 and r.stdout.strip():
            return parse_nvidia_smi(r.stdout)
    return []


def choose_torch_build(gpus: list[NvidiaGpu]) -> TorchBuild:
    """Pick the PyTorch build whose GPU kernels include this GPU generation.

    CUDA 12.6 builds stop at Hopper (sm_90): an RTX 50 card (Blackwell, sm_120)
    then fails with "no kernel image is available for execution on the device".
    CUDA 13 builds cover Turing (RTX 20) to Blackwell but need NVIDIA driver 580+.
    Maxwell / Pascal / Volta (GTX 900 / 10, Titan V) are only in the CUDA 12.6 builds.
    """
    if not gpus:
        return TorchBuild("cpu", "No NVIDIA GPU found: installing PyTorch for CPU.")
    g = max(gpus, key=lambda x: x.compute_cap or 0.0)
    drv = _driver_major(g.driver)
    if g.compute_cap is None:
        return TorchBuild("cu126", f"{g.name}: GPU generation unknown (old driver), installing PyTorch CUDA 12.6.")
    sm = f"sm_{int(round(g.compute_cap * 10))}"
    if g.compute_cap < 5.0:
        return TorchBuild("cpu", f"{g.name} ({sm}) is too old for PyTorch GPU builds: installing PyTorch for CPU.")
    if g.compute_cap >= 10.0:
        if drv >= 580:
            return TorchBuild("cu130", f"{g.name} ({sm}, Blackwell) detected: installing PyTorch CUDA 13.0.")
        return TorchBuild(
            "cu128",
            f"{g.name} ({sm}, Blackwell) with driver {g.driver}: installing PyTorch CUDA 12.8 "
            "(update the NVIDIA driver to 580+ for the newest builds).",
            below="2.12",
        )
    if g.compute_cap < 7.5:
        return TorchBuild("cu126", f"{g.name} ({sm}) detected: installing PyTorch CUDA 12.6 (last builds for this GPU).", below="2.15")
    if drv >= 580:
        return TorchBuild("cu130", f"{g.name} ({sm}) detected: installing PyTorch CUDA 13.0.")
    return TorchBuild("cu126", f"{g.name} ({sm}) with driver {g.driver}: installing PyTorch CUDA 12.6.", below="2.15")


_PROBE_SCRIPT = r"""
import json
r = {"ok": False}
try:
    import torch
    r["torch"] = torch.__version__
    r["cuda"] = torch.version.cuda
    r["available"] = bool(torch.cuda.is_available())
    try:
        r["archs"] = list(torch.cuda.get_arch_list())
    except Exception:
        r["archs"] = []
    if r["available"]:
        r["gpu"] = torch.cuda.get_device_name(0)
        maj, mi = torch.cuda.get_device_capability(0)
        r["cap"] = "%d.%d" % (maj, mi)
        try:
            x = torch.ones(16, device="cuda")
            r["ok"] = float((x * 2).sum().item()) == 32.0
        except Exception as exc:
            r["error"] = str(exc).strip().splitlines()[0][:300]
except Exception as exc:
    r["error"] = str(exc).strip().splitlines()[0][:300] if str(exc).strip() else repr(exc)
print("PROBE" + json.dumps(r))
"""


def probe_ai_gpu(py: Path | None = None) -> dict:
    """Ask the AI environment's PyTorch whether it can really run on this PC's GPU.

    Returns keys: ok (GPU kernels run), available (CUDA visible), gpu, cap, torch,
    cuda, archs, error. Empty dict if the AI environment can't be started.
    """
    py = py or get_voxcpm_python()
    if py is None:
        return {}
    try:
        r = subprocess.run(
            [str(py), "-c", _PROBE_SCRIPT], capture_output=True, text=True, timeout=90, **_subprocess_kwargs()
        )
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    for line in (r.stdout or "").splitlines():
        if line.startswith("PROBE"):
            try:
                return json.loads(line[5:])
            except json.JSONDecodeError:
                break
    return {"ok": False, "error": (r.stderr or r.stdout or "").strip()[-300:]}


def gpu_needs_repair(probe: dict, gpus: list[NvidiaGpu]) -> bool:
    """True when this PC has a usable NVIDIA GPU but the installed PyTorch can't use it."""
    if not probe or probe.get("ok"):
        return False
    if probe.get("available"):
        return True  # CUDA is visible but kernels fail: wrong build for this GPU generation
    return bool(gpus) and choose_torch_build(gpus).tag != "cpu" and not str(probe.get("cuda") or "")


def explain_cuda_error(message: str) -> str:
    """Add a short Khmer hint to well-known PyTorch GPU errors."""
    low = (message or "").lower()
    if "no kernel image" in low or "nokernelimage" in low or "not compatible with the current pytorch" in low:
        return (
            "GPU របស់បងថ្មីជាង (ឬចាស់ជាង) PyTorch ដែលបានដំឡើង។ សូមចូល Tab 'Clone សម្លេង' "
            "ហើយចុច '🛠 ជួសជុល GPU' ដើម្បីដំឡើង PyTorch ដែលត្រូវនឹង GPU។\n\n" + message
        )
    return message


class GpuProbeWorker(QThread):
    """Runs probe_ai_gpu + query_nvidia_gpus off the UI thread."""

    probed = Signal(dict, list)

    def run(self) -> None:
        gpus = query_nvidia_gpus()
        self.probed.emit(probe_ai_gpu(), gpus)


class VoxCpmInstallWorker(QThread):
    """Installs PyTorch (built for this PC's GPU) + voxcpm + soundfile into an isolated venv.

    repair=True keeps the environment and only swaps PyTorch for the build that
    matches the GPU (fixes "no kernel image is available for execution on the device").
    """

    log_line = Signal(str)
    finished_install = Signal(bool, str)

    def __init__(self, parent=None, repair: bool = False) -> None:
        super().__init__(parent)
        self.repair = repair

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

            build = choose_torch_build(query_nvidia_gpus())
            self.log_line.emit(build.reason)
            pinned: list[str] = []
            if self.repair:
                pinned = self._installed_torch_pins(py_exe, build)
                self.log_line.emit("Removing the PyTorch build that does not fit this GPU...")
                self._run_streamed([str(pip_exe), "uninstall", "-y", "torch", "torchaudio"])
            base = [str(pip_exe), "install", "--index-url", build.index_url]
            if pinned:
                try:
                    # same version as before, built for this GPU, so other AI libraries keep matching
                    self._run_streamed(base + pinned)
                except RuntimeError:
                    self.log_line.emit("Same version not available for this GPU build, installing the newest one...")
                    self._run_streamed(base + build.requirements())
            else:
                self._run_streamed(base + build.requirements())
            self.log_line.emit("Installing voxcpm, soundfile & speech-to-text libraries...")
            self._run_streamed([str(pip_exe), "install", "voxcpm", "soundfile", "transformers", "librosa"])

            probe = probe_ai_gpu(py_exe)
            if probe.get("ok"):
                where = f"GPU: {probe.get('gpu', 'NVIDIA')} (PyTorch {probe.get('torch', '')})"
            elif build.tag == "cpu":
                where = "CPU"
            else:
                where = f"CPU (GPU check failed: {probe.get('error') or 'CUDA not available'})"
            done = "PyTorch repaired" if self.repair else "VoxCPM2 AI Engine installed successfully!"
            self.finished_install.emit(True, f"{done}\n{where}")
        except Exception as exc:
            self.finished_install.emit(False, str(exc))

    def _installed_torch_pins(self, py_exe: Path, build: TorchBuild) -> list[str]:
        """['torch==X', 'torchaudio==Y'] for the installed versions, if the new build has them."""
        try:
            r = subprocess.run(
                [str(py_exe), "-c", "import torch, torchaudio; print(torch.__version__, torchaudio.__version__)"],
                capture_output=True, text=True, timeout=90, **_subprocess_kwargs(),
            )
            tv, av = r.stdout.split()[:2]
        except Exception:
            return []
        tv, av = tv.split("+")[0], av.split("+")[0]
        if build.below:
            def _key(v: str) -> tuple:
                return tuple(int(x) for x in v.split(".")[:2] if x.isdigit())
            if _key(tv) >= _key(build.below):
                return []
        return [f"torch=={tv}", f"torchaudio=={av}"]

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
                    "expected_gender": it.expected_gender,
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
                        elif st == "retry_gender":
                            g = "ស្រី" if ev.get("gender") == "female" else "ប្រុស"
                            self.status_update.emit(
                                f"សម្លេងចេញមិនដូចសម្លេង{g} កំពុងបង្កើតម្ដងទៀត ({ev.get('attempt', 2)}/{ev.get('tries', 3)})..."
                            )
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
                self.finished_clone.emit(False, explain_cuda_error(last_err or stderr_tail or f"VoxCPM exited ({ret})"))
                return

            self.finished_clone.emit(True, results)
        except Exception as exc:
            self.finished_clone.emit(False, str(exc))
        finally:
            tmp_job.unlink(missing_ok=True)
