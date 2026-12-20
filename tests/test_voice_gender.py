"""Checks the voice gender check: pitch measuring, Voice Design retries, and re-making wrong preview samples.

Runs the real voxcpm_runner.py through VoiceCloneWorker, with a stand-in VoxCPM that returns tones
at chosen pitches (the real model is too big for a test).
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from app import voice_cloner as vc  # noqa: E402
from app.voice_pitch import gender_mismatch, median_pitch_hz  # noqa: E402

FAKE_TORCH = """
__version__ = "0-test"
class version:
    cuda = None
class cuda:
    @staticmethod
    def is_available():
        return False
"""

# Pitch per generate() call comes from FAKE_PITCHES ("120,230" = 1st call 120 Hz, 2nd 230 Hz ...);
# without it a "female" prompt gives 230 Hz and anything else 120 Hz.
FAKE_VOXCPM = """
import os
import numpy as np

class _Tts:
    sample_rate = 24000

class VoxCPM:
    calls = 0

    @classmethod
    def from_pretrained(cls, model_id, **kwargs):
        return cls()

    def __init__(self):
        self.tts_model = _Tts()

    def generate(self, text, **kwargs):
        VoxCPM.calls += 1
        plan = os.environ.get("FAKE_PITCHES")
        if plan:
            vals = [float(v) for v in plan.split(",")]
            f0 = vals[min(VoxCPM.calls - 1, len(vals) - 1)]
        else:
            f0 = 230.0 if "female" in text.lower() else 120.0
        sr = 24000
        t = np.arange(int(sr * 1.5)) / sr
        return (0.3 * sum(np.sin(2 * np.pi * f0 * k * t) / k for k in range(1, 6))).astype(np.float32)
