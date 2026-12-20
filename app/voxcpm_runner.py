"""Standalone VoxCPM2 inference runner executed inside the AI Python environment.

Reads a JSON job file (argv[1]) or runs in persistent JSON-line mode (--server)
so the 2B model stays warm on GPU across multiple generations.
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path


def _emit(obj: dict) -> None:
    # ASCII-only JSON: Windows pipes default to a legacy code page (cp1252)
    # that cannot encode Khmer, so escape non-ASCII as \uXXXX.
    sys.stdout.write(json.dumps(obj, ensure_ascii=True) + "\n")
    sys.stdout.flush()


def _gpu_usable(torch) -> tuple[bool, str]:
    """(True, GPU name) if this PyTorch build can run kernels on the GPU, else (False, reason).

    A PyTorch build without kernels for the GPU generation (e.g. CUDA 12.6 builds
    on an RTX 50 card) reports CUDA as available but every kernel fails with
    "no kernel image is available for execution on the device".
    """
    if os.environ.get("ONC_FORCE_CPU") == "1":
        return False, "CPU mode"
    if not torch.cuda.is_available():
        return False, "no CUDA GPU"
    name, sm = "GPU", ""
    try:
        name = torch.cuda.get_device_name(0)
        maj, mi = torch.cuda.get_device_capability(0)
        sm = f"sm_{maj}{mi}"
        x = torch.ones(16, device="cuda")
        if float((x * 2).sum().item()) != 32.0:
            raise RuntimeError("wrong result")
        return True, name
    except Exception as exc:
        first = (str(exc).strip().splitlines() or [repr(exc)])[0][:160]
        return False, f"{name} {sm} not supported by PyTorch {torch.__version__} (CUDA {torch.version.cuda}): {first}"


def _force_cpu(torch) -> None:
    """Keep every library on the CPU from here on (the GPU can't run this PyTorch build)."""
    torch.cuda.is_available = lambda: False


def _load_model(model_id: str, load_denoiser: bool, optimize: bool = False):
    import torch

    gpu_ok, info = _gpu_usable(torch)
    extra: dict = {}
    if gpu_ok:
        _emit({"status": "loading", "message": f"Loading {model_id} on GPU ({info})..."})
    elif torch.cuda.is_available():
        _force_cpu(torch)
        extra["device"] = "cpu"
        _emit({
            "status": "loading",
            "gpu_warning": True,
            "message": f"GPU can't be used ({info}). Using CPU, which is much slower. "
                       "Click '🛠 ជួសជុល GPU' in the Voice tab to install the PyTorch build for this GPU.",
        })
    else:
        _emit({"status": "loading", "message": f"Loading {model_id} on CPU ({info})..."})

    from voxcpm import VoxCPM

    cache_dir = os.environ.get("HUGGINGFACE_HUB_CACHE") or None

    def _load(opt: bool):
        kwargs = dict(load_denoiser=load_denoiser, cache_dir=cache_dir, optimize=opt, **extra)
        try:
            return VoxCPM.from_pretrained(model_id, **kwargs)
        except TypeError:
            if "device" not in kwargs:
                raise
            kwargs.pop("device")  # older voxcpm without a device option: the CPU patch above applies
            return VoxCPM.from_pretrained(model_id, **kwargs)

    try:
        model = _load(optimize)
    except Exception:
        if optimize:
            _emit({"status": "loading", "message": "torch.compile optimization unavailable, retrying with optimize=False..."})
            model = _load(False)
        else:
            raise
    sr = getattr(getattr(model, "tts_model", None), "sample_rate", 48000)
    _emit({"status": "ready", "sample_rate": int(sr)})
    return model, int(sr)


GENDER_RETRIES = 2  # extra tries when a Voice Design result doesn't sound like the chosen gender


def _gender_checker():
    try:
        from voice_pitch import gender_mismatch, median_pitch_hz  # same folder as this script
    except Exception:
        return None
    return lambda wav, sr, gender: gender_mismatch(median_pitch_hz(wav, sr), gender)


def _generate_one(model, sample_rate: int, job: dict, index: int = 0) -> str:
    import soundfile as sf

    text = str(job.get("text", "")).strip()
    out_wav = str(job.get("output_wav", "")).strip()
    if not text or not out_wav:
        raise ValueError("Missing text or output_wav.")

    ref_wav = str(job.get("reference_wav_path") or "").strip() or None
    prompt_wav = str(job.get("prompt_wav_path") or "").strip() or None
    prompt_text = str(job.get("prompt_text") or "").strip() or None
    style_prompt = str(job.get("style_prompt") or "").strip().strip("()")

    # Style control uses Controllable Cloning (reference_wav_path) or Voice Design,
    # rather than verbatim continuation (prompt_wav_path + prompt_text).
    if style_prompt:
        if prompt_wav and not ref_wav:
            ref_wav = prompt_wav
        prompt_wav = None
        prompt_text = None
        if not text.startswith("("):
            text = f"({style_prompt}){text}"

    # Ultimate cloning requires both prompt_wav and verbatim prompt_text;
    # otherwise fall back cleanly to zero-shot reference_wav_path.
    if prompt_wav and not prompt_text:
        if not ref_wav:
            ref_wav = prompt_wav
        prompt_wav = None

    if ref_wav and not Path(ref_wav).is_file():
        raise FileNotFoundError(f"Reference audio not found: {ref_wav}")
    if prompt_wav and not Path(prompt_wav).is_file():
        raise FileNotFoundError(f"Prompt audio not found: {prompt_wav}")

    kwargs: dict = {
        "text": text,
        "cfg_value": float(job.get("cfg_value", 2.0)),
        "inference_timesteps": int(job.get("inference_timesteps", 10)),
        "normalize": bool(job.get("normalize", False)),
        "denoise": bool(job.get("denoise", False)),
    }
    if ref_wav:
        kwargs["reference_wav_path"] = ref_wav
    if prompt_wav and prompt_text:
        kwargs["prompt_wav_path"] = prompt_wav
        kwargs["prompt_text"] = prompt_text

    # Voice Design picks a random voice each time and doesn't always follow the gender in the prompt:
    # check the pitch and try again (keeping the closest result) instead of handing back the wrong voice.
    gender = str(job.get("expected_gender") or "").strip().lower()
    check = _gender_checker() if gender in ("male", "female") and not ref_wav and not prompt_wav else None
    tries = 1 + (GENDER_RETRIES if check else 0)
    wav, best_miss = None, None
    for attempt in range(tries):
        out = model.generate(**kwargs)
        if check is None:
            wav = out
            break
        try:
            miss = float(check(out, sample_rate, gender))
        except Exception:
            miss = 0.0
        if best_miss is None or miss < best_miss:
            wav, best_miss = out, miss
        if miss <= 0.0:
            break
        if attempt + 1 < tries:
            _emit({"status": "retry_gender", "index": index, "attempt": attempt + 2, "tries": tries, "gender": gender})
    out_path = Path(out_wav)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_path), wav, sample_rate)
    return str(out_path)


