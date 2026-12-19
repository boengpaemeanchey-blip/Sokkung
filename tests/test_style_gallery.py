"""Checks the subtitle style gallery: highlighted words, gradients, glow, thumbnails, UI and export."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QColor, QFontDatabase, QImage
from PySide6.QtWidgets import QApplication

from app.caption_renderer import render_caption_image
from app.models import (
    STYLE_PRESETS,
    CaptionSegment,
    CaptionStyle,
    ExportSettings,
    ProjectTemplate,
    VideoEditSettings,
    VideoItem,
    new_hook_segment,
    preset_values,
    resolve_segment_style,
)
from app.text_units import emphasis_ranges

ROOT = Path(__file__).resolve().parent.parent
W, H = 540, 960
FONT = "AKbalthom Freedom Plus"


def _count(img: QImage, pred, step: int = 2) -> int:
    n = 0
    for y in range(0, img.height(), step):
        for x in range(0, img.width(), step):
            c = img.pixelColor(x, y)
            if c.alpha() > 200 and pred(c):
                n += 1
    return n


def green(c: QColor) -> bool:
    return c.green() > 200 and c.red() < 120 and c.blue() < 120


def yellow(c: QColor) -> bool:
    return c.red() > 220 and c.green() > 200 and c.blue() < 90


def white(c: QColor) -> bool:
    return c.red() > 225 and c.green() > 225 and c.blue() > 225


def purple(c: QColor) -> bool:
    return c.red() > 110 and c.blue() > 170 and c.green() < 140


def _words(text: str, target: str) -> list[str]:
    return [text[a:b] for a, b in emphasis_ranges(text, target)]


def test_emphasis_ranges() -> None:
    assert _words("សួស្ដី បងប្អូន", "last") == ["បងប្អូន"]
    assert _words("សួស្ដី បងប្អូន", "first") == ["សួស្ដី"]
    assert _words("ក ខ គ ឃ", "alternate") == ["ខ", "ឃ"]
    # Khmer with no spaces: the last two spoken syllables, final consonants kept
    assert _words("សូមមើលរហូតដល់ចប់", "last") == ["ដល់ចប់"]
    assert _words("សូមមើលរហូតដល់ចប់", "first") == ["សូមមើល"]
    assert _words("ជើង", "last") == ["ជើង"]  # one short word: highlighted whole
    assert _words("Hello", "last") == ["Hello"]  # one non-Khmer word: whole, not letters
    assert _words("Cool Text", "last") == ["Text"]
    assert _words("   ", "last") == []


def test_renderer_looks() -> None:
    base = CaptionStyle(font_family=FONT, font_size=90, bold=True, y_pct=50.0, shadow_enabled=False)
    text = "សួស្ដី បងប្អូន"

    plain = render_caption_image(text, base, W, H).image
    assert _count(plain, green) == 0

    col = render_caption_image(text, replace(base, emphasis="color", emphasis_color="#39FF14"), W, H)
    assert _count(col.image, green) > 30 and _count(col.image, white) > 30  # two colours
    # the green word is on the right (last word), white on the left
    mid = int(col.box_rect.center().x())
    left = col.image.copy(0, 0, mid, H)
    right = col.image.copy(mid, 0, W - mid, H)
    assert _count(right, green) > 10 * max(1, _count(left, green))

    box = render_caption_image(
        text,
        replace(base, outline_enabled=False, emphasis="box", emphasis_color="#FFE135", emphasis_text_color="#000000"),
        W, H,
    )
    assert _count(box.image, yellow) > 200  # the yellow block behind the word

    grad = render_caption_image(text, replace(base, text_gradient="#00FF00,#0000FF"), W, H)
    gl = grad.image.copy(0, 0, mid, H)
    gr = grad.image.copy(mid, 0, W - mid, H)
    is_g = lambda c: c.green() > c.blue() + 60  # noqa: E731
    is_b = lambda c: c.blue() > c.green() + 60  # noqa: E731
    assert _count(gl, is_g) > _count(gl, is_b) and _count(gr, is_b) > _count(gr, is_g)

    glow_st = replace(base, outline_enabled=False, glow_enabled=True, glow_color="#A855F7")
    glow = render_caption_image(text, glow_st, W, H).image
    no_glow = render_caption_image(text, replace(glow_st, glow_enabled=False), W, H).image
    assert _count(glow, purple) > 50 and _count(no_glow, purple) == 0

    # highlight words also survive in the animated renderer
    from app.caption_animation import AnimatedCaption
    from PySide6.QtGui import QPainter, Qt

    a = AnimatedCaption(text, replace(base, emphasis="color", emphasis_color="#39FF14", anim_in="fade"), W, H)
    img = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    a.paint(p, 1.0, 2.0)
    p.end()
    assert _count(img, green) > 30


def test_presets_and_models() -> None:
    for name in ("Black Bar", "White Bar", "Border", "Highlight", "Block", "Translucent"):
        assert name in STYLE_PRESETS
    for name in STYLE_PRESETS:
        for k in preset_values(name):
            assert hasattr(CaptionStyle(), k), (name, k)
    # one look fully replaces the last one
    assert preset_values("Black Bar")["emphasis"] == "none"
    assert preset_values("Black Bar")["text_gradient"] == ""
    # hooks keep their own look when captions use a highlight / gradient / glow look
    base = replace(CaptionStyle(), emphasis="box", text_gradient="#000000,#FFFFFF", glow_enabled=True)
    hk = resolve_segment_style(base, new_hook_segment())
    assert hk.emphasis == "none" and hk.text_gradient == "" and not hk.glow_enabled
    # templates round-trip the new fields and ignore unknown style keys
    tpl = ProjectTemplate(style=replace(CaptionStyle(), emphasis="color", text_gradient="#111111,#222222"))
    data = tpl.to_dict()
    data["style"]["some_future_field"] = 1
    back = ProjectTemplate.from_dict(data)
    assert back.style.emphasis == "color" and back.style.text_gradient == "#111111,#222222"


def test_thumbnails() -> None:
    from app.ui.style_gallery import render_style_thumbnail

    for name in STYLE_PRESETS:
        img = render_style_thumbnail(CaptionStyle(font_family=FONT), preset_values(name), 132, 74)
        assert img.width() == 132 and img.height() == 74
        light = lambda c: c.lightness() > 215 or yellow(c) or green(c)  # noqa: E731
        assert _count(img, lambda c: c.lightness() < 40) + _count(img, light) > 20, name
    icon = render_style_thumbnail(CaptionStyle(font_family=FONT), {}, 26, 26, text="ក", background=False, icon=True, fill=0.62)
    assert icon.width() == 26 and _count(icon, white, step=1) > 10


def test_ui() -> None:
    from app.ui.main_window import MainWindow

    win = MainWindow()
    win._enc_thread.wait(5000)
    assert set(win.style_gallery.buttons) == set(STYLE_PRESETS)
    assert set(win.style_strip.gallery.buttons) == set(STYLE_PRESETS)

    # gallery click restyles every caption and marks the choice in both galleries
    win.style_gallery.buttons["Block"].click()
    assert win.style.emphasis == "box" and win.style.text_color == "#FFE135"
    assert win.style_strip.gallery.current() == "Block"
    assert win.cmb_emphasis.currentData() == "box"
    win.style_strip.gallery.buttons["Black Bar"].click()
    assert win.style.emphasis == "none" and win.style.bg_enabled and win.style.bg_radius == 0

    # quick bar
    win.quick_bar.color_picked.emit("#34D399", "#A7F3D0,#34D399,#22D3EE")
    assert win.style.text_gradient.startswith("#A7F3D0")
    win.btn_text_color.set_color("#FF0000")
    win.btn_text_color.color_changed.emit("#FF0000")  # a solid colour replaces the gradient
    assert win.style.text_gradient == "" and win.style.text_color == "#FF0000"
    win.quick_bar.effect_picked.emit("glow")
    assert win.style.glow_enabled and not win.style.outline_enabled
    win.quick_bar.font_variant.emit(True, True)
    assert win.style.bold and win.style.italic
    win.quick_bar.align_picked.emit("left")
    assert win.style.align == "left"
    win.quick_bar.emphasis_picked.emit("color")
    assert win.style.emphasis == "color"
    assert win.quick_bar.emph_btns["color"].isChecked()

    # per-caption mode: only the selected caption changes, and manual edits keep the look
    win.shared_segments[:] = [
        CaptionSegment(text="ក ខ", start_sec=0.0, end_sec=1.0),
        CaptionSegment(text="គ ឃ", start_sec=1.0, end_sec=2.0),
    ]
    win._selected_segment_idx = 1
    win._refresh_segments_list()
    win.chk_style_all.setChecked(False)
    win.style.bg_padding_y = 30  # a value with no control in the panel
    win.style_gallery.buttons["White Bar"].click()
    s0, s1 = win.shared_segments
    assert not s0.style_overrides.get("bg_color") and s1.style_overrides["bg_color"] == "#FFFFFF"
    assert s1.style_overrides["bg_padding_y"] == 10
    win.spin_font_size.setValue(win.spin_font_size.value() + 4)  # a manual edit on that caption
    assert s1.style_overrides["bg_color"] == "#FFFFFF" and s1.style_overrides["bg_padding_y"] == 10
    win._refresh_preview()
    win.preview_widget.grab()
    win.btn_quick_toggle.setChecked(False)
    assert win.quick_bar.isHidden()
    win._toggle_language()  # all new labels translate without errors
    assert win.chk_style_all.text() and win.quick_bar.title.text()
    win._toggle_language()
    win.close()


def test_export(tmp: Path) -> None:
    from app.batch_worker import BatchExportWorker
    from app.ffmpeg_utils import extract_frame_png, probe_video

    vid = tmp / "v.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=0x203040:s={W}x{H}:r=30:d=2", "-f", "lavfi", "-i",
         "sine=d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(vid)],
        check=True, capture_output=True,
    )
    m = probe_video(vid)
    item = VideoItem(path=str(vid), width=m["width"], height=m["height"], duration=m["duration"], fps=m["fps"])
    segs = [CaptionSegment(text="សួស្ដី បងប្អូន", start_sec=0.0, end_sec=0.0)]
    style = replace(CaptionStyle(font_family=FONT), **preset_values("Block"))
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
        assert time.time() - t0 < 120, "export hung"
    assert done["d"][0] == 1, res
    frame = QImage.fromData(extract_frame_png(res[0][1], 1.0, max_dim=W))
    black = lambda c: c.lightness() < 30  # noqa: E731
    assert _count(frame, yellow) > 150 and _count(frame, black) > 10  # yellow block with dark text


def main() -> int:
    app = QApplication(sys.argv)  # noqa: F841
    for fp in (ROOT / "fonts").glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(fp))
    test_emphasis_ranges()
    test_renderer_looks()
    test_presets_and_models()
    test_thumbnails()
    test_ui()
    with tempfile.TemporaryDirectory() as td:
        test_export(Path(td))
    print("Style gallery tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