"""


def tone(f0: float, sr: int = 48000, sec: float = 2.0) -> np.ndarray:
    t = np.arange(int(sr * sec)) / sr
    return sum(np.sin(2 * np.pi * f0 * k * t) / k for k in range(1, 8)) * 0.3


def run_worker(items: list) -> tuple[bool, object, list[str]]:
    msgs: list[str] = []
    out: dict = {}
    w = vc.VoiceCloneWorker(items)
    w.status_update.connect(msgs.append)
    w.finished_clone.connect(lambda ok, payload: out.update(ok=ok, payload=payload))
    w.run()
    return out.get("ok", False), out.get("payload"), msgs


def main() -> int:
    from PySide6.QtCore import QCoreApplication

    _app = QCoreApplication(sys.argv)  # noqa: F841

    # Pitch measuring and the gender rule
    for f0 in (110, 140, 210, 300):
        assert abs(median_pitch_hz(tone(f0), 48000) - f0) < 3, f0
    assert abs(median_pitch_hz(np.stack([tone(200), tone(200)], 1), 48000) - 200) < 3  # stereo
    assert median_pitch_hz(np.zeros(48000), 48000) is None
    assert median_pitch_hz(np.zeros(100), 48000) is None
    assert gender_mismatch(130, "female") > 0 and gender_mismatch(210, "female") == 0
    assert gender_mismatch(320, "male") > 0 and gender_mismatch(190, "male") == 0  # excited men stay ok
    assert gender_mismatch(None, "female") == 0 and gender_mismatch(130, "") == 0

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        fake = tmp / "fake_pkgs"
        (fake / "torch").mkdir(parents=True)
        (fake / "voxcpm").mkdir()
        (fake / "torch" / "__init__.py").write_text(textwrap.dedent(FAKE_TORCH))
        (fake / "voxcpm" / "__init__.py").write_text(textwrap.dedent(FAKE_VOXCPM))
        os.environ["PYTHONPATH"] = str(fake)
        vc.get_voxcpm_python = lambda: Path(sys.executable)

        def job(name: str, gender: str, **kw) -> vc.VoiceJobItem:
            return vc.VoiceJobItem(
                text="សួស្ដី", output_wav=str(tmp / f"{name}.wav"),
                style_prompt=kw.pop("style_prompt", "A clear natural voice"), expected_gender=gender, **kw,
            )

        def pitch_of(name: str) -> float:
            data, sr = sf.read(str(tmp / f"{name}.wav"))
            return median_pitch_hz(data, sr)

        # "Female" came out male first: redone once, the female take is kept
        os.environ["FAKE_PITCHES"] = "120,230"
        ok, payload, msgs = run_worker([job("a", "female")])
        assert ok, payload
        retries = [m for m in msgs if "កំពុងបង្កើតម្ដងទៀត" in m]
        assert len(retries) == 1 and "ស្រី" in retries[0], msgs
        assert abs(pitch_of("a") - 230) < 5

        # Never right: stops after 3 tries and keeps the closest one
        os.environ["FAKE_PITCHES"] = "120,150,130"
        ok, payload, msgs = run_worker([job("b", "female")])
        assert ok, payload
        assert len([m for m in msgs if "កំពុងបង្កើតម្ដងទៀត" in m]) == 2, msgs
        assert abs(pitch_of("b") - 150) < 5

        # Right the first time, no gender asked, or a cloned voice (gender comes from the recording): one try
        os.environ["FAKE_PITCHES"] = "120,230"
        ref = tmp / "ref.wav"
        sf.write(str(ref), tone(120, 24000), 24000)
        for name, gender, kw in (("c", "male", {}), ("d", "", {}), ("e", "female", {"reference_wav_path": str(ref)})):
            ok, payload, msgs = run_worker([job(name, gender, **kw)])
            assert ok, payload
            assert not [m for m in msgs if "កំពុងបង្កើតម្ដងទៀត" in m], (name, msgs)
            assert abs(pitch_of(name) - 120) < 5, name

        # Re-making the bundled samples: only the wrong ones change, old files are kept
        del os.environ["FAKE_PITCHES"]
        sys.path.insert(0, str(ROOT / "tools"))
        import make_voice_samples as mvs

        mvs.get_voxcpm_python = lambda: Path(sys.executable)
        samples = tmp / "voice_samples"
        shutil.copytree(ROOT / "assets" / "voice_samples", samples)
        (samples / "calm_soft_male.mp3").unlink()  # a missing sample gets made too
        sf.write(str(samples / "default_female.mp3".replace(".mp3", ".wav")), tone(120, 24000), 24000)
        (samples / "default_female.mp3").unlink()  # a wrong one stored as .wav
        mvs.SAMPLES, mvs.BACKUP = samples, tmp / "backup"
        before = {p.name: p.read_bytes() for p in samples.iterdir()}

        sys.argv = ["make_voice_samples.py", "--check"]
        assert mvs.main() == 0
        assert {p.name: p.read_bytes() for p in samples.iterdir()} == before  # --check changes nothing

        sys.argv = ["make_voice_samples.py"]
        assert mvs.main() == 0
        after = {p.name: p.read_bytes() for p in samples.iterdir()}
        changed = {n for n in after if before.get(n) != after[n]} | (set(before) - set(after))
        assert "calm_soft_male.mp3" in after and "default_female.mp3" in after
        assert "default_female.wav" not in after
        # the real bundle's wrong-gender male samples are redone as well
        assert {"excited_sports_male.mp3", "promo_ad_male.mp3"} <= changed, changed
        assert "female_host_female.mp3" not in changed and "news_anchor_male.mp3" not in changed
        backups = sorted(p.name for p in (tmp / "backup").iterdir())
        # every replaced file is backed up (the missing calm_soft_male had nothing to back up)
        assert [b.rsplit("_", 2)[0] + Path(b).suffix for b in backups] == [
            "default_female.wav", "excited_sports_male.mp3", "promo_ad_male.mp3"], backups
        res = mvs.measure(Path(sys.executable), [samples / "default_female.mp3"], tmp)
        assert gender_mismatch(res["default_female"], "female") == 0, res

        sys.argv = ["make_voice_samples.py", "nope_female"]
        assert mvs.main() == 2

    print("Voice gender tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
