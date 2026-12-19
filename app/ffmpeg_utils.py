"""FFmpeg / FFprobe utilities, hardware encoder detection, and filtergraph builder."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


def _resource_root() -> Path:
    """Return bundle root when frozen with PyInstaller, else project root."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def resolve_binary(name: str) -> str:
    """Locate ffmpeg/ffprobe next to the executable, inside bundle bin/, or on PATH."""
    exe_name = f"{name}.exe" if os.name == "nt" and not name.endswith(".exe") else name
    candidates = [
        _resource_root() / exe_name,
        _resource_root() / "bin" / exe_name,
        Path(sys.executable).resolve().parent / exe_name,
        Path(sys.executable).resolve().parent / "bin" / exe_name,
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    found = shutil.which(name)
    return found or name

from app.models import (
    CaptionSegment,
    ExportSettings,
    VideoEditSettings,
    VideoItem,
    compute_cropped_dimensions,
    compute_output_dimensions,
)


def _subprocess_kwargs() -> dict:
    """Return platform-specific subprocess kwargs to suppress console popups on Windows."""
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        return {"creationflags": subprocess.CREATE_NO_WINDOW, "startupinfo": si}
    return {}


def probe_video(path: str | Path) -> dict:
    """Inspect video metadata using ffprobe, accounting for rotation metadata."""
    cmd = [
        resolve_binary("ffprobe"),
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        **_subprocess_kwargs(),
    )
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {res.stderr.strip()}")

    data = json.loads(res.stdout or "{}")
    streams = data.get("streams", [])
    fmt = data.get("format", {})

    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if v_stream is None:
        raise RuntimeError("No video stream found in file.")

    width = int(v_stream.get("width", 1080))
    height = int(v_stream.get("height", 1920))

    # Check rotation in tags or side_data_list so portrait phone videos report true dimensions
    rotation = 0
    tags = v_stream.get("tags") or {}
    if "rotate" in tags:
        try:
            rotation = int(float(tags["rotate"]))
        except ValueError:
            rotation = 0
    for sd in v_stream.get("side_data_list", []):
        if "rotation" in sd:
            try:
                rotation = int(float(sd["rotation"]))
            except ValueError:
                pass
    if abs(rotation) % 180 == 90:
        width, height = height, width

    duration = 0.0
    for raw_dur in (v_stream.get("duration"), fmt.get("duration")):
        if raw_dur:
            try:
                duration = float(raw_dur)
                if duration > 0:
                    break
            except ValueError:
                pass

    fps = 30.0
    r_frame_rate = v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate") or "30/1"
    if "/" in r_frame_rate:
        num, den = r_frame_rate.split("/", 1)
        try:
            n_val, d_val = float(num), float(den)
            if d_val > 0 and n_val > 0:
                fps = round(n_val / d_val, 3)
        except ValueError:
            pass

    return {
        "width": width,
        "height": height,
        "duration": duration,
        "fps": fps,
        "has_audio": a_stream is not None,
    }


def extract_frame_png(path: str | Path, time_sec: float = 0.0, max_dim: int = 960) -> bytes:
    """Extract a single frame at time_sec as PNG bytes for preview."""
    t = max(0.0, float(time_sec))
    scale_expr = f"scale='min({max_dim},iw)':-2"
    cmd = [
        resolve_binary("ffmpeg"),
        "-y",
        "-ss",
        f"{t:.3f}",
        "-i",
        str(path),
        "-frames:v",
        "1",
        "-vf",
        scale_expr,
        "-f",
        "image2pipe",
        "-vcodec",
        "png",
        "pipe:1",
    ]
    res = subprocess.run(cmd, capture_output=True, timeout=15, **_subprocess_kwargs())
    if res.returncode != 0 or not res.stdout:
        # Fallback without seek if near end of short clip
        cmd[3] = "0.000"
        res = subprocess.run(cmd, capture_output=True, timeout=15, **_subprocess_kwargs())
    return res.stdout


def detect_available_encoders() -> list[str]:
    """Return usable H.264 encoders ordered by hardware preference, always ending with libx264."""
    usable: list[str] = []
    candidates = ["h264_nvenc", "h264_qsv", "h264_amf"]
    try:
        listed = subprocess.run(
            [resolve_binary("ffmpeg"), "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=10,
            **_subprocess_kwargs(),
        ).stdout
    except Exception:
        listed = ""

    for enc in candidates:
        if enc not in listed:
            continue
        # Probe real GPU availability with a tiny 1-frame nullsrc encode
        test_cmd = [
            resolve_binary("ffmpeg"),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "nullsrc=s=128x128:d=0.04",
            "-c:v",
            enc,
            "-f",
            "null",
            "-",
        ]
        try:
            r = subprocess.run(test_cmd, capture_output=True, timeout=6, **_subprocess_kwargs())
            if r.returncode == 0:
                usable.append(enc)
        except Exception:
            pass

    usable.append("libx264")
    return usable


def _atempo_filter_chain(speed: float) -> str:
    """Build valid FFmpeg atempo filter chain for arbitrary positive speed factors."""
    s = max(0.25, min(4.0, speed))
    parts: list[str] = []
    while s > 2.0:
        parts.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        parts.append("atempo=0.5")
        s /= 0.5
    parts.append(f"atempo={s:.4f}")
    return ",".join(parts)


@dataclass
class OverlayAsset:
    """A pre-rendered PNG overlay mapped to an optional time window."""

    png_path: str
    start_sec: float = 0.0
    end_sec: float = 0.0  # <= 0 means full duration


def build_output_path(item: VideoItem, export: ExportSettings) -> Path:
    """Compute final output file path for a VideoItem."""
    src = Path(item.path)
    out_dir = Path(export.output_dir) if export.output_dir.strip() else src.parent / "output_captioned"
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{export.filename_prefix}{src.stem}{export.filename_suffix}"
    if not stem:
        stem = f"{src.stem}_out"
    candidate = out_dir / f"{stem}.mp4"
    if not export.overwrite and candidate.exists():
        idx = 1
        while True:
            alt = out_dir / f"{stem}_{idx}.mp4"
            if not alt.exists():
                return alt
            idx += 1
    return candidate


def _encoder_args(encoder: str, quality: str) -> list[str]:
    if encoder == "h264_nvenc":
        preset_map = {"fast": ("p2", "24"), "balanced": ("p4", "20"), "high": ("p6", "17")}
        p, cq = preset_map.get(quality, ("p4", "20"))
        return ["-c:v", "h264_nvenc", "-preset", p, "-cq", cq, "-rc", "vbr"]
    if encoder == "h264_qsv":
        q_map = {"fast": "24", "balanced": "20", "high": "17"}
        return ["-c:v", "h264_qsv", "-global_quality", q_map.get(quality, "20")]
    if encoder == "h264_amf":
        q_map = {"fast": "24", "balanced": "20", "high": "17"}
        qp = q_map.get(quality, "20")
        return ["-c:v", "h264_amf", "-rc", "cqp", "-qp_i", qp, "-qp_p", qp]
    # Default CPU libx264
    x264_map = {
        "fast": ("veryfast", "23"),
        "balanced": ("medium", "19"),
        "high": ("slow", "16"),
    }
    preset, crf = x264_map.get(quality, ("medium", "19"))
    return ["-c:v", "libx264", "-preset", preset, "-crf", crf]


def build_ffmpeg_command(
    item: VideoItem,
    overlays: list[OverlayAsset],
    edit: VideoEditSettings,
    export: ExportSettings,
    resolved_encoder: str,
    out_path: Path,
    anim_fps: float | None = None,
) -> tuple[list[str], float]:
    """Construct complete FFmpeg command and expected output duration in seconds.

    With anim_fps set, FFmpeg also reads animated captions as raw premultiplied
    BGRA frames of the output size from stdin (see caption_animation.AnimatedTrack).
    """
    cropped_w, cropped_h = compute_cropped_dimensions(item.width, item.height, edit)
    out_w, out_h = compute_output_dimensions(
        cropped_w,
        cropped_h,
        edit.aspect_ratio,
        export.resolution_preset,
        export.custom_width,
        export.custom_height,
    )

    trim_start = max(0.0, edit.trim_start_sec)
    trim_end_cut = max(0.0, edit.trim_end_cut_sec)
    src_dur = max(0.1, item.duration - trim_start - trim_end_cut) if item.duration > 0 else 0.0
    speed = max(0.5, min(2.0, edit.speed))
    expected_out_dur = (src_dur / speed) if src_dur > 0 else 0.0

    cmd: list[str] = [resolve_binary("ffmpeg"), "-y"]

    # Input 0: main video
    if trim_start > 0:
        cmd += ["-ss", f"{trim_start:.3f}"]
    if src_dur > 0 and (trim_start > 0 or trim_end_cut > 0):
        # Input option (must come before -i): read only the kept part of the
        # source, before the speed change. After -i it would instead cap the
        # output length, which ignored "trim end" and mis-cut sped-up videos.
        cmd += ["-t", f"{src_dur:.3f}"]
    cmd += ["-i", item.path]

    input_idx = 1
    overlay_inputs: list[tuple[int, OverlayAsset]] = []
    for ov in overlays:
        cmd += ["-i", ov.png_path]
        overlay_inputs.append((input_idx, ov))
        input_idx += 1

    watermark_idx: int | None = None
    if edit.watermark_path and Path(edit.watermark_path).is_file():
        cmd += ["-i", edit.watermark_path]
        watermark_idx = input_idx
        input_idx += 1

    bgm_idx: int | None = None
    if edit.bgm_path and Path(edit.bgm_path).is_file():
        cmd += ["-stream_loop", "-1", "-i", edit.bgm_path]
        bgm_idx = input_idx
        input_idx += 1

    vo_path = item.custom_voiceover_path or edit.voiceover_path
    vo_idx: int | None = None
    if vo_path and Path(vo_path).is_file():
        cmd += ["-i", vo_path]
        vo_idx = input_idx
        input_idx += 1

    anim_idx: int | None = None
    if anim_fps:
        cmd += ["-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{out_w}x{out_h}",
                "-framerate", f"{anim_fps:g}", "-i", "pipe:0"]
        anim_idx = input_idx
        input_idx += 1

    filters: list[str] = []
    v_label = "0:v"

    # Video crop, color grading, speed & FPS
    v_prep = ["setsar=1"]
    has_crop = (
        edit.crop_left_pct > 0
        or edit.crop_right_pct > 0
        or edit.crop_top_pct > 0
        or edit.crop_bottom_pct > 0
    )
    if has_crop:
        cw = max(0.1, 1.0 - (edit.crop_left_pct + edit.crop_right_pct) / 100.0)
        ch = max(0.1, 1.0 - (edit.crop_top_pct + edit.crop_bottom_pct) / 100.0)
        lx = max(0.0, edit.crop_left_pct / 100.0)
        ty = max(0.0, edit.crop_top_pct / 100.0)
        v_prep.append(
            f"crop=w=trunc((iw*{cw:.4f}+0.5)/2)*2:h=trunc((ih*{ch:.4f}+0.5)/2)*2:"
            f"x=trunc(iw*{lx:.4f}+0.5):y=trunc(ih*{ty:.4f}+0.5)"
        )

    if (
        abs(edit.brightness) > 0.005
        or abs(edit.contrast - 1.0) > 0.005
        or abs(edit.saturation - 1.0) > 0.005
        or abs(edit.gamma - 1.0) > 0.005
    ):
        v_prep.append(
            f"eq=brightness={edit.brightness:.3f}:contrast={edit.contrast:.3f}:"
            f"saturation={edit.saturation:.3f}:gamma={edit.gamma:.3f}"
        )
    if edit.warmth != 0:
        w = max(-0.5, min(0.5, edit.warmth / 200.0))
        v_prep.append(f"colorbalance=rs={w:.3f}:gs={w * 0.25:.3f}:bs={-w:.3f}:rm={w * 0.6:.3f}:bm={-w * 0.6:.3f}")

    if abs(speed - 1.0) > 0.01:
        v_prep.append(f"setpts=PTS/{speed:.4f}")
    if export.fps_mode in ("30", "60"):
        v_prep.append(f"fps={export.fps_mode}")
    filters.append(f"[{v_label}]{','.join(v_prep)}[v_base]")
    v_label = "v_base"

    # Aspect ratio / resolution resize / pad / crop
    needs_resize = (
        edit.aspect_ratio != "original"
        or export.resolution_preset != "auto"
        or cropped_w != out_w
        or cropped_h != out_h
    )
    if needs_resize:
        if edit.fit_mode == "crop_fill":
            filters.append(
                f"[{v_label}]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
                f"crop={out_w}:{out_h}[v_sized]"
            )
        elif edit.fit_mode == "solid_pad":
            pad_hex = edit.pad_color.lstrip("#")
            filters.append(
                f"[{v_label}]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease,"
                f"pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2:color=#{pad_hex}[v_sized]"
            )
        else:  # blur_pad (downscale -> gblur -> upscale for 10x faster batch speed)
            bg_w = max(64, (out_w // 4) // 2 * 2)
            bg_h = max(64, (out_h // 4) // 2 * 2)
            filters.append(f"[{v_label}]split=2[v_bg_src][v_fg_src]")
            filters.append(
                f"[v_bg_src]scale={bg_w}:{bg_h}:force_original_aspect_ratio=increase,"
                f"crop={bg_w}:{bg_h},gblur=sigma=8,scale={out_w}:{out_h}[v_bg_blur]"
            )
            filters.append(
                f"[v_fg_src]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease[v_fg_fit]"
            )
            filters.append("[v_bg_blur][v_fg_fit]overlay=(W-w)/2:(H-h)/2[v_sized]")
        v_label = "v_sized"

    # Optional watermark overlay (rendered beneath captions so captions stay readable)
    if watermark_idx is not None:
        wm_w = max(24, int(out_w * (edit.watermark_size_pct / 100.0)))
        wm_alpha = max(0.05, min(1.0, edit.watermark_opacity / 100.0))
        margin = max(16, int(out_w * 0.03))
        pos_map = {
            "top_left": f"{margin}:{margin}",
            "top_right": f"W-w-{margin}:{margin}",
            "bottom_left": f"{margin}:H-h-{margin}",
            "bottom_right": f"W-w-{margin}:H-h-{margin}",
        }
        xy = pos_map.get(edit.watermark_pos, f"W-w-{margin}:{margin}")
        filters.append(
            f"[{watermark_idx}:v]scale={wm_w}:-1,format=rgba,colorchannelmixer=aa={wm_alpha:.2f}[wm_img]"
        )
        filters.append(f"[{v_label}][wm_img]overlay={xy}:format=auto[v_wm]")
        v_label = "v_wm"

    # Caption PNG overlays
    for idx, (in_idx, ov) in enumerate(overlay_inputs):
        next_label = f"v_cap_{idx}"
        if ov.end_sec > ov.start_sec and ov.end_sec > 0.0:
            enable_expr = f":enable='between(t,{ov.start_sec:.3f},{ov.end_sec:.3f})'"
        elif ov.start_sec > 0.0:
            enable_expr = f":enable='gte(t,{ov.start_sec:.3f})'"
        else:
            enable_expr = ""
        filters.append(f"[{v_label}][{in_idx}:v]overlay=0:0:format=auto{enable_expr}[{next_label}]")
        v_label = next_label

    if anim_idx is not None:
        filters.append(f"[{anim_idx}:v]setpts=PTS-STARTPTS[v_anim_src]")
        filters.append(f"[{v_label}][v_anim_src]overlay=0:0:format=auto:alpha=premultiplied:eof_action=pass[v_anim]")
        v_label = "v_anim"

    filters.append(f"[{v_label}]format=yuv420p[v_out]")

    # Audio graph (original video audio + optional voiceover + optional BGM)
    audio_map: list[str] = []
    # Looped BGM and apad-ed voiceover are endless streams. Relying on "-shortest"
    # to stop them fails on some FFmpeg builds ("Error while filtering: No space
    # left on device", exit 228), so cap the output at the known duration instead.
    end_at_video = ["-t", f"{expected_out_dur:.3f}"] if expected_out_dur > 0 else ["-shortest"]
    vol = max(0.0, edit.volume_pct / 100.0)
    use_orig_audio = item.has_audio and vol > 0.0

    mix_labels: list[str] = []
    if use_orig_audio:
        a_chain = []
        if abs(speed - 1.0) > 0.01:
            a_chain.append(_atempo_filter_chain(speed))
        if abs(vol - 1.0) > 0.01:
            a_chain.append(f"volume={vol:.2f}")
        a_prep = ",".join(a_chain) if a_chain else "anull"
        filters.append(f"[0:a]{a_prep}[a_orig]")
        mix_labels.append("[a_orig]")

    if vo_idx is not None:
        vo_vol = max(0.0, edit.voiceover_volume_pct / 100.0)
        vo_pad = ",apad" if not use_orig_audio else ""
        filters.append(f"[{vo_idx}:a]volume={vo_vol:.2f}{vo_pad}[a_vo]")
        mix_labels.append("[a_vo]")

    if bgm_idx is not None:
        bgm_vol = max(0.0, edit.bgm_volume_pct / 100.0)
        filters.append(f"[{bgm_idx}:a]volume={bgm_vol:.2f}[a_bgm]")
        mix_labels.append("[a_bgm]")

    if len(mix_labels) >= 2:
        dur_mode = "first" if use_orig_audio else "longest"
        filters.append(
            f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration={dur_mode}:normalize=0:dropout_transition=2[a_out]"
        )
        audio_map = ["-map", "[a_out]", "-c:a", "aac", "-b:a", "192k"]
        if not use_orig_audio:
            audio_map += end_at_video
    elif len(mix_labels) == 1:
        lbl = mix_labels[0]
        if lbl == "[a_orig]" and abs(speed - 1.0) <= 0.01 and abs(vol - 1.0) <= 0.01:
            filters.pop()  # remove redundant [0:a]anull[a_orig]
            audio_map = ["-map", "0:a", "-c:a", "aac", "-b:a", "192k"]
        else:
            audio_map = ["-map", lbl, "-c:a", "aac", "-b:a", "192k"]
            if lbl in ("[a_bgm]", "[a_vo]"):
                audio_map += end_at_video
    else:
        audio_map = ["-an"]

    cmd += ["-filter_complex", ";".join(filters), "-map", "[v_out]"]
    cmd += audio_map
    cmd += _encoder_args(resolved_encoder, export.quality)
    cmd += ["-movflags", "+faststart", "-progress", "pipe:1", "-nostats", str(out_path)]
    return cmd, expected_out_dur


def run_ffmpeg_with_progress(
    cmd: list[str],
    expected_duration: float,
    on_progress: Callable[[int], None],
    is_cancelled: Callable[[], bool],
    stdin_feeder: Callable[[Callable[[bytes], None]], None] | None = None,
) -> None:
    """Execute FFmpeg command and report 0..100 progress via pipe:1 output.

    stdin_feeder, if given, runs on a helper thread and is handed a write
    function that sends bytes to FFmpeg's stdin (closed when it returns).
    """
    with tempfile.TemporaryFile(mode="w+b") as err_file:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE if stdin_feeder else None,
            stdout=subprocess.PIPE,
            stderr=err_file,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **_subprocess_kwargs(),
        )

        feeder_errors: list[BaseException] = []
        feeder_thread: threading.Thread | None = None
        if stdin_feeder is not None:
            raw_in = proc.stdin.buffer  # binary side of the text-mode pipe

            def _feed() -> None:
                try:
                    stdin_feeder(raw_in.write)
                except (BrokenPipeError, OSError, ValueError):
                    pass  # FFmpeg stopped reading (finished, failed or cancelled)
                except BaseException as exc:  # noqa: BLE001 - reported after FFmpeg exits
                    feeder_errors.append(exc)
                finally:
                    try:
                        raw_in.close()
                    except OSError:
                        pass

            feeder_thread = threading.Thread(target=_feed, daemon=True)
            feeder_thread.start()

        last_pct = 0
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                if is_cancelled():
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    raise InterruptedError("Cancelled by user.")

                line = line.strip()
                if line.startswith("out_time_us=") and expected_duration > 0:
                    try:
                        us = int(line.split("=", 1)[1])
                        pct = int(min(99, max(0, (us / 1_000_000.0) / expected_duration * 100.0)))
                        if pct != last_pct:
                            last_pct = pct
                            on_progress(pct)
                    except ValueError:
                        pass
                elif line == "progress=end":
                    on_progress(100)

            ret = proc.wait()
            if feeder_thread is not None:
                feeder_thread.join(timeout=10)
            if is_cancelled():
                raise InterruptedError("Cancelled by user.")
            if feeder_errors:
                raise RuntimeError(f"Caption animation failed: {feeder_errors[0]}")
            if ret != 0:
                err_file.seek(0)
                err_tail = err_file.read().decode("utf-8", errors="replace")[-1500:]
                raise RuntimeError(f"FFmpeg exited with code {ret}:\n{err_tail}")
        finally:
            if proc.stdout:
                proc.stdout.close()
