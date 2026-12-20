"""Checks the GPU-aware PyTorch install and the CPU fallback for GPUs a PyTorch build can't run on.

Background: CUDA 12.6 builds of PyTorch have no kernels for RTX 50 (Blackwell,
sm_120) cards, so every GPU call fails with "no kernel image is available for
execution on the device". The installer must pick a matching build and the AI
runners must fall back to the CPU instead of crashing.
"""

from __future__ import annotations

import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import voice_cloner as vc
from app.voice_cloner import NvidiaGpu, choose_torch_build, explain_cuda_error, gpu_needs_repair, parse_nvidia_smi


def test_parse_nvidia_smi() -> None:
    gpus = parse_nvidia_smi("NVIDIA GeForce RTX 5060 Ti, 12.0, 581.57\nNVIDIA GeForce GTX 1060 6GB, 6.1, 566.36\n")
    assert gpus[0] == NvidiaGpu("NVIDIA GeForce RTX 5060 Ti", 12.0, "581.57")
    assert gpus[1].compute_cap == 6.1
    old = parse_nvidia_smi("GeForce GT 730, 472.12\n")  # driver too old for compute_cap
    assert old[0].compute_cap is None and old[0].driver == "472.12"
    assert parse_nvidia_smi("") == []


def test_choose_build() -> None:
    def pick(name: str, cap, drv: str):
        return choose_torch_build([NvidiaGpu(name, cap, drv)])

    b = pick("RTX 5060", 12.0, "581.57")
    assert b.tag == "cu130" and b.index_url == "https://download.pytorch.org/whl/cu130"
    assert b.requirements() == ["torch", "torchaudio"]
    b = pick("RTX 5070", 12.0, "576.02")  # Blackwell on a driver older than 580
    assert b.tag == "cu128" and b.requirements() == ["torch<2.12", "torchaudio<2.12"]
    assert pick("GTX 1060", 6.1, "566.36").tag == "cu126"  # Pascal: only CUDA 12.6 builds
    assert pick("GTX 1060", 6.1, "566.36").below == "2.15"
    assert pick("RTX 3060", 8.6, "581.57").tag == "cu130"
    assert pick("RTX 3060", 8.6, "560.94").tag == "cu126"
    assert pick("GT 730", 3.5, "472.12").tag == "cpu"
    assert pick("GT 730", None, "472.12").tag == "cu126"
    assert choose_torch_build([]).tag == "cpu"
    # the strongest GPU decides
    two = [NvidiaGpu("GT 1030", 6.1, "581.57"), NvidiaGpu("RTX 5090", 12.0, "581.57")]
    assert choose_torch_build(two).tag == "cu130"


def test_hints() -> None:
    msg = "torch.AcceleratorError: CUDA error: no kernel image is available for execution on the device"
    assert "ជួសជុល GPU" in explain_cuda_error(msg) and msg in explain_cuda_error(msg)
    assert explain_cuda_error("other error") == "other error"
    gpus = [NvidiaGpu("RTX 5060", 12.0, "581.57")]
    assert gpu_needs_repair({"ok": False, "available": True, "cuda": "12.6"}, gpus)
    assert not gpu_needs_repair({"ok": True, "available": True}, gpus)
    assert gpu_needs_repair({"ok": False, "available": False, "cuda": None}, gpus)  # CPU-only PyTorch on a GPU PC
    assert not gpu_needs_repair({"ok": False, "available": False, "cuda": None}, [])
    assert not gpu_needs_repair({}, gpus)


class _NoKernel(RuntimeError):
    pass


def _fake_torch(kernels_work: bool) -> types.ModuleType:
    torch = types.ModuleType("torch")
    torch.__version__ = "2.14.0+cu126"
    torch.version = types.SimpleNamespace(cuda="12.6")
    torch.float16, torch.float32 = "f16", "f32"

    class _T:
        def __mul__(self, k):
            return self

        def sum(self):
            return self

        def item(self):
            return 32.0

    def ones(n, device="cpu"):
        if device == "cuda" and not kernels_work:
            raise _NoKernel("CUDA error: no kernel image is available for execution on the device")
        return _T()

    torch.ones = ones
    torch.cuda = types.SimpleNamespace(
        is_available=lambda: True,
        get_device_name=lambda i=0: "NVIDIA GeForce RTX 5060",
        get_device_capability=lambda i=0: (12, 0),
    )
    return torch


