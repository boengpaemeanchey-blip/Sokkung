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


def _load_model(model_id: str, load_denoiser: bool, optimize: bool = False):
    import torch
    from voxcpm import VoxCPM

    if torch.cuda.is_available():
        _emit({"status": "loading", "message": f"Loading {model_id} on GPU ({torch.cuda.get_device_name(0)})..."})
    else:
        _emit({"status": "loading", "message": f"Loading {model_id} on CPU (no CUDA GPU detected)..."})

    cache_dir = os.environ.get("HUGGINGFACE_HUB_CACHE") or None
    try:
        model = VoxCPM.from_pretrained(
            model_id,
            load_denoiser=load_denoiser,
            cache_dir=cache_dir,
            optimize=optimize,
        )
    except Exception:
        if optimize:
            _emit({"status": "loading", "message": "torch.compile optimization unavailable, retrying with optimize=False..."})
            model = VoxCPM.from_pretrained(
                model_id,
                load_denoiser=load_denoiser,
                cache_dir=cache_dir,
                optimize=False,
            )
        else:
            raise
    sr = getattr(getattr(model, "tts_model", None), "sample_rate", 48000)
    _emit({"status": "ready", "sample_rate": int(sr)})
    return model, int(sr)


def _generate_one(model, sample_rate: int, job: dict) -> str:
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

    wav = model.generate(**kwargs)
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
        out = _generate_one(model, sr, item)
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
