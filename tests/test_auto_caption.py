"""Checks the Khmer auto-caption pipeline without downloading the AI model.

A stand-in runner replaces the real speech model, so this verifies audio
extraction, the runner protocol, timeline mapping and the UI hookup.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

import app.auto_caption as ac
from app.asr_runner import clean_text, plan_chunks
from app.ffmpeg_utils import probe_video
from app.models import VideoEditSettings, VideoItem


def test_plan_chunks() -> None:
    # Close intervals merge, a long one is split, a blip is dropped.
    chunks = plan_chunks([(0.0, 1.0), (1.2, 2.0), (5.0, 5.1), (6.0, 23.0)], total_sec=30.0, max_sec=8.0)
    assert chunks[0] == (0.0, 2.0), chunks
    assert all(e - s <= 8.0 + 1e-6 for s, e in chunks), chunks
    assert not any(s == 5.0 for s, _ in chunks), chunks
    assert len(chunks) == 1 + 3, chunks  # 17 s -> 3 pieces
    assert clean_text("  សួស្ដី   បង . ") == "សួស្ដី បង"


def test_short_phrases() -> None:
    from app.caption_animation import split_spoken_syllables

    t = "ជើងតែម្ដង"
    assert [t[a:b] for a, b in split_spoken_syllables(t)] == ["ជើង", "តែ", "ម្ដង"]
    raw = [{"start": 4.0, "end": 10.0, "text": "ទាំងខាងក្រៅ ទាំងស្ទូច ទាំងអស់ ល្បងនេះគេរៀបអោយស្អាតជើងតែម្ដង ចុះម៉ូតផ្ទះចឹងថ្លៃម៉ាន់ដែរ"}]
    ph = ac.split_into_phrases(raw)
    assert len(ph) >= 4, ph
    assert all(len(p["text"]) <= ac.MAX_PHRASE_CHARS * 1.5 for p in ph), ph
    assert ph[0]["start"] == 4.0 and ph[-1]["end"] == 10.0
    assert all(ph[i]["end"] == ph[i + 1]["start"] for i in range(len(ph) - 1))  # one at a time, no overlap
    joined = "".join(p["text"] for p in ph).replace(" ", "")
    assert joined == raw[0]["text"].replace(" ", "")  # nothing lost
    assert not any(p["text"].startswith("ង") for p in ph)  # finals stay on their word


def test_timeline_mapping() -> None:
    item = VideoItem(path="x.mp4", duration=20.0)
    edit = VideoEditSettings(trim_start_sec=2.0, trim_end_cut_sec=3.0, speed=2.0)
    raw = [
        {"start": 0.5, "end": 1.5, "text": "trimmed away"},
        {"start": 3.0, "end": 5.0, "text": "A"},
        {"start": 16.0, "end": 19.0, "text": "B"},
        {"start": 4.0, "end": 6.0, "text": "  "},
    ]
    segs = ac.map_to_output_timeline(raw, item, edit)
    assert [s.text for s in segs] == ["A", "B"], segs
    assert (segs[0].start_sec, segs[0].end_sec) == (0.5, 1.5)
    assert (segs[1].start_sec, segs[1].end_sec) == (7.0, 7.5)  # clipped at 17 s


FAKE_RUNNER = textwrap.dedent(
    '''
    import json, sys
    job = json.load(open(sys.argv[1], encoding="utf-8"))
    print(json.dumps({"status": "loading", "message": "fake model"}), flush=True)
    for i, it in enumerate(job["items"]):
        assert job["options"]["language"] == "km"
        print(json.dumps({"status": "transcribing", "index": i, "total": len(job["items"]), "tag": it["tag"]}), flush=True)
        segs = [{"start": 0.2, "end": 1.0, "text": "សួស្ដីបងប្អូន"}, {"start": 1.2, "end": 1.9, "text": "សាកល្បង"}]
        print(json.dumps({"status": "result", "tag": it["tag"], "segments": segs}, ensure_ascii=False), flush=True)
    print(json.dumps({"status": "done"}), flush=True)
    '''
)


def test_worker_and_ui(tmp: Path) -> None:
    vid = tmp / "talk.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=2", "-f", "lavfi", "-i",
         "sine=f=300:d=2", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(vid)],
        check=True, capture_output=True,
    )
    wav = ac.extract_speech_wav(vid, tmp / "speech.wav")
    m = probe_video(vid)
    assert wav.is_file() and wav.stat().st_size > 16000 * 2  # ~2 s of 16 kHz s16 mono

    runner = tmp / "fake_runner.py"
    runner.write_text(FAKE_RUNNER, encoding="utf-8")
    ac.get_voxcpm_python = lambda: Path(sys.executable)
    ac.get_asr_runner_path = lambda: runner

    from app.ui import main_window as mw

    mw.AutoCaptionWorker = ac.AutoCaptionWorker
    win = mw.MainWindow()
    win._enc_thread.wait(5000)
    win._add_video_paths([vid])
    assert len(win.videos) == 1 and win.videos[0].has_audio == m["has_audio"]
    mw.QMessageBox.question = staticmethod(lambda *a, **k: mw.QMessageBox.StandardButton.Yes)
    mw.QMessageBox.information = staticmethod(lambda *a, **k: None)
    mw.QMessageBox.warning = staticmethod(lambda *a, **k: (_ for _ in ()).throw(AssertionError(a[2])))
    win._toggle_auto_caption()
    w = win._auto_caption_worker
    assert w is not None
    while w.isRunning():
        QCoreApplication.processEvents()
        w.wait(50)
    QCoreApplication.processEvents()
    segs = win.videos[0].custom_segments
    assert [s.text for s in segs] == ["សួស្ដីបងប្អូន", "សាកល្បង"], segs
    assert segs[1].start_sec == 1.2 and win.caption_mode == "per_video"
    assert "AI" in win.btn_auto_caption.text()
    win.close()


def main() -> int:
    app = QApplication(sys.argv)  # noqa: F841
    test_plan_chunks()
    test_short_phrases()
    test_timeline_mapping()
    with tempfile.TemporaryDirectory() as td:
        test_worker_and_ui(Path(td))
    print("Auto caption tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
