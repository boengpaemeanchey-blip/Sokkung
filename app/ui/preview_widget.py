"""Interactive WYSIWYG video & caption preview widget with drag-to-position."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPaintEvent, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from app.caption_renderer import render_caption_image
from app.models import (
    CaptionStyle,
    ExportSettings,
    VideoEditSettings,
    compute_cropped_dimensions,
    compute_output_dimensions,
)


def _build_channel_lut(brightness: float, contrast: float, gamma: float, shift: float) -> bytes:
    inv_gamma = 1.0 / max(0.2, gamma)
    table = bytearray(256)
    for v in range(256):
        x = (v / 255.0 - 0.5) * contrast + 0.5 + brightness
        x = max(0.0, min(1.0, x)) ** inv_gamma
        x = max(0.0, min(1.0, x + shift))
        table[v] = int(round(x * 255.0))
    return bytes(table)


def _apply_color_grading_qimage(img: QImage, edit: VideoEditSettings) -> QImage:
    """Apply live preview color adjustments matching FFmpeg eq + colorbalance."""
    needs_lut = (
        abs(edit.brightness) > 0.005
        or abs(edit.contrast - 1.0) > 0.005
        or abs(edit.gamma - 1.0) > 0.005
        or edit.warmth != 0
    )
    needs_sat = abs(edit.saturation - 1.0) > 0.005
    if not needs_lut and not needs_sat:
        return img

    rgba = img.convertToFormat(QImage.Format.Format_RGBA8888)
    if needs_lut:
        w_shift = max(-0.35, min(0.35, edit.warmth / 200.0))
        lut_r = _build_channel_lut(edit.brightness, edit.contrast, edit.gamma, w_shift)
        lut_g = _build_channel_lut(edit.brightness, edit.contrast, edit.gamma, w_shift * 0.25)
        lut_b = _build_channel_lut(edit.brightness, edit.contrast, edit.gamma, -w_shift)
        mv = memoryview(rgba.bits())
        buf = bytearray(mv)
        buf[0::4] = buf[0::4].translate(lut_r)
        buf[1::4] = buf[1::4].translate(lut_g)
        buf[2::4] = buf[2::4].translate(lut_b)
        mv[:] = buf

    if needs_sat:
        try:
            from PIL import Image, ImageEnhance

            pil_img = Image.frombuffer(
                "RGBA",
                (rgba.width(), rgba.height()),
                bytes(rgba.bits()),
                "raw",
                "RGBA",
                rgba.bytesPerLine(),
                1,
            )
            enhanced = ImageEnhance.Color(pil_img).enhance(max(0.0, edit.saturation))
            raw_out = enhanced.tobytes("raw", "RGBA")
            mv = memoryview(rgba.bits())
            mv[: len(raw_out)] = raw_out
        except Exception:
            pass

    return rgba


class VideoPreviewWidget(QWidget):
    """Displays scaled video frame + aspect fit + watermark + draggable caption overlay."""

    position_changed = Signal(float, float)  # x_pct, y_pct
    edit_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(320, 360)
        self.setMouseTracking(True)

        self._frame_image: QImage | None = None
        self._src_w: int = 1080
        self._src_h: int = 1920
        self._caption_text: str = ""
        self._style: CaptionStyle = CaptionStyle()
        self._edit: VideoEditSettings = VideoEditSettings()
        self._export: ExportSettings = ExportSettings()

        self._cached_cap_img: QImage | None = None
        self._cached_cap_box: QRectF = QRectF()
        self._cached_canvas_size: tuple[int, int] = (1080, 1920)
        self._cached_cap_key: tuple | None = None
        self._dirty_caption: bool = True

        self._cached_graded_frame: QImage | None = None
        self._cached_grade_key: tuple | None = None

        self._watermark_img: QImage | None = None
        self._watermark_path_loaded: str = ""

        self._canvas_rect_widget: QRectF = QRectF()
        self._dragging: bool = False
        self._drag_offset_pct: tuple[float, float] = (0.0, 0.0)
        self._snap_x: bool = False
        self._snap_y: bool = False

    def set_video_frame(self, img: QImage | None, src_w: int, src_h: int) -> None:
        if img is not None and not img.isNull() and max(img.width(), img.height()) > 840:
            img = img.scaled(
                840,
                840,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
        self._frame_image = img
        self._src_w = max(2, src_w)
        self._src_h = max(2, src_h)
        self._cached_grade_key = None
        self.update()

    def set_state(
        self,
        caption_text: str,
        style: CaptionStyle,
        edit: VideoEditSettings,
        export: ExportSettings | None = None,
    ) -> None:
        from dataclasses import asdict

        self._caption_text = caption_text
        self._style = style
        self._edit = edit
        if export is not None:
            self._export = export
        if edit.watermark_path != self._watermark_path_loaded:
            self._watermark_path_loaded = edit.watermark_path
            if edit.watermark_path and Path(edit.watermark_path).is_file():
                self._watermark_img = QImage(edit.watermark_path)
            else:
                self._watermark_img = None

        cap_key = (caption_text, tuple(asdict(style).items()))
        if cap_key != self._cached_cap_key:
            self._cached_cap_key = cap_key
            self._dirty_caption = True
        self.update()

    def _ensure_caption_cache(self, out_w: int, out_h: int) -> None:
        if not self._dirty_caption and self._cached_canvas_size == (out_w, out_h):
            return
        res = render_caption_image(self._caption_text, self._style, out_w, out_h)
        self._cached_cap_img = res.image
        self._cached_cap_box = res.box_rect
        self._cached_canvas_size = (out_w, out_h)
        self._dirty_caption = False

    def _get_processed_frame(self) -> QImage | None:
        if self._frame_image is None or self._frame_image.isNull():
            return None
        e = self._edit
        grade_key = (
            id(self._frame_image),
            e.crop_left_pct,
            e.crop_right_pct,
            e.crop_top_pct,
            e.crop_bottom_pct,
            round(e.brightness, 3),
            round(e.contrast, 3),
            round(e.saturation, 3),
            round(e.gamma, 3),
            e.warmth,
        )
        if self._cached_grade_key == grade_key and self._cached_graded_frame is not None:
            return self._cached_graded_frame

        img = self._frame_image
        if (
            e.crop_left_pct > 0
            or e.crop_right_pct > 0
            or e.crop_top_pct > 0
            or e.crop_bottom_pct > 0
        ):
            fw, fh = img.width(), img.height()
            keep_w = max(0.1, 1.0 - (e.crop_left_pct + e.crop_right_pct) / 100.0)
            keep_h = max(0.1, 1.0 - (e.crop_top_pct + e.crop_bottom_pct) / 100.0)
            cw = max(2, int(fw * keep_w))
            ch = max(2, int(fh * keep_h))
            cx = min(fw - cw, max(0, int(fw * (e.crop_left_pct / 100.0))))
            cy = min(fh - ch, max(0, int(fh * (e.crop_top_pct / 100.0))))
            img = img.copy(cx, cy, cw, ch)

        img = _apply_color_grading_qimage(img, e)
        self._cached_graded_frame = img
        self._cached_grade_key = grade_key
        return img

    def _draw_video_composition(self, out_w: int, out_h: int) -> QImage:
        """Compose a preview-resolution video frame matching FFmpeg's crop, color, aspect & fit logic."""
        # Use a fast preview resolution capped at ~720px on longest side
        scale = min(1.0, 720.0 / max(out_w, out_h))
        pw = max(2, int(round(out_w * scale)))
        ph = max(2, int(round(out_h * scale)))

        comp = QImage(pw, ph, QImage.Format.Format_ARGB32_Premultiplied)
        comp.fill(QColor(self._edit.pad_color) if self._edit.fit_mode == "solid_pad" else QColor("#090b10"))

        p = QPainter(comp)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        frame = self._get_processed_frame()
        if frame is not None and not frame.isNull():
            fw, fh = frame.width(), frame.height()
            if self._edit.fit_mode == "crop_fill" and self._edit.aspect_ratio != "original":
                # Scale to cover and center crop
                s = max(pw / fw, ph / fh)
                dw, dh = fw * s, fh * s
                dx, dy = (pw - dw) / 2.0, (ph - dh) / 2.0
                p.drawImage(QRectF(dx, dy, dw, dh), frame)
            else:
                if self._edit.fit_mode == "blur_pad" and self._edit.aspect_ratio != "original":
                    # Fast simulated blur background
                    s_bg = max(pw / fw, ph / fh)
                    bw, bh = fw * s_bg, fh * s_bg
                    tiny = frame.scaled(
                        max(8, pw // 14),
                        max(8, ph // 14),
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    p.drawImage(QRectF((pw - bw) / 2.0, (ph - bh) / 2.0, bw, bh), tiny)
                    p.fillRect(0, 0, pw, ph, QColor(0, 0, 0, 45))

                s_fg = min(pw / fw, ph / fh)
                dw, dh = fw * s_fg, fh * s_fg
                p.drawImage(QRectF((pw - dw) / 2.0, (ph - dh) / 2.0, dw, dh), frame)
        else:
            # Placeholder gradient frame when no video is loaded
            p.fillRect(0, 0, pw, ph, QColor("#1a1f2c"))
            p.setPen(QColor("#5b657d"))
            p.drawText(
                QRectF(0, 0, pw, ph),
                Qt.AlignmentFlag.AlignCenter,
                f"{out_w} x {out_h}\nPreview",
            )

        # Optional watermark preview
        if self._watermark_img is not None and not self._watermark_img.isNull():
            wm_w = max(12.0, pw * (self._edit.watermark_size_pct / 100.0))
            wm_h = wm_w * (self._watermark_img.height() / max(1, self._watermark_img.width()))
            margin = max(6.0, pw * 0.03)
            pos = self._edit.watermark_pos
            wx = margin if "left" in pos else (pw - wm_w - margin)
            wy = margin if "top" in pos else (ph - wm_h - margin)
            p.save()
            p.setOpacity(max(0.05, min(1.0, self._edit.watermark_opacity / 100.0)))
            p.drawImage(QRectF(wx, wy, wm_w, wm_h), self._watermark_img)
            p.restore()

        p.end()
        return comp

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        painter.fillRect(self.rect(), QColor("#0d0f14"))

        cropped_w, cropped_h = compute_cropped_dimensions(self._src_w, self._src_h, self._edit)
        out_w, out_h = compute_output_dimensions(
            cropped_w,
            cropped_h,
            self._edit.aspect_ratio,
            self._export.resolution_preset,
            self._export.custom_width,
            self._export.custom_height,
        )
        avail_w = max(40, self.width() - 24)
        avail_h = max(40, self.height() - 24)
        fit_scale = min(avail_w / out_w, avail_h / out_h)
        disp_w = out_w * fit_scale
        disp_h = out_h * fit_scale
        disp_x = (self.width() - disp_w) / 2.0
        disp_y = (self.height() - disp_h) / 2.0
        self._canvas_rect_widget = QRectF(disp_x, disp_y, disp_w, disp_h)

        # Draw video canvas
        comp = self._draw_video_composition(out_w, out_h)
        painter.drawImage(self._canvas_rect_widget, comp)

        # Draw subtle frame border
        painter.setPen(QPen(QColor("#333b4f"), 1.5))
        painter.drawRect(self._canvas_rect_widget)

        # Draw caption overlay at preview scale (pixel-accurate!)
        self._ensure_caption_cache(out_w, out_h)
        if self._cached_cap_img is not None and not self._cached_cap_img.isNull():
            painter.drawImage(self._canvas_rect_widget, self._cached_cap_img)

        # Draw interactive box outline while dragging or hovering
        if not self._cached_cap_box.isEmpty():
            sx = disp_w / out_w
            sy = disp_h / out_h
            widget_box = QRectF(
                disp_x + self._cached_cap_box.x() * sx,
                disp_y + self._cached_cap_box.y() * sy,
                self._cached_cap_box.width() * sx,
                self._cached_cap_box.height() * sy,
            )
            pen_col = QColor("#818cf8") if self._dragging else QColor(129, 140, 248, 95)
            pen = QPen(pen_col, 1.5, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawRect(widget_box)

        # Draw center snap guides while dragging
        if self._dragging:
            guide_pen = QPen(QColor("#22d3ee"), 1.2, Qt.PenStyle.DashLine)
            painter.setPen(guide_pen)
            if self._snap_x:
                cx = disp_x + disp_w / 2.0
                painter.drawLine(QPointF(cx, disp_y), QPointF(cx, disp_y + disp_h))
            if self._snap_y:
                cy = disp_y + disp_h / 2.0
                painter.drawLine(QPointF(disp_x, cy), QPointF(disp_x + disp_w, cy))

        painter.end()

    def _widget_pos_to_pct(self, pos: QPointF) -> tuple[float, float]:
        r = self._canvas_rect_widget
        if r.width() <= 1 or r.height() <= 1:
            return self._style.x_pct, self._style.y_pct
        xp = ((pos.x() - r.x()) / r.width()) * 100.0
        yp = ((pos.y() - r.y()) / r.height()) * 100.0
        return max(5.0, min(95.0, xp)), max(5.0, min(95.0, yp))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._canvas_rect_widget.contains(event.position()):
            self._dragging = True
            xp, yp = self._widget_pos_to_pct(event.position())
            self._drag_offset_pct = (self._style.x_pct - xp, self._style.y_pct - yp)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.update()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            xp, yp = self._widget_pos_to_pct(event.position())
            nx = max(5.0, min(95.0, xp + self._drag_offset_pct[0]))
            ny = max(5.0, min(95.0, yp + self._drag_offset_pct[1]))
            self._snap_x = abs(nx - 50.0) < 2.2
            self._snap_y = abs(ny - 50.0) < 2.2
            if self._snap_x:
                nx = 50.0
            if self._snap_y:
                ny = 50.0
            self.position_changed.emit(round(nx, 1), round(ny, 1))
        elif self._canvas_rect_widget.contains(event.position()):
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._snap_x = False
            self._snap_y = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.update()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.edit_requested.emit()
        super().mouseDoubleClickEvent(event)
