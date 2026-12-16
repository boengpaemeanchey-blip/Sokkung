"""End-to-end verification test for ONC Caption Studio."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from app.batch_worker import BatchExportWorker
from app.caption_renderer import render_caption_image
from app.ffmpeg_utils import detect_available_encoders, probe_video
from app.models import CaptionSegment, CaptionStyle, ExportSettings, VideoEditSettings, VideoItem
from app.ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)

    # 1. Verify MainWindow initializes cleanly with AKbalthom Freedom Plus default & 4 tabs
    print("Step 1: Initializing MainWindow...", flush=True)
    win = MainWindow()
    font_count = win.cmb_font.count()
    assert font_count > 0, "Expected system fonts to populate"
    assert win.cmb_font.currentText() == "AKbalthom Freedom Plus", f"Got {win.cmb_font.currentText()}"
    assert win.tabs.count() == 4, f"Expected 4 tabs, got {win.tabs.count()}"
    assert hasattr(win, "voice_tab")
    win._enc_thread.wait(5000)
    win.close()

    # 2. Verify Khmer caption rendering produces crisp non-empty image
    print("Step 2: Testing Khmer caption rendering...", flush=True)
    style = CaptionStyle(font_family="AKbalthom Freedom Plus", bold=False, bg_enabled=True, outline_enabled=True)
    rendered = render_caption_image("សួស្តីបងប្អូនទាំងអស់គ្នា!\nសាកល្បងកាត់តវីដេអូ 2026", style, 1080, 1920)
    assert not rendered.image.isNull()
    assert rendered.box_rect.width() > 100 and rendered.box_rect.height() > 50

    # 3. Verify encoder detection
    print("Step 3: Detecting encoders...", flush=True)
    encoders = detect_available_encoders()
    assert "libx264" in encoders, f"Expected libx264 in {encoders}"

    # 4. Generate 2 synthetic test videos and run BatchExportWorker end-to-end
    print("Step 4: Generating synthetic videos & running BatchExportWorker...", flush=True)
    with tempfile.TemporaryDirectory(prefix="onc_test_") as tmp:
        tmp_dir = Path(tmp)
        v1 = tmp_dir / "clip_portrait.mp4"
        v2 = tmp_dir / "clip_landscape.mp4"
        out_dir = tmp_dir / "exported"

        for path, size, dur in [(v1, "720x1280", "3.0"), (v2, "1280x720", "3.0")]:
            subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d={dur}",
                    "-f", "lavfi", "-i", f"sine=f=440:d={dur}",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac",
                    str(path),
                ],
                check=True,
                capture_output=True,
            )

        m1 = probe_video(v1)
        m2 = probe_video(v2)
        assert (m1["width"], m1["height"]) == (720, 1280)
        assert (m2["width"], m2["height"]) == (1280, 720)

        item1 = VideoItem(
            path=str(v1),
            width=m1["width"],
            height=m1["height"],
            duration=m1["duration"],
            fps=m1["fps"],
            has_audio=m1["has_audio"],
            custom_segments=[
                CaptionSegment("ឃ្លាទី ១: សួស្តី!", start_sec=0.0, end_sec=1.5),
                CaptionSegment("ឃ្លាទី ២: អរគុណច្រើន!", start_sec=1.5, end_sec=3.0),
            ],
        )
        item2 = VideoItem(
            path=str(v2),
            width=m2["width"],
            height=m2["height"],
            duration=m2["duration"],
            fps=m2["fps"],
            has_audio=m2["has_audio"],
            custom_segments=[
                CaptionSegment("វីដេអូទី ២ — លទ្ធផល Batch", start_sec=0.0, end_sec=0.0),
            ],
        )

        edit = VideoEditSettings(
            aspect_ratio="9:16",
            fit_mode="blur_pad",
            trim_start_sec=0.5,
            crop_top_pct=10.0,
            crop_bottom_pct=10.0,
            brightness=0.04,
            contrast=1.15,
            saturation=1.25,
            warmth=15,
        )
        export = ExportSettings(output_dir=str(out_dir), encoder="libx264", quality="fast")

        results: list[tuple[int, bool, str]] = []
        done_flag = {"done": False, "ok": 0, "err": 0}

        worker = BatchExportWorker(
            items=[(0, item1), (1, item2)],
            caption_mode="per_video",
            shared_segments=[],
            style=style,
            edit=edit,
            export=export,
        )
        worker.item_finished.connect(lambda r, ok, msg: results.append((r, ok, msg)))
        worker.batch_finished.connect(
            lambda ok, err, canc: done_flag.update({"done": True, "ok": ok, "err": err})
        )
        worker.start()

        while not done_flag["done"]:
            QCoreApplication.processEvents()
            worker.wait(50)

        assert done_flag["ok"] == 2 and done_flag["err"] == 0, f"Batch failed: {results}"

        for _r, ok, out_path in results:
            assert ok and Path(out_path).is_file()
            out_meta = probe_video(out_path)
            assert (out_meta["width"], out_meta["height"]) == (1080, 1920)
            assert out_meta["has_audio"] is True
            assert 2.0 <= out_meta["duration"] <= 2.7

        # 5. Test original aspect + crop + color grading outputs exact cropped resolution
        print("Step 5: Testing original-aspect custom crop + color grading...", flush=True)
        crop_out_dir = tmp_dir / "cropped_out"
        crop_edit = VideoEditSettings(
            aspect_ratio="original",
            crop_left_pct=10.0,
            crop_right_pct=10.0,
            crop_top_pct=15.0,
            crop_bottom_pct=15.0,
            contrast=1.2,
            saturation=0.0,
        )
        crop_export = ExportSettings(output_dir=str(crop_out_dir), encoder="libx264", quality="fast")
        crop_results: list[tuple[int, bool, str]] = []
        crop_done = {"done": False, "ok": 0, "err": 0}
        w2 = BatchExportWorker(
            items=[(0, item2)],
            caption_mode="per_video",
            shared_segments=[],
            style=style,
            edit=crop_edit,
            export=crop_export,
        )
        w2.item_finished.connect(lambda r, ok, msg: crop_results.append((r, ok, msg)))
        w2.batch_finished.connect(lambda ok, err, _c: crop_done.update({"done": True, "ok": ok, "err": err}))
        w2.start()
        while not crop_done["done"]:
            QCoreApplication.processEvents()
            w2.wait(50)
        assert crop_done["ok"] == 1 and crop_done["err"] == 0, f"Crop batch failed: {crop_results}"
        c_meta = probe_video(crop_results[0][2])
        # 1280 * 0.8 = 1024, 720 * 0.7 = 504
        assert (c_meta["width"], c_meta["height"]) == (1024, 504), f"Got {c_meta}"

        # 6. Test Export resolution presets (720p + custom WxH)
        print("Step 6: Testing export resolution presets (720p + custom)...", flush=True)
        res720_dir = tmp_dir / "res720"
        e720 = VideoEditSettings(aspect_ratio="9:16", fit_mode="crop_fill")
        x720 = ExportSettings(output_dir=str(res720_dir), resolution_preset="720p", encoder="libx264", quality="fast")
        r720_res: list[tuple[int, bool, str]] = []
        d720 = {"done": False, "ok": 0, "err": 0}
        w3 = BatchExportWorker(
            items=[(0, item2)],
            caption_mode="per_video",
            shared_segments=[],
            style=style,
            edit=e720,
            export=x720,
        )
        w3.item_finished.connect(lambda r, ok, msg: r720_res.append((r, ok, msg)))
        w3.batch_finished.connect(lambda ok, err, _c: d720.update({"done": True, "ok": ok, "err": err}))
        w3.start()
        while not d720["done"]:
            QCoreApplication.processEvents()
            w3.wait(50)
        assert d720["ok"] == 1 and d720["err"] == 0, f"720p failed: {r720_res}"
        m720 = probe_video(r720_res[0][2])
        assert (m720["width"], m720["height"]) == (720, 1280), f"Got {m720}"

        cust_dir = tmp_dir / "cust640"
        ecust = VideoEditSettings(aspect_ratio="original", fit_mode="solid_pad")
        xcust = ExportSettings(
            output_dir=str(cust_dir),
            resolution_preset="custom",
            custom_width=640,
            custom_height=640,
            encoder="libx264",
            quality="fast",
        )
        rcust_res: list[tuple[int, bool, str]] = []
        dcust = {"done": False, "ok": 0, "err": 0}
        w4 = BatchExportWorker(
            items=[(0, item2)],
            caption_mode="per_video",
            shared_segments=[],
            style=style,
            edit=ecust,
            export=xcust,
        )
        w4.item_finished.connect(lambda r, ok, msg: rcust_res.append((r, ok, msg)))
        w4.batch_finished.connect(lambda ok, err, _c: dcust.update({"done": True, "ok": ok, "err": err}))
        w4.start()
        while not dcust["done"]:
            QCoreApplication.processEvents()
            w4.wait(50)
        assert dcust["ok"] == 1 and dcust["err"] == 0, f"Custom failed: {rcust_res}"
        mcust = probe_video(rcust_res[0][2])
        assert (mcust["width"], mcust["height"]) == (640, 640), f"Got {mcust}"

        # 7. Test VoiceProfile storage & Voiceover + BGM audio mixing in BatchExportWorker
        print("Step 7: Testing VoiceProfile & Voiceover + BGM mixing...", flush=True)
        from app.voice_profiles import convert_to_clean_wav, delete_voice_profile, list_voice_profiles, save_voice_profile

        vo_raw = tmp_dir / "vo_short.wav"
        bgm_raw = tmp_dir / "bgm.wav"
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=f=660:d=1.5", "-ar", "48000", "-ac", "1", str(vo_raw)],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=f=220:d=2.0", "-ar", "44100", "-ac", "2", str(bgm_raw)],
            check=True,
            capture_output=True,
        )
        prev_local = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = str(tmp_dir / "appdata_local")
        prof = save_voice_profile("__test_khmer_profile__", vo_raw, transcript="សួស្ដីបង")
        try:
            assert Path(prof.wav_path).is_file()
            loaded = list_voice_profiles()
            assert any(p.name == "__test_khmer_profile__" for p in loaded)
        finally:
            delete_voice_profile(prof)
            if prev_local is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = prev_local

        vo_clean = convert_to_clean_wav(vo_raw, tmp_dir / "vo_clean.wav")
        assert vo_clean.is_file()

        vo_dir = tmp_dir / "vo_mixed"
        for orig_vol in (100, 0):
            sub_dir = vo_dir / f"orig_{orig_vol}"
            evo = VideoEditSettings(
                aspect_ratio="original",
                volume_pct=orig_vol,
                voiceover_path=str(vo_clean),
                voiceover_volume_pct=120,
                bgm_path=str(bgm_raw),
                bgm_volume_pct=25,
            )
            xvo = ExportSettings(output_dir=str(sub_dir), encoder="libx264", quality="fast")
            rvo: list[tuple[int, bool, str]] = []
            dvo = {"done": False, "ok": 0, "err": 0}
            w5 = BatchExportWorker(
                items=[(0, item2)],
                caption_mode="per_video",
                shared_segments=[],
                style=style,
                edit=evo,
                export=xvo,
            )
            w5.item_finished.connect(lambda r, ok, msg: rvo.append((r, ok, msg)))
            w5.batch_finished.connect(lambda ok, err, _c: dvo.update({"done": True, "ok": ok, "err": err}))
            w5.start()
            while not dvo["done"]:
                QCoreApplication.processEvents()
                w5.wait(50)
            assert dvo["ok"] == 1 and dvo["err"] == 0, f"Voiceover export failed (orig={orig_vol}): {rvo}"
            mvo = probe_video(rvo[0][2])
            assert mvo["has_audio"] is True
            assert 2.7 <= mvo["duration"] <= 3.2, f"Expected ~3.0s duration, got {mvo}"

        # 8. Test Multi-Caption (2+ simultaneous boxes with independent position & style)
        print("Step 8: Testing Multi-Caption (2+ layers) UI & BatchExportWorker...", flush=True)
        from PySide6.QtGui import QImage
        from app.ffmpeg_utils import extract_frame_png
        from app.models import ProjectTemplate, resolve_segment_style

        win2 = MainWindow()
        win2.shared_segments = [CaptionSegment(text="ចំណងជើងខាងលើ", start_sec=0.0, end_sec=0.0, x_pct=50.0, y_pct=18.0, style_overrides={"text_color": "#FFE135", "font_size": 60})]
        win2._selected_segment_idx = 0
        win2._refresh_segments_list()
        win2._add_segment()
        assert len(win2.shared_segments) == 2
        win2.txt_caption.setPlainText("អក្សរកណ្តាល")
        win2._add_segment()
        assert len(win2.shared_segments) == 3
        ys = [round(resolve_segment_style(win2.style, s).y_pct, 1) for s in win2.shared_segments]
        assert len(set(ys)) == 3, f"Expected 3 distinct Y positions, got {ys}"
        win2._enc_thread.wait(5000)
        win2.close()

        multi_dir = tmp_dir / "multi_cap"
        cap1 = CaptionSegment(
            text="ចំណងជើងទី ១ (លើ)",
            start_sec=0.0,
            end_sec=0.0,
            x_pct=50.0,
            y_pct=16.0,
            style_overrides={"text_color": "#FFE135", "bg_enabled": True, "bg_color": "#111111"},
        )
        cap2 = CaptionSegment(
            text="Caption ទី ២ (ក្រោម)",
            start_sec=0.0,
            end_sec=0.0,
            x_pct=50.0,
            y_pct=84.0,
            style_overrides={"text_color": "#38BDF8", "bg_enabled": True, "bg_color": "#0F172A"},
        )
        # Verify round-trip ProjectTemplate serialization preserves overrides
        tpl = ProjectTemplate(name="MultiTest", shared_segments=[cap1, cap2], style=style, edit=VideoEditSettings())
        tpl_rt = ProjectTemplate.from_dict(tpl.to_dict())
        assert len(tpl_rt.shared_segments) == 2
        assert tpl_rt.shared_segments[1].y_pct == 84.0
        assert tpl_rt.shared_segments[0].style_overrides.get("text_color") == "#FFE135"

        item_multi = VideoItem(
            path=str(v1),
            width=m1["width"],
            height=m1["height"],
            duration=m1["duration"],
            fps=m1["fps"],
            has_audio=m1["has_audio"],
            custom_segments=[cap1, cap2],
        )
        emulti = VideoEditSettings(aspect_ratio="9:16", fit_mode="solid_pad")
        xmulti = ExportSettings(output_dir=str(multi_dir), encoder="libx264", quality="fast")
        rmulti: list[tuple[int, bool, str]] = []
        dmulti = {"done": False, "ok": 0, "err": 0}
        w6 = BatchExportWorker(
            items=[(0, item_multi)],
            caption_mode="per_video",
            shared_segments=[],
            style=style,
            edit=emulti,
            export=xmulti,
        )
        w6.item_finished.connect(lambda r, ok, msg: rmulti.append((r, ok, msg)))
        w6.batch_finished.connect(lambda ok, err, _c: dmulti.update({"done": True, "ok": ok, "err": err}))
        w6.start()
        while not dmulti["done"]:
            QCoreApplication.processEvents()
            w6.wait(50)
        assert dmulti["ok"] == 1 and dmulti["err"] == 0, f"Multi-caption export failed: {rmulti}"
        frame_img = QImage.fromData(extract_frame_png(rmulti[0][2], 1.0), "PNG")
        assert not frame_img.isNull()

        # 9. Test Voice Style Presets, Gender Toggle & Sample Previews
        print("Step 9: Testing VoiceCloneTab style presets, gender & samples...", flush=True)
        from app.voice_cloner import VOICE_STYLE_PRESETS, get_voice_sample_path

        win3 = MainWindow()
        vt = win3.voice_tab
        assert vt.cmb_voice_style.count() == len(VOICE_STYLE_PRESETS) >= 9
        vt._ref_wav_path = str(vo_clean)
        vt.radio_clone.setChecked(True)
        vt.cmb_voice_style.setCurrentIndex(1)  # promo_ad
        cfg_clone_promo = vt.current_voice_config()
        assert cfg_clone_promo["reference_wav_path"] == str(vo_clean)
        assert cfg_clone_promo["style_prompt"]
        assert cfg_clone_promo["prompt_wav_path"] == ""

        vt.radio_design.setChecked(True)
        vt.cmb_voice_style.setCurrentIndex(1)  # promo_ad
        vt._set_gender("male")
        assert "male" in vt.current_voice_config()["style_prompt"].lower()
        vt._set_gender("female")
        assert "female" in vt.current_voice_config()["style_prompt"].lower()

        vt.cmb_voice_style.setCurrentIndex(3)  # female_host
        cfg_design_host = vt.current_voice_config()
        assert cfg_design_host["reference_wav_path"] == ""
        assert "female" in cfg_design_host["style_prompt"].lower()

        # Verify all 18 Khmer style preview audio files exist
        sample_count = sum(
            1
            for p in VOICE_STYLE_PRESETS
            for g in ("male", "female")
            if get_voice_sample_path(str(p["id"]), g) is not None
        )
        assert sample_count == 18, f"Expected 18 voice preview samples, found {sample_count}"
        win3._enc_thread.wait(5000)
        win3.close()

        print("ALL TESTS PASSED:", {
            "encoders": encoders,
            "fonts_loaded": font_count,
            "exported_count": done_flag["ok"],
            "cropped_dims": (c_meta["width"], c_meta["height"]),
            "res720_dims": (m720["width"], m720["height"]),
            "custom_dims": (mcust["width"], mcust["height"]),
            "voiceover_mixed": True,
            "multi_caption_positions": ys,
            "voice_styles_count": len(VOICE_STYLE_PRESETS),
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
