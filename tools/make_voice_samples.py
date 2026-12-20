"""Re-make the bundled "Preview Sample" voices (assets/voice_samples) that don't sound like their gender.

Voice Design in VoxCPM picks a random voice each time and sometimes ignores the gender in the prompt, so a
"female" sample can come out male. This script measures every sample's pitch and generates the wrong ones
again with the AI engine (which now retries until the gender fits).

Run it from the project folder with the app's Python, after installing the AI engine in the Voice tab:
    .venv\\Scripts\\python.exe tools\\make_voice_samples.py                  redo only the wrong samples
    .venv\\Scripts\\python.exe tools\\make_voice_samples.py --check          only show each sample's pitch
    .venv\\Scripts\\python.exe tools\\make_voice_samples.py default_female   redo the samples you name
    .venv\\Scripts\\python.exe tools\\make_voice_samples.py --all            redo all 18 samples
The old files are kept in voice_samples_backup\\ so nothing is lost.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QCoreApplication  # noqa: E402

from app.ffmpeg_utils import resolve_binary  # noqa: E402
from app.voice_cloner import (  # noqa: E402
    VOICE_STYLE_PRESETS,
    VoiceCloneWorker,
    VoiceJobItem,
    get_voxcpm_python,
    resolve_voice_style_prompt,
)
from app.voice_pitch import FEMALE_MIN_HZ, MALE_MAX_HZ, gender_mismatch  # noqa: E402

SAMPLES = ROOT / "assets" / "voice_samples"
BACKUP = ROOT / "voice_samples_backup"
GENDERS = ("male", "female")


def _gender(name: str) -> str:
    return name.rsplit("_", 1)[1]


def measure(py: Path, files: list[Path], tmp: Path) -> dict[str, float | None]:
    """Median pitch (Hz) per sample name, measured with the AI environment's numpy."""
    if not files:
        return {}
    ffmpeg = resolve_binary("ffmpeg")
    wavs: dict[str, str] = {}
    for f in files:
        w = tmp / f"probe_{f.stem}.wav"
        subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(f), "-ac", "1", "-ar", "16000", str(w)], check=True)
        wavs[str(w)] = f.stem
    out = subprocess.run(
        [str(py), str(ROOT / "app" / "voice_pitch.py"), *wavs], capture_output=True, text=True, check=True
    )
    res = json.loads(out.stdout.strip().splitlines()[-1])
    return {wavs[k]: v for k, v in res.items() if k in wavs}


def report(pitch: dict[str, float | None]) -> None:
    for name, hz in pitch.items():
        g = _gender(name)
        bad = gender_mismatch(hz, g) > 0
        hz_s = f"{hz:6.1f} Hz" if hz else "   ?    "
        print(f"  {name:28s} {hz_s}  {'WRONG - sounds like the other gender' if bad else 'ok'}")


def _find_sample(name: str) -> Path | None:
    for ext in ("mp3", "wav", "ogg"):
        p = SAMPLES / f"{name}.{ext}"
        if p.is_file():
            return p
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="*", help="samples to redo, e.g. default_female")
    ap.add_argument("--check", action="store_true", help="only report, change nothing")
    ap.add_argument("--all", action="store_true", help="redo every sample")
    args = ap.parse_args()

    py = get_voxcpm_python()
    if py is None:
        print("The AI engine (VoxCPM) is not installed. Install it in the app's Voice tab first.")
        return 1
    _app = QCoreApplication.instance() or QCoreApplication(sys.argv)  # noqa: F841
    presets = {str(p["id"]): p for p in VOICE_STYLE_PRESETS}
    names = [f"{sid}_{g}" for sid in presets for g in GENDERS]
    unknown = [n for n in args.names if n not in names]
    if unknown:
        print("Unknown sample name(s):", ", ".join(unknown))
        print("Known:", ", ".join(names))
        return 2

    print(f"Female voices should be at least {FEMALE_MIN_HZ:.0f} Hz, male voices at most {MALE_MAX_HZ:.0f} Hz.")
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        found = {n: _find_sample(n) for n in names}
        pitch = measure(py, [p for p in found.values() if p], tmp)
        print("Current samples:")
        report(pitch)
        if args.check:
            return 0

        if args.names:
            todo = list(args.names)
        elif args.all:
            todo = names
        else:
            todo = [n for n in names if found[n] is None or gender_mismatch(pitch.get(n), _gender(n)) > 0]
        if not todo:
            print("All samples already sound like their gender. Nothing to do.")
            return 0

        print(f"Generating {len(todo)} sample(s): {', '.join(todo)}")
        jobs = []
        for n in todo:
            sid, g = n.rsplit("_", 1)
            p = presets[sid]
            jobs.append(
                VoiceJobItem(
                    text=str(p.get("sample_text_km") or "សួស្ដីបងប្អូន នេះជាសម្លេងគំរូ។"),
                    output_wav=str(tmp / f"{n}.wav"),
                    style_prompt=resolve_voice_style_prompt(p, is_clone=False, gender=g),
                    cfg_value=float(p.get("cfg", 2.0)),
                    inference_timesteps=int(p.get("steps", 10)),
                    expected_gender=g,
                    tag=n,
                )
            )
        result: dict = {}
        worker = VoiceCloneWorker(jobs)
        worker.status_update.connect(lambda msg: print("   ", msg))
        worker.finished_clone.connect(lambda ok, payload: result.update(ok=ok, payload=payload))
        worker.run()  # run here, in this thread: the script just waits for it
        if not result.get("ok"):
            print("Generation failed:", result.get("payload"))
            return 1

        ffmpeg = resolve_binary("ffmpeg")
        BACKUP.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        written: list[Path] = []
        for n in todo:
            wav = tmp / f"{n}.wav"
            if not wav.is_file():
                print("   no audio came back for", n)
                continue
            old = found.get(n)
            if old is not None:
                shutil.copy2(old, BACKUP / f"{old.stem}_{stamp}{old.suffix}")
            dst = SAMPLES / f"{n}.mp3"
            enc = subprocess.run(
                [ffmpeg, "-y", "-v", "error", "-i", str(wav), "-ac", "1", "-ar", "24000", "-b:a", "64k", str(dst)],
                capture_output=True, text=True,
            )
            if enc.returncode != 0:  # this ffmpeg can't write mp3: keep a wav (the app plays both)
                dst.unlink(missing_ok=True)
                dst = SAMPLES / f"{n}.wav"
                subprocess.run(
                    [ffmpeg, "-y", "-v", "error", "-i", str(wav), "-ac", "1", "-ar", "24000", str(dst)], check=True
                )
            if old is not None and old != dst:
                old.unlink(missing_ok=True)
            written.append(dst)

        print("New samples:")
        report(measure(py, written, tmp))
        print(f"Old files are in {BACKUP}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
