"""Interactive WYSIWYG video & caption preview widget with drag-to-position."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QWidget

from app.safe_zones import applies_to as safe_applies_to, is_inside as safe_is_inside, safe_rect
from app.caption_animation import AnimatedCaption, has_motion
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


# Layer indices at or above this belong to hook banners, not caption segments.
HOOK_LAYER_BASE = 1000


class VideoPreviewWidget(QWidget):
    """Displays scaled video frame + aspect fit + watermark + multi-layer draggable captions."""

    position_changed = Signal(int, float, float)  # seg_idx, x_pct, y_pct
    layer_selected = Signal(int)  # seg_idx
    edit_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(320, 360)
        self.setMouseTracking(True)

        self._frame_image: QImage | None = None
        self._src_w: int = 1080
        self._src_h: int = 1920
        self._layers: list[tuple[int, str, CaptionStyle]] = []
        self._selected_idx: int = 0
        self._edit: VideoEditSettings = VideoEditSettings()
        self._export: ExportSettings = ExportSettings()

        self._layer_cache: dict[tuple, tuple[QImage, QRectF]] = {}
        self._anim_cache: dict[tuple, AnimatedCaption] = {}
        # (seg_idx, cache_key, box, style, (animator, t, dur) | None)
        self._rendered_layers: list[tuple] = []
        # Static caption images pre-scaled to the on-screen size, so playback
        # does not rescale full-resolution layers on every frame.
        self._scaled_cache: dict[tuple, QImage] = {}
        self._layer_widget_boxes: list[tuple[int, QRectF, CaptionStyle]] = []

        self._cached_graded_frame: QImage | None = None
        self._cached_grade_key: tuple | None = None

        self._watermark_img: QImage | None = None
        self._watermark_path_loaded: str = ""

        self._canvas_rect_widget: QRectF = QRectF()
        self._dragging: bool = False
        self._drag_seg_idx: int = 0
        self._drag_start_style_pos: tuple[float, float] = (50.0, 80.0)
        self._drag_offset_pct: tuple[float, float] = (0.0, 0.0)
        self._snap_x: bool = False
        self._snap_y: bool = False
        self._safe_zone: str = ""  # "" = hidden, else a key of SAFE_ZONES
        self._safe_zone_label: str = ""

    def set_video_frame(self, img: QImage | None, src_w: int, src_h: int) -> None:
        limit = int(min(840, max(360, max(self.width(), self.height()) * self.devicePixelRatioF())))
        if img is not None and not img.isNull() and max(img.width(), img.height()) > limit:
            img = img.scaled(
                limit,
                limit,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
        self._frame_image = img
        self._src_w = max(2, src_w)
        self._src_h = max(2, src_h)
        self._cached_grade_key = None
        self.update()

    def set_safe_zone(self, zone_id: str, label: str = "") -> None:
        """Show the platform safe area guide (empty zone_id hides it)."""
        self._safe_zone = zone_id or ""
        self._safe_zone_label = label
        self.update()

    def set_state(
        self,
        layers: list[tuple[int, str, CaptionStyle]],
        selected_idx: int,
        edit: VideoEditSettings,
        export: ExportSettings | None = None,
    ) -> None:
        self._layers = layers
        self._selected_idx = selected_idx
        self._edit = edit
        if export is not None:
            self._export = export
        if edit.watermark_path != self._watermark_path_loaded:
            self._watermark_path_loaded = edit.watermark_path
            if edit.watermark_path and Path(edit.watermark_path).is_file():
                self._watermark_img = QImage(edit.watermark_path)
            else:
                self._watermark_img = None
        self.update()

    def _ensure_layers_rendered(self, out_w: int, out_h: int) -> None:
        from dataclasses import asdict

        rendered: list[tuple[int, QImage, QRectF, CaptionStyle]] = []
        active_keys: set[tuple] = set()
        for layer in self._layers:
            seg_idx, text, st = layer[0], layer[1], layer[2]
            anim_t = layer[3] if len(layer) > 3 else None  # (local_t, seg_duration) or None
            key = (text, out_w, out_h, tuple(asdict(st).items()))
            active_keys.add(key)
            if has_motion(st) and anim_t is not None:
                animator = self._anim_cache.get(key)
                if animator is None:
                    animator = AnimatedCaption(text, st, out_w, out_h)
                    self._anim_cache[key] = animator
                # Painted straight onto the widget at display scale in paintEvent
                rendered.append((seg_idx, key, animator.box_rect, st, (animator, anim_t[0], anim_t[1])))
                continue
            if key not in self._layer_cache:
                res = render_caption_image(text, st, out_w, out_h)
                self._layer_cache[key] = (res.image, res.box_rect)
            _img, box = self._layer_cache[key]
            rendered.append((seg_idx, key, box, st, None))
        if len(self._scaled_cache) > 32:
            for k in list(self._scaled_cache.keys()):
                if k[0] not in active_keys:
                    del self._scaled_cache[k]
        if len(self._anim_cache) > 24:
            for k in list(self._anim_cache.keys()):
                if k not in active_keys:
                    del self._anim_cache[k]

        # Prune stale cache entries so memory stays small while scrubbing/typing
        if len(self._layer_cache) > 48:
            for k in list(self._layer_cache.keys()):
                if k not in active_keys:
                    del self._layer_cache[k]
        self._rendered_layers = rendered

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

    def _draw_video_composition(self, out_w: int, out_h: int, target_w: float = 0.0, target_h: float = 0.0) -> QImage:
        """Compose a preview-resolution video frame matching FFmpeg's crop, color, aspect & fit logic."""
        if target_w > 1 and target_h > 1:
            # Exactly the on-screen size: no second rescale when painting
            pw, ph = max(2, int(round(target_w))), max(2, int(round(target_h)))
        else:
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
        dpr = self.devicePixelRatioF()
        comp = self._draw_video_composition(out_w, out_h, disp_w * dpr, disp_h * dpr)
        painter.drawImage(self._canvas_rect_widget, comp)

        # Draw subtle frame border
        painter.setPen(QPen(QColor("#333b4f"), 1.5))
        painter.drawRect(self._canvas_rect_widget)

        # Draw all visible caption overlays at preview scale
        self._ensure_layers_rendered(out_w, out_h)
        sx = disp_w / out_w
        sy = disp_h / out_h

        show_safe = bool(self._safe_zone) and safe_applies_to(out_w, out_h)
        if show_safe:
            sr = safe_rect(self._safe_zone, out_w, out_h)
            safe_w = QRectF(disp_x + sr.x() * sx, disp_y + sr.y() * sy, sr.width() * sx, sr.height() * sy)
            shade = QColor(244, 63, 94, 38)
            canvas = self._canvas_rect_widget
            painter.fillRect(QRectF(canvas.left(), canvas.top(), canvas.width(), safe_w.top() - canvas.top()), shade)
            painter.fillRect(QRectF(canvas.left(), safe_w.bottom(), canvas.width(), canvas.bottom() - safe_w.bottom()), shade)
            painter.fillRect(QRectF(canvas.left(), safe_w.top(), safe_w.left() - canvas.left(), safe_w.height()), shade)
            painter.fillRect(QRectF(safe_w.right(), safe_w.top(), canvas.right() - safe_w.right(), safe_w.height()), shade)
            painter.setPen(QPen(QColor("#22c55e"), 1.2, Qt.PenStyle.DashLine))
            painter.drawRect(safe_w)
            if self._safe_zone_label:
                lf = QFont(self.font().family(), 8)
                painter.setFont(lf)
                painter.setPen(QColor("#86efac"))
                painter.drawText(QRectF(safe_w.left() + 4, safe_w.bottom() - 16, safe_w.width() - 8, 14),
                                 Qt.AlignmentFlag.AlignLeft, f"Safe Zone • {self._safe_zone_label}")
        self._layer_widget_boxes = []
        show_badges = len(self._rendered_layers) > 1
        badge_font = QFont(self.font().family(), 9)
        badge_font.setBold(True)

        for seg_idx, key, box, st, anim in self._rendered_layers:
            if anim is not None:
                animator, a_t, a_dur = anim
                painter.save()
                painter.setClipRect(self._canvas_rect_widget)
                painter.translate(disp_x, disp_y)
                painter.scale(sx, sy)
                animator.paint(painter, a_t, a_dur)
                painter.restore()
            else:
                skey = (key, int(round(disp_w)), int(round(disp_h)), self.devicePixelRatioF())
                scaled = self._scaled_cache.get(skey)
                if scaled is None:
                    full = self._layer_cache[key][0]
                    dpr = self.devicePixelRatioF()
                    scaled = full.scaled(
                        max(1, int(round(disp_w * dpr))),
                        max(1, int(round(disp_h * dpr))),
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    self._scaled_cache[skey] = scaled
                painter.drawImage(self._canvas_rect_widget, scaled)
            if not box.isEmpty():
                widget_box = QRectF(
                    disp_x + box.x() * sx,
                    disp_y + box.y() * sy,
                    box.width() * sx,
                    box.height() * sy,
                )
                self._layer_widget_boxes.append((seg_idx, widget_box, st))
                is_active = seg_idx == self._selected_idx
                outside = show_safe and not safe_is_inside(box, self._safe_zone, out_w, out_h)
                if outside:
                    pen_col = QColor("#f43f5e")
                    pen_w = 2.0
                elif is_active:
                    pen_col = QColor("#38bdf8") if self._dragging else QColor("#818cf8")
                    pen_w = 1.8
                else:
                    pen_col = QColor(148, 163, 184, 95)
                    pen_w = 1.1
                painter.setPen(QPen(pen_col, pen_w, Qt.PenStyle.DashLine))
                painter.drawRect(widget_box)

                if show_badges:
                    badge_rect = QRectF(widget_box.left(), max(disp_y + 2.0, widget_box.top() - 18.0), 26.0, 16.0)
                    painter.fillRect(badge_rect, QColor("#2563eb" if is_active else "#334155"))
                    painter.setPen(QColor("#ffffff"))
                    painter.setFont(badge_font)
                    label = f"H{seg_idx - HOOK_LAYER_BASE + 1}" if seg_idx >= HOOK_LAYER_BASE else f"#{seg_idx + 1}"
                    painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, label)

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

    def _active_layer_pos(self, seg_idx: int) -> tuple[float, float]:
        for layer in self._layers:
            idx, st = layer[0], layer[2]
            if idx == seg_idx:
                return st.x_pct, st.y_pct
        return 50.0, 80.0

    def _widget_pos_to_pct(self, pos: QPointF) -> tuple[float, float]:
        r = self._canvas_rect_widget
        if r.width() <= 1 or r.height() <= 1:
            return self._drag_start_style_pos
        xp = ((pos.x() - r.x()) / r.width()) * 100.0
        yp = ((pos.y() - r.y()) / r.height()) * 100.0
        return max(5.0, min(95.0, xp)), max(5.0, min(95.0, yp))

    def _hit_test_layer(self, pos: QPointF) -> tuple[int, CaptionStyle] | None:
        for seg_idx, wbox, st in reversed(self._layer_widget_boxes):
            if wbox.adjusted(-6.0, -18.0, 6.0, 6.0).contains(pos):
                return seg_idx, st
        return None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._canvas_rect_widget.contains(event.position()):
            hit = self._hit_test_layer(event.position())
            if hit is not None:
                seg_idx, st = hit
                if seg_idx != self._selected_idx:
                    self._selected_idx = seg_idx
                    self.layer_selected.emit(seg_idx)
                base_x, base_y = st.x_pct, st.y_pct
            else:
                seg_idx = self._selected_idx
                base_x, base_y = self._active_layer_pos(seg_idx)

            self._dragging = True
            self._drag_seg_idx = seg_idx
            self._drag_start_style_pos = (base_x, base_y)
            xp, yp = self._widget_pos_to_pct(event.position())
            self._drag_offset_pct = (base_x - xp, base_y - yp)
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
            self.position_changed.emit(self._drag_seg_idx, round(nx, 1), round(ny, 1))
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
