"""Standalone Khmer speech-to-text runner executed inside the AI Python environment.

Reads a JSON job file (argv[1]) listing 16 kHz mono WAV files, splits each one
at pauses, transcribes every chunk with a Khmer Whisper model, and prints JSON
lines that the main app turns into timed caption segments.
"""

from __future__ import annotations

import json
import os
import re
import sys
import traceback
from pathlib import Path

SAMPLE_RATE = 16000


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


def plan_chunks(
    intervals: list[tuple[float, float]],
    total_sec: float,
    max_sec: float = 8.0,
    merge_gap_sec: float = 0.35,
    min_sec: float = 0.3,
) -> list[tuple[float, float]]:
    """Turn voiced intervals (seconds) into caption-sized chunks.

    Close intervals are joined while the result stays within max_sec, long
    intervals are cut into equal pieces of at most max_sec, and blips shorter
    than min_sec are dropped.
    """
    cleaned = sorted((max(0.0, float(s)), min(float(total_sec), float(e))) for s, e in intervals if e > s)
    merged: list[list[float]] = []
    for s, e in cleaned:
        if merged and s - merged[-1][1] <= merge_gap_sec and e - merged[-1][0] <= max_sec:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])

    chunks: list[tuple[float, float]] = []
    for s, e in merged:
        length = e - s
        if length < min_sec:
            continue
        pieces = max(1, int(-(-length // max_sec)))  # ceil
        step = length / pieces
        for i in range(pieces):
            chunks.append((round(s + i * step, 3), round(s + (i + 1) * step, 3)))
    return chunks


def clean_text(text: str) -> str:
    """Collapse whitespace and strip stray punctuation the model sometimes adds."""
    text = re.sub(r"\s+", " ", text or "").strip()
    return text.strip(" .,-–")


def _load_model(model_id: str):
    import torch
    from transformers import WhisperForConditionalGeneration, WhisperProcessor

    use_cuda, info = _gpu_usable(torch)
    if not use_cuda and torch.cuda.is_available():
        _force_cpu(torch)
        _emit({
            "status": "loading",
            "gpu_warning": True,
            "message": f"GPU can't be used ({info}). Using CPU (slower). "
                       "Click '🛠 ជួសជុល GPU' in the Voice tab to install the PyTorch build for this GPU.",
        })
    device = "cuda" if use_cuda else "cpu"
    dtype = torch.float16 if use_cuda else torch.float32
    where = f"GPU ({info})" if use_cuda else "CPU"
    _emit({"status": "loading", "message": f"Loading {model_id} on {where}..."})

    cache_dir = os.environ.get("HUGGINGFACE_HUB_CACHE") or None
    processor = WhisperProcessor.from_pretrained(model_id, cache_dir=cache_dir)
    try:
        model = WhisperForConditionalGeneration.from_pretrained(model_id, cache_dir=cache_dir, dtype=dtype)
    except TypeError:
        model = WhisperForConditionalGeneration.from_pretrained(model_id, cache_dir=cache_dir, torch_dtype=dtype)
    model = model.to(device).eval()
    _emit({"status": "ready", "message": f"Speech model ready on {where}."})
    return processor, model, device, dtype


def _transcribe_file(processor, model, device, dtype, wav_path: str, opts: dict) -> list[dict]:
    import librosa
    import numpy as np
    import torch

    audio, _ = librosa.load(wav_path, sr=SAMPLE_RATE, mono=True)
    total_sec = len(audio) / SAMPLE_RATE
    if total_sec <= 0:
        return []

    max_sec = float(opts.get("max_chunk_sec", 6.0))
    voiced = librosa.effects.split(audio, top_db=float(opts.get("top_db", 35)), frame_length=1024, hop_length=256)
    # Long stretches without a clear pause: look again for softer pauses inside
    # them, so chunks end between words instead of being cut mid-word.
    spans = [(int(a), int(b)) for a, b in voiced]
    for top_db in (26.0, 18.0, 12.0):
        refined: list[tuple[int, int]] = []
        for a, b in spans:
            if (b - a) / SAMPLE_RATE <= max_sec:
                refined.append((a, b))
                continue
            inner = librosa.effects.split(audio[a:b], top_db=top_db, frame_length=1024, hop_length=256)
            refined.extend((a + int(x), a + int(y)) for x, y in inner) if len(inner) > 1 else refined.append((a, b))
        spans = refined
    intervals = [(a / SAMPLE_RATE, b / SAMPLE_RATE) for a, b in spans]
    chunks = plan_chunks(intervals, total_sec, max_sec=max_sec)

    pad = 0.1
    batch_size = int(opts.get("batch_size", 8))
    num_beams = int(opts.get("num_beams", 3))
    segments: list[dict] = []
    for b0 in range(0, len(chunks), batch_size):
        batch = chunks[b0 : b0 + batch_size]
        clips = []
        for s, e in batch:
            a = max(0, int((s - pad) * SAMPLE_RATE))
            z = min(len(audio), int((e + pad) * SAMPLE_RATE))
            clips.append(np.asarray(audio[a:z], dtype=np.float32))
        feats = processor(clips, sampling_rate=SAMPLE_RATE, return_tensors="pt").input_features
        feats = feats.to(device=device, dtype=dtype)
        with torch.inference_mode():
            ids = model.generate(
                feats,
                language=str(opts.get("language", "km")),
                task="transcribe",
                num_beams=num_beams,
                max_new_tokens=220,
            )
        texts = processor.batch_decode(ids, skip_special_tokens=True)
        for (s, e), txt in zip(batch, texts):
            txt = clean_text(txt)
            if txt:
                segments.append({"start": s, "end": e, "text": txt})
        _emit({"status": "chunk", "done": min(b0 + batch_size, len(chunks)), "total": len(chunks)})
    return segments


def run_job_file(job_path: str) -> int:
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    payload = json.loads(Path(job_path).read_text(encoding="utf-8"))
    if payload.get("hf_home"):
        os.environ["HF_HOME"] = str(payload["hf_home"])
        os.environ["HUGGINGFACE_HUB_CACHE"] = str(Path(payload["hf_home"]) / "hub")

    processor, model, device, dtype = _load_model(str(payload.get("model_id", "Thareah/Tha-ASR")))
    opts = payload.get("options", {}) or {}
    items = payload.get("items", [])
    total = max(1, len(items))
    for idx, item in enumerate(items):
        _emit({"status": "transcribing", "index": idx, "total": total, "tag": item.get("tag")})
        try:
            segs = _transcribe_file(processor, model, device, dtype, str(item["wav"]), opts)
            _emit({"status": "result", "tag": item.get("tag"), "segments": segs})
        except Exception as exc:  # keep going with the other videos
            _emit({"status": "item_error", "tag": item.get("tag"), "message": str(exc)})
    _emit({"status": "done"})
    return 0


def main() -> int:
    try:
        if len(sys.argv) < 2:
            raise ValueError("Usage: asr_runner.py <job.json>")
        return run_job_file(sys.argv[1])
    except Exception as exc:
        _emit({"status": "error", "message": f"{exc}\n{traceback.format_exc()[-1000:]}"})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
