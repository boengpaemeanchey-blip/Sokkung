"""Checks that the preview plays the voiceover (clone) and background music, not only the video's own sound."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication


def _wav(path: Path, seconds: int, freq: int) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=f={freq}:d={seconds}", str(path)],
        check=True, capture_output=True,
    )


def main() -> int:
    app = QApplication(sys.argv)  # noqa: F841
    from app.ui import main_window as mw

    target = mw.MainWindow.extra_audio_target
    assert target(5000, 0, False) == 5000           # length not known yet: follow the video
    assert target(5000, 8000, False) == 5000
    assert target(7990, 8000, False) is None        # voiceover shorter than the video has ended
    assert target(9000, 8000, False) is None
    assert target(9000, 4000, True) == 1000         # music loops like -stream_loop -1
    assert target(-50, 4000, True) == 0

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        vid = tmp / "src.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=30:d=6", "-f", "lavfi", "-i",
             "sine=d=6", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(vid)],
            check=True, capture_output=True,
        )
        vo, own_vo, bgm = tmp / "onc_cloned.wav", tmp / "own.wav", tmp / "music.wav"
        _wav(vo, 4, 440)
        _wav(own_vo, 3, 660)
        _wav(bgm, 2, 220)

        mw.QMessageBox.information = staticmethod(lambda *a, **k: None)
        mw.QMessageBox.warning = staticmethod(lambda *a, **k: None)
        win = mw.MainWindow()
        win._enc_thread.wait(5000)
        win._add_video_paths([vid])

        # Nothing chosen: the extra players stay empty
        win._update_extra_audio_sources()
        assert win.vo_player.source().isEmpty() and win.bgm_player.source().isEmpty()

        # "Use this voice" from the Voice tab must reach the preview at once
        win._on_voiceover_selected(str(vo), 120)
        assert Path(win.vo_player.source().toLocalFile()) == vo, win.vo_player.source()
        assert abs(win.vo_audio.volume() - 1.0) < 1e-6  # 120% plays at 100% (preview can't amplify)

        win.txt_bgm_path.setText(str(bgm))
        win.spin_bgm_vol.setValue(25)
        win._on_edit_changed()
        assert Path(win.bgm_player.source().toLocalFile()) == bgm
        assert abs(win.bgm_audio.volume() - 0.25) < 1e-3

        # Mute silences every track
        win._toggle_preview_mute()
        assert win.vo_audio.volume() == 0.0 and win.bgm_audio.volume() == 0.0
        win._toggle_preview_mute()
        assert win.vo_audio.volume() > 0.9

        # A video's own clone (batch clone) wins over the shared voiceover, as in the export
        win.videos[0].custom_voiceover_path = str(own_vo)
        assert win._update_extra_audio_sources() is True
        assert Path(win.vo_player.source().toLocalFile()) == own_vo
        assert win._update_extra_audio_sources() is False  # unchanged: no reload, no restart

        # A missing file is skipped instead of breaking playback
        win.videos[0].custom_voiceover_path = ""
        win.edit.voiceover_path = str(tmp / "gone.wav")
        win._update_extra_audio_sources()
        assert win.vo_player.source().isEmpty()

        # Paused video: extras stay paused; export releases the files
        win._seek_extra_audio(force=True)
        assert win.bgm_player.playbackState() != mw.QMediaPlayer.PlaybackState.PlayingState
        win._release_extra_audio()
        assert win.vo_player.source().isEmpty() and win.bgm_player.source().isEmpty()
        win.close()

    print("preview audio OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
