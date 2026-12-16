"""Background QThread worker for batch rendering captions and exporting videos."""

from __future__ import annotations

import shutil
import tempfile
import uuid
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.caption_renderer import render_caption_image
from app.ffmpeg_utils import (
    OverlayAsset,
    build_ffmpeg_command,
    build_output_path,
    detect_available_encoders,
    run_ffmpeg_with_progress,
)
from app.models import (
    CaptionSegment,
    CaptionStyle,
    ExportSettings,
    VideoEditSettings,
    VideoItem,
    compute_cropped_dimensions,
    compute_output_dimensions,
    resolve_segment_style,
)


class BatchExportWorker(QThread):
    """Processes a queue of VideoItem objects sequentially with live progress signals."""

    item_started = Signal(int)
    item_progress = Signal(int, int)  # row_index, percent 0..100
    item_finished = Signal(int, bool, str)  # row_index, success, output_path_or_error
    batch_finished = Signal(int, int, bool)  # success_count, error_count, cancelled
    status_message = Signal(str)

    def __init__(
        self,
        items: list[tuple[int, VideoItem]],
        caption_mode: str,
        shared_segments: list[CaptionSegment],
        style: CaptionStyle,
        edit: VideoEditSettings,
        export: ExportSettings,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.items = items
        self.caption_mode = caption_mode
        self.shared_segments = shared_segments
        self.style = style
        self.edit = edit
        self.export = export
        self._cancel_requested = False

    def request_cancel(self) -> None:
        self._cancel_requested = True

    def _resolve_encoder(self) -> str:
        if self.export.encoder != "auto":
            return self.export.encoder
        available = detect_available_encoders()
        return available[0] if available else "libx264"

    def run(self) -> None:
        success_count = 0
        error_count = 0
        tmp_root = Path(tempfile.mkdtemp(prefix="onc_caption_"))
        png_cache: dict[tuple[str, int, int, tuple], str] = {}

        try:
            self.status_message.emit("Detecting encoder...")
            resolved_encoder = self._resolve_encoder()
            self.status_message.emit(f"Encoder: {resolved_encoder}")

            for row_idx, item in self.items:
                if self._cancel_requested:
                    break

                self.item_started.emit(row_idx)
                try:
                    cropped_w, cropped_h = compute_cropped_dimensions(
                        item.width, item.height, self.edit
                    )
                    out_w, out_h = compute_output_dimensions(
                        cropped_w,
                        cropped_h,
                        self.edit.aspect_ratio,
                        self.export.resolution_preset,
                        self.export.custom_width,
                        self.export.custom_height,
                    )

                    if self.caption_mode == "per_video" or item.use_custom_caption:
                        segments = item.custom_segments
                    else:
                        segments = self.shared_segments

                    overlays: list[OverlayAsset] = []
                    for seg in segments:
                        cleaned = seg.text.strip()
                        if not cleaned:
                            continue
                        seg_style = resolve_segment_style(self.style, seg)
                        cache_key = (cleaned, out_w, out_h, tuple(asdict(seg_style).items()))
                        if cache_key not in png_cache:
                            rendered = render_caption_image(cleaned, seg_style, out_w, out_h)
                            png_file = tmp_root / f"cap_{uuid.uuid4().hex[:10]}.png"
                            rendered.image.save(str(png_file), "PNG")
                            png_cache[cache_key] = str(png_file)
                        overlays.append(
                            OverlayAsset(
                                png_path=png_cache[cache_key],
                                start_sec=seg.start_sec,
                                end_sec=seg.end_sec,
                            )
                        )

                    out_path = build_output_path(item, self.export)
                    cmd, expected_dur = build_ffmpeg_command(
                        item=item,
                        overlays=overlays,
                        edit=self.edit,
                        export=self.export,
                        resolved_encoder=resolved_encoder,
                        out_path=out_path,
                    )

                    run_ffmpeg_with_progress(
                        cmd=cmd,
                        expected_duration=expected_dur,
                        on_progress=lambda pct, r=row_idx: self.item_progress.emit(r, pct),
                        is_cancelled=lambda: self._cancel_requested,
                    )
                    success_count += 1
                    self.item_finished.emit(row_idx, True, str(out_path))

                except InterruptedError:
                    self.item_finished.emit(row_idx, False, "Cancelled")
                    break
                except Exception as exc:
                    error_count += 1
                    self.item_finished.emit(row_idx, False, str(exc))
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)
            self.batch_finished.emit(success_count, error_count, self._cancel_requested)