def run_job_file(job_path: str) -> int:
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    payload = json.loads(Path(job_path).read_text(encoding="utf-8"))
    if payload.get("hf_home"):
        os.environ["HF_HOME"] = str(payload["hf_home"])
        os.environ["HUGGINGFACE_HUB_CACHE"] = str(Path(payload["hf_home"]) / "hub")

    model_id = str(payload.get("model_id", "openbmb/VoxCPM2"))
    load_denoiser = bool(payload.get("load_denoiser", False))
    optimize = bool(payload.get("optimize", False))
    model, sr = _load_model(model_id, load_denoiser, optimize=optimize)

    items = payload.get("items", [])
    results: list[dict] = []
    total = max(1, len(items))
    for idx, item in enumerate(items):
        _emit({"status": "generating", "index": idx, "total": total})
        out = _generate_one(model, sr, item, idx)
        results.append({"index": idx, "output_wav": out, "tag": item.get("tag")})

    _emit({"status": "done", "results": results})
    return 0


def main() -> int:
    try:
        if len(sys.argv) < 2:
            raise ValueError("Usage: voxcpm_runner.py <job.json>")
        return run_job_file(sys.argv[1])
    except Exception as exc:
        _emit({"status": "error", "message": f"{exc}\n{traceback.format_exc()[-1000:]}"})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
