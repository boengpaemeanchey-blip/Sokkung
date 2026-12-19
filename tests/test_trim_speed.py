"""Checks that Trim Start, Trim End and Speed cut the export and the preview correctly."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from app.ffmpeg_utils import build_ffmpeg_command, probe_video
from app.models import CaptionSegment, ExportSettings, VideoEditSettings, VideoItem


def main() -> int:
    app = QApplication(sys.argv)  # noqa: F841
    from app.ui import main_window as mw

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        vid = tmp / "src.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=30:d=20", "-f", "lavfi", "-i",
             "sine=d=20", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(vid)],
            check=True, capture_output=True,
        )
        m = probe_video(vid)
        item = VideoItem(path=str(vid), width=m["width"], height=m["height"], duration=m["duration"], fps=m["fps"])

        # -t must be an input option (before -i), otherwise it caps the output instead
        cmd, dur = build_ffmpeg_command(
            item=item, overlays=[], edit=VideoEditSettings(trim_start_sec=9, trim_end_cut_sec=2, speed=1.2),
            export=ExportSettings(), resolved_encoder="libx264", out_path=tmp / "x.mp4",
        )
        assert cmd.index("-t") < cmd.index("-i"), cmd
        assert abs(dur - 7.5) < 0.01

        for start, end_cut, speed in ((9.0, 2.0, 1.2), (0.0, 5.0, 1.0), (3.0, 0.0, 0.5), (2.0, 2.0, 2.0)):
            win = mw.MainWindow()
            win._enc_thread.wait(5000)
            win._add_video_paths([vid])
            win.spin_trim_start.setValue(start)
            win.spin_trim_end.setValue(end_cut)
            win.spin_speed.setValue(speed)
            win.export.output_dir = str(tmp / f"out_{start}_{end_cut}_{speed}")
            win.export.encoder = "libx264"
            win.export.quality = "fast"
            mw.QMessageBox.information = staticmethod(lambda *a, **k: None)
            mw.QMessageBox.warning = staticmethod(lambda *a, **k: None)

            # Preview: slider spans only the kept part; captions use exported time
            win.slider_time.setValue(0)
            assert abs(win._current_scrub_seconds() - start) < 0.01
            win.slider_time.setValue(1000)
            assert abs(win._current_scrub_seconds() - (20.0 - end_cut)) < 0.05
            expected = (20.0 - start - end_cut) / speed
            assert win.lbl_time_max.text() == mw.format_time_mmss(expected), win.lbl_time_max.text()
            win.shared_segments[:] = [CaptionSegment(text="late", start_sec=expected - 0.5, end_sec=expected)]
            win._refresh_preview()
            assert [layer[1] for layer in win.preview_widget._layers] == ["late"]

            win._start_batch_export("all")
            while win._worker.isRunning():
                QCoreApplication.processEvents()
                win._worker.wait(50)
            QCoreApplication.processEvents()
            v = win.videos[0]
            assert v.status == "done", v.error_message
            got = probe_video(v.output_path)["duration"]
            assert abs(got - expected) < 0.15, (start, end_cut, speed, got, expected)
            win.close()

    print("Trim & speed tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
