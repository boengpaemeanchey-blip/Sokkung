"""Checks hook banners (UI, template, export) and safe-zone fitting."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QCoreApplication, QRectF
from PySide6.QtWidgets import QApplication

from app.batch_worker import BatchExportWorker
from app.caption_renderer import render_caption_image
from app.ffmpeg_utils import extract_frame_png, probe_video
from app.models import CaptionStyle, ExportSettings, ProjectTemplate, VideoEditSettings, VideoItem, resolve_segment_style
from app.safe_zones import fit_inside, is_inside, safe_rect


def test_safe_zone_math() -> None:
    r = safe_rect("all", 1080, 1920)
    assert (round(r.left()), round(r.top()), round(r.right()), round(r.bottom())) == (90, 260, 960, 1560)
    box = QRectF(340, 100, 400, 100)  # centred at x=540, y=150 -> too high
    assert not is_inside(box, "all", 1080, 1920)
    x, y = fit_inside(box, 50.0, 150 / 19.2, "all", 1080, 1920)
    assert x == 50.0 and abs(y - (310 / 19.2)) < 0.1, (x, y)
    assert is_inside(box, "all", 1920, 1080)  # landscape: no safe zone


def main() -> int:
    app = QApplication(sys.argv)  # noqa: F841
    test_safe_zone_math()

    from app.ui.main_window import MainWindow
    from app.ui.preview_widget import HOOK_LAYER_BASE

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        vid = tmp / "v.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=blue:s=540x960:r=25:d=2", "-f", "lavfi", "-i",
             "sine=f=300:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(vid)],
            check=True, capture_output=True,
        )
        win = MainWindow()
        win._enc_thread.wait(5000)
        win._add_video_paths([vid])

        # Add, edit and delete hooks through the panel
        hp = win.hook_panel
        assert win.hook_segments == [] and not hp.editor.isVisibleTo(hp)
        hp.add_hook()
        hp.add_hook()
        assert len(win.hook_segments) == 2
        assert win.hook_segments[0].y_pct != win.hook_segments[1].y_pct
        hp.select(0)
        hp.txt_hook.setPlainText("ការពិតដែលអ្នកមិនដឹង!")
        hp.spin_end.setValue(1.5)
        hp.cmb_preset.setCurrentText("Red Box")
        h0 = win.hook_segments[0]
        assert h0.text == "ការពិតដែលអ្នកមិនដឹង!" and h0.end_sec == 1.5
        assert h0.style_overrides["bg_color"] == "#E11D48"
        hp.select(1)
        hp.delete_hook()
        assert len(win.hook_segments) == 1

        # Hook shows in preview as a hook layer and can be dragged
        win._refresh_preview()
        assert any(layer[0] >= HOOK_LAYER_BASE for layer in win.preview_widget._layers)
        win._on_preview_dragged(HOOK_LAYER_BASE, 50.0, 4.0)
        assert h0.y_pct == 4.0

        # Fit in safe zone pulls the hook (and the default caption) inside
        win.cmb_safe_zone.setCurrentIndex(win.cmb_safe_zone.findData("all"))
        win.style.y_pct = 95.0
        win._fit_all_layers_in_safe_zone()
        out_w, out_h = win._preview_output_size()
        for seg in [h0, win.shared_segments[0]]:
            st = resolve_segment_style(win.style, seg)
            box = render_caption_image(seg.text, st, out_w, out_h).box_rect
            assert is_inside(box, "all", out_w, out_h), (seg.text, st.y_pct, box)
        assert h0.y_pct > 13.0

        # Template round-trip keeps hooks
        tpl_path = tmp / "t.json"
        ProjectTemplate(hook_segments=win.hook_segments).save_json(tpl_path)
        assert ProjectTemplate.load_json(tpl_path).hook_segments[0].text == h0.text

        # Export burns the hook in for the first 1.5 s only
        h0.style_overrides["bg_color"] = "#FF0000"
        item = VideoItem(path=str(vid), **{k: v for k, v in probe_video(vid).items() if k in ("width", "height", "duration", "fps", "has_audio")})
        done = {"ok": 0, "err": 0, "done": False}
        res: list = []
        w = BatchExportWorker(
            items=[(0, item)], caption_mode="shared", shared_segments=[], style=CaptionStyle(),
            edit=VideoEditSettings(), export=ExportSettings(output_dir=str(tmp / "out"), encoder="libx264", quality="fast"),
            hook_segments=[h0],
        )
        w.item_finished.connect(lambda r, ok, m: res.append((ok, m)))
        w.batch_finished.connect(lambda ok, err, _c: done.update(ok=ok, err=err, done=True))
        w.start()
        while not done["done"]:
            QCoreApplication.processEvents()
            w.wait(50)
        assert done["ok"] == 1, res
        from PySide6.QtGui import QImage

        def red_pixels(t: float) -> int:
            img = QImage.fromData(extract_frame_png(res[0][1], t, max_dim=480))
            n = 0
            for yy in range(0, img.height(), 4):
                for xx in range(0, img.width(), 4):
                    c = img.pixelColor(xx, yy)
                    n += c.red() > 200 and c.green() < 60 and c.blue() < 60
            return n

        assert red_pixels(0.5) > 20, "hook missing at 0.5 s"
        assert red_pixels(1.8) == 0, "hook should be gone after 1.5 s"
        win.close()

    print("Hook & safe zone tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