def _run_runner_load(runner_name: str, kernels_work: bool, voxcpm_new_api: bool = True):
    events: list[dict] = []
    calls: list[dict] = []
    torch = _fake_torch(kernels_work)
    sys.modules["torch"] = torch

    class VoxCPM:
        tts_model = types.SimpleNamespace(sample_rate=48000)

        @classmethod
        def from_pretrained(cls, model_id, load_denoiser=False, cache_dir=None, optimize=False, **kw):
            if kw and not voxcpm_new_api:
                raise TypeError("unexpected keyword 'device'")
            calls.append({"device": kw.get("device"), "gpu_visible": torch.cuda.is_available()})
            return cls()

    sys.modules["voxcpm"] = types.SimpleNamespace(VoxCPM=VoxCPM)
    mod = __import__(f"app.{runner_name}", fromlist=["x"])
    mod._emit = events.append
    try:
        if runner_name == "voxcpm_runner":
            mod._load_model("openbmb/VoxCPM2", False)
        else:
            class _M:
                def to(self, device):
                    calls.append({"device": device})
                    return self

                def eval(self):
                    return self

            tr = types.ModuleType("transformers")
            tr.WhisperProcessor = types.SimpleNamespace(from_pretrained=lambda *a, **k: object())
            tr.WhisperForConditionalGeneration = types.SimpleNamespace(
                from_pretrained=lambda *a, **k: calls.append({"dtype": k.get("dtype")}) or _M()
            )
            sys.modules["transformers"] = tr
            mod._load_model("Thareah/Tha-ASR")
    finally:
        for k in ("torch", "voxcpm", "transformers"):
            sys.modules.pop(k, None)
    return events, calls, torch


def test_runner_fallback() -> None:
    # RTX 50 + CUDA 12.6 build: fall back to CPU with a warning, never crash
    events, calls, torch = _run_runner_load("voxcpm_runner", kernels_work=False)
    assert calls == [{"device": "cpu", "gpu_visible": False}]
    assert any(e.get("gpu_warning") for e in events) and not torch.cuda.is_available()
    # older voxcpm without a device option still loads, kept off the GPU by the patch
    events, calls, _t = _run_runner_load("voxcpm_runner", kernels_work=False, voxcpm_new_api=False)
    assert calls == [{"device": None, "gpu_visible": False}]
    # a GPU that works stays on the GPU
    events, calls, _t = _run_runner_load("voxcpm_runner", kernels_work=True)
    assert calls == [{"device": None, "gpu_visible": True}]
    assert not any(e.get("gpu_warning") for e in events)
    # speech-to-text runner: CPU + float32 when the GPU can't run kernels
    events, calls, _t = _run_runner_load("asr_runner", kernels_work=False)
    assert {"device": "cpu"} in calls and {"dtype": "f32"} in calls
    assert any(e.get("gpu_warning") for e in events)
    events, calls, _t = _run_runner_load("asr_runner", kernels_work=True)
    assert {"device": "cuda"} in calls and {"dtype": "f16"} in calls


def test_repair_commands(tmp: Path) -> None:
    venv = tmp / ".venv_voxcpm"
    (venv / "Scripts").mkdir(parents=True)
    (venv / "Scripts" / "python.exe").write_text("not a real python")
    cmds: list[list[str]] = []
    orig = (vc.get_voxcpm_venv_dir, vc.query_nvidia_gpus, vc.VoxCpmInstallWorker._run_streamed)
    vc.get_voxcpm_venv_dir = lambda: venv
    vc.query_nvidia_gpus = lambda: [NvidiaGpu("NVIDIA GeForce RTX 5060", 12.0, "581.57")]
    vc.VoxCpmInstallWorker._run_streamed = lambda self, cmd: cmds.append(cmd)
    try:
        done: list = []
        w = vc.VoxCpmInstallWorker(repair=True)
        w.finished_install.connect(lambda ok, msg: done.append((ok, msg)))
        w.run()
    finally:
        vc.get_voxcpm_venv_dir, vc.query_nvidia_gpus, vc.VoxCpmInstallWorker._run_streamed = orig
    assert done and done[0][0], done
    assert cmds[0][1:] == ["uninstall", "-y", "torch", "torchaudio"]
    assert cmds[1][1:] == ["install", "--index-url", "https://download.pytorch.org/whl/cu130", "torch", "torchaudio"]
    assert cmds[2][1:3] == ["install", "voxcpm"]


def test_voice_tab_repair_button() -> None:
    from PySide6.QtWidgets import QApplication

    from PySide6.QtGui import QFontDatabase

    _app = QApplication.instance() or QApplication(sys.argv)
    for fp in (Path(__file__).resolve().parent.parent / "fonts").glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(fp))
    from app.ui.voice_tab import VoiceCloneTab

    tab = VoiceCloneTab()
    gpus = [NvidiaGpu("NVIDIA GeForce RTX 5060", 12.0, "581.57")]
    tab._on_gpu_probed({"ok": False, "available": True, "gpu": "NVIDIA GeForce RTX 5060", "cap": "12.0", "cuda": "12.6"}, gpus)
    assert not tab.btn_repair_gpu.isHidden() and "sm_120" in tab.lbl_engine_status.text()
    tab._on_gpu_probed({"ok": True, "available": True, "gpu": "NVIDIA GeForce RTX 5060"}, gpus)
    assert tab.btn_repair_gpu.isHidden() and "✓" in tab.lbl_engine_status.text()


def main() -> int:
    test_parse_nvidia_smi()
    test_choose_build()
    test_hints()
    test_runner_fallback()
    with tempfile.TemporaryDirectory() as td:
        test_repair_commands(Path(td))
    test_voice_tab_repair_button()
    print("GPU build tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
