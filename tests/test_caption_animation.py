"""Checks caption motion graphics: Khmer-safe splitting, frames, preview hookup and export."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QColor, QFontDatabase, QImage, QPainter, Qt
from PySide6.QtWidgets import QApplication

from app.caption_animation import ANIMATIONS, AnimatedCaption, AnimatedTrack, split_syllables, split_units
from app.models import CaptionSegment, CaptionStyle, ExportSettings, VideoEditSettings, VideoItem

ROOT = Path(__file__).resolve().parent.parent
W, H = 540, 960


def _paint(a: AnimatedCaption, t: float, dur: float) -> QImage:
    img = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    a.paint(p, t, dur)
    p.end()
    return img


def _count(img: QImage, pred, step: int = 2) -> int:
    n = 0
    for y in range(0, img.height(), step):
        for x in range(0, img.width(), step):
            if pred(img.pixelColor(x, y)):
                n += 1
    return n


def opaque(c: QColor) -> bool:
    return c.alpha() > 128


def yellow(c: QColor) -> bool:
    return c.alpha() > 200 and c.red() > 200 and c.green() > 180 and c.blue() < 90


def test_splitting() -> None:
    # Coeng clusters stay whole: ស្រ is one syllable, never ស្ | រ
    assert [("ស្រលាញ់")[a:b] for a, b in split_syllables("ស្រលាញ់")] == ["ស្រ", "លា", "ញ់"]
    assert [("ខ្ញុំ")[a:b] for a, b in split_syllables("ខ្ញុំ")] == ["ខ្ញុំ"]
    t = "សួស្ដី បងប្អូន\u200bទាំងអស់គ្នា"
    assert [t[a:b] for a, b in split_units(t)] == ["សួស្ដី", "បងប្អូន", "ទាំងអស់គ្នា"]
    t2 = "ខ្ញុំស្រលាញ់ប្រទេសកម្ពុជាណាស់"
    groups = [t2[a:b] for a, b in split_units(t2)]
    assert "".join(groups) == t2 and len(groups) >= 3, groups


def test_frames() -> None:
    base = CaptionStyle(font_family="AKbalthom Freedom Plus", font_size=60, outline_enabled=False, shadow_enabled=False)
    text = "សួស្ដី បងប្អូន ទាំងអស់គ្នា"

    for kind in ANIMATIONS:
        a = AnimatedCaption(text, CaptionStyle(**{**base.__dict__, "animation": kind}), W, H)
        end = _count(_paint(a, 2.0, 3.0), opaque)
        assert end > 50, (kind, end)

    pop = AnimatedCaption(text, CaptionStyle(**{**base.__dict__, "animation": "pop"}), W, H)
    assert _count(_paint(pop, 0.02, 3.0), opaque) < _count(_paint(pop, 1.0, 3.0), opaque)
    assert pop.state_key(0.05, 3.0, 30) != pop.state_key(0.10, 3.0, 30)
    assert pop.state_key(1.0, 3.0, 30) == pop.state_key(2.0, 3.0, 30)  # steady frames are reused

    tw = AnimatedCaption(text, CaptionStyle(**{**base.__dict__, "animation": "typewriter"}), W, H)
    seq = [_count(_paint(tw, t, 3.0), opaque) for t in (0.1, 0.4, 0.8, 2.5)]
    assert seq == sorted(seq) and seq[0] < seq[-1], seq

    k = AnimatedCaption(text, CaptionStyle(**{**base.__dict__, "animation": "karaoke", "highlight_color": "#FFE135"}), W, H)
    first = _paint(k, 0.1, 3.0)
    last = _paint(k, 2.9, 3.0)
    assert _count(first, yellow) > 10 and _count(last, yellow) > 10
    # the highlighted word moves from left to right
    def mean_x(img: QImage) -> float:
        xs = [x for y in range(0, H, 2) for x in range(0, W, 2) if yellow(img.pixelColor(x, y))]
        return sum(xs) / len(xs)
    assert mean_x(first) < mean_x(last)


def test_in_out_motions() -> None:
    from app.caption_animation import IN_MOTIONS, OUT_MOTIONS, has_motion

    base = CaptionStyle(font_family="AKbalthom Freedom Plus", font_size=60, outline_enabled=False, shadow_enabled=False)
    text = "សួស្ដី បងប្អូន"
    static = _count(_paint(AnimatedCaption(text, base, W, H), 1.0, 3.0), opaque)
    assert not has_motion(base)
    for name in IN_MOTIONS:
        if name == "none":
            continue
        st = CaptionStyle(**{**base.__dict__, "anim_in": name})
        assert has_motion(st)
        a = AnimatedCaption(text, st, W, H)
        start = _count(_paint(a, 0.0, 3.0), opaque)
        mid = _count(_paint(a, 0.2, 3.0), opaque)
        settled = _count(_paint(a, 1.5, 3.0), opaque)
        assert start < static * 0.1, (name, start, static)
        assert settled == static, (name, settled, static)  # lands exactly in place
        assert a.state_key(0.1, 3.0, 30) != a.state_key(0.2, 3.0, 30)
        assert a.state_key(1.0, 3.0, 30) == a.state_key(2.0, 3.0, 30)
        assert mid >= 0
    for name in OUT_MOTIONS:
        if name == "none":
            continue
        a = AnimatedCaption(text, CaptionStyle(**{**base.__dict__, "anim_out": name}), W, H)
        assert _count(_paint(a, 1.0, 3.0), opaque) == static, name
        assert _count(_paint(a, 3.0, 3.0), opaque) < static * 0.15, name  # gone at the end
    # Entrance + word effect + exit together, on a very short caption
    combo = AnimatedCaption(text, CaptionStyle(**{**base.__dict__, "anim_in": "pop", "animation": "karaoke",
                                                 "anim_out": "fade", "highlight_color": "#FFE135"}), W, H)
    d_in, d_out = combo._in_out_windows(0.5)
    assert d_in + d_out <= 0.4 + 1e-9  # squeezed to fit
    assert _count(_paint(combo, 0.25, 0.5), yellow) > 5


def test_export(tmp: Path) -> None:
    from app.batch_worker import BatchExportWorker
    from app.ffmpeg_utils import extract_frame_png, probe_video

    vid = tmp / "v.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=0x203040:s={W}x{H}:r=30:d=3", "-f", "lavfi", "-i",
         "sine=d=3", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(vid)],
        check=True, capture_output=True,
    )
    m = probe_video(vid)
    item = VideoItem(path=str(vid), width=m["width"], height=m["height"], duration=m["duration"], fps=m["fps"])
    segs = [
        CaptionSegment(text="សួស្ដី បងប្អូន ទាំងអស់គ្នា", start_sec=0.0, end_sec=2.0,
                       style_overrides={"animation": "karaoke", "highlight_color": "#FFE135",
                                        "anim_in": "slide_up", "anim_out": "zoom_out"}),
        CaptionSegment(text="STATIC", start_sec=2.0, end_sec=0.0, y_pct=40.0),
    ]
    style = CaptionStyle(font_family="AKbalthom Freedom Plus", outline_enabled=False, shadow_enabled=False)

    def run(cancel_after: float | None = None):
        res: list = []
        done: dict = {}
        w = BatchExportWorker([(0, item)], "shared", segs, style, VideoEditSettings(),
                              ExportSettings(output_dir=str(tmp / "out"), encoder="libx264", quality="fast"))
        w.item_finished.connect(lambda r, ok, msg: res.append((ok, msg)))
        w.batch_finished.connect(lambda *a: done.update(d=a))
        t0 = time.time()
        w.start()
        while not done:
            QCoreApplication.processEvents()
            w.wait(20)
            if cancel_after is not None and time.time() - t0 > cancel_after:
                w.request_cancel()
            assert time.time() - t0 < 120, "export hung"
        return res, done["d"]

    res, (ok, err, _c) = run()
    assert ok == 1 and err == 0, res
    out = res[0][1]
    assert abs(probe_video(out)["duration"] - 3.0) < 0.2

    def frame(t: float) -> QImage:
        return QImage.fromData(extract_frame_png(out, t, max_dim=W))

    f_early, f_late, f_static = frame(0.2), frame(1.7), frame(2.5)
    assert _count(f_early, yellow) > 5 and _count(f_late, yellow) > 5
    assert _count(f_static, yellow) == 0  # karaoke caption gone, static caption shown
    white = lambda c: c.red() > 220 and c.green() > 220 and c.blue() > 220  # noqa: E731
    assert _count(f_static, white) > 20

    # Cancelling mid-export must stop cleanly (no hang on the frame pipe)
    _res, (_ok, _err, cancelled) = run(cancel_after=0.05)
    assert cancelled


def test_track_reuses_frames() -> None:
    seg = CaptionSegment(text="ក ខ គ", start_sec=0.0, end_sec=2.0)
    st = CaptionStyle(animation="pop")
    tr = AnimatedTrack([(seg, st)], W, H, 3.0, 30.0)
    a, b = tr.frame_bytes(1.0), tr.frame_bytes(1.5)
    assert a is b  # identical steady frame reused, not re-rendered
    assert tr.frame_bytes(2.5) == bytes(W * H * 4)


def test_ui() -> None:
    from app.ui.main_window import MainWindow

    win = MainWindow()
    win._enc_thread.wait(5000)
    win.cmb_animation.setCurrentIndex(win.cmb_animation.findData("word_pop"))
    assert win.style.animation == "word_pop"
    win._apply_style_preset("🔥 Karaoke Yellow")
    assert win.style.animation == "karaoke"
    win._refresh_preview()
    lay = win.preview_widget._layers[0]
    assert len(lay) == 3 and lay[2].animation == "karaoke"  # paused: shown fully, no motion
    win.preview_widget.set_state([lay + ((0.4, 3.0),)], 0, win.edit, win.export)  # as during playback
    win.preview_widget.grab()  # paints an animated layer without errors
    win.hook_panel.add_hook()
    assert win.hook_segments[0].style_overrides["anim_in"] == "pop"
    win.close()


def main() -> int:
    app = QApplication(sys.argv)  # noqa: F841
    for fp in (ROOT / "fonts").glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(fp))
    test_splitting()
    test_frames()
    test_track_reuses_frames()
    test_in_out_motions()
    with tempfile.TemporaryDirectory() as td:
        test_export(Path(td))
    test_ui()
    print("Caption animation tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
