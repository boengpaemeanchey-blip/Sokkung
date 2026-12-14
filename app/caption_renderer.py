"""HarfBuzz-accurate Khmer & multilingual caption renderer using Qt6 QTextLayout."""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QTextLayout,
    QTextOption,
)

from app.models import CaptionStyle


@dataclass
class RenderedCaption:
    """Result of rendering caption text onto a full-resolution transparent canvas."""

    image: QImage
    box_rect: QRectF  # Bounding rect of the visible caption box in canvas pixels


def _build_font(style: CaptionStyle, scale_factor: float = 1.0) -> QFont:
    font = QFont(style.font_family)
    font.setPixelSize(max(10, int(round(style.font_size * scale_factor))))
    font.setBold(style.bold)
    font.setItalic(style.italic)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


def _layout_paragraph_lines(
    text: str,
    font: QFont,
    max_text_width: float,
    align_flag: Qt.AlignmentFlag,
    line_spacing: float,
) -> tuple[list[tuple[QTextLayout, float]], float, float]:
    """Lay out multi-line text using QTextLayout (HarfBuzz shaping) and return layouts + total size."""
    paragraphs = text.replace("\r\n", "\n").split("\n")
    layouts: list[tuple[QTextLayout, float]] = []
    y_cursor = 0.0
    max_used_w = 0.0

    opt = QTextOption()
    opt.setAlignment(align_flag)
    opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)

    for para in paragraphs:
        layout = QTextLayout(para if para else " ", font)
        layout.setTextOption(opt)
        layout.beginLayout()
        para_start_y = y_cursor
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(max_text_width)
            line.setPosition(QPointF(0.0, y_cursor - para_start_y))
            nat = line.naturalTextRect()
            max_used_w = max(max_used_w, nat.width())
            line_h = max(line.height(), 1.0) * line_spacing
            y_cursor += line_h
        layout.endLayout()
        layouts.append((layout, para_start_y))

    total_h = max(1.0, y_cursor)
    return layouts, max(1.0, max_used_w), total_h


def _draw_layouts(
    painter: QPainter,
    layouts: list[tuple[QTextLayout, float]],
    origin_x: float,
    origin_y: float,
    max_text_width: float,
    used_w: float,
    align_flag: Qt.AlignmentFlag,
    color: QColor,
) -> None:
    """Draw all QTextLayout objects in a single color using QPainter."""
    painter.setPen(QPen(color))
    # Shift horizontally so tight box alignment matches requested alignment inside used_w
    for layout, rel_y in layouts:
        for i in range(layout.lineCount()):
            line = layout.lineAt(i)
            nat = line.naturalTextRect()
            # line.position().x() aligns within max_text_width; remap inside used_w
            if align_flag == Qt.AlignmentFlag.AlignCenter:
                x_in_box = (used_w - nat.width()) / 2.0
            elif align_flag == Qt.AlignmentFlag.AlignRight:
                x_in_box = used_w - nat.width()
            else:
                x_in_box = 0.0
            # Draw line at exact position by offsetting from nat.left()
            draw_x = origin_x + x_in_box - nat.left()
            draw_y = origin_y + rel_y + line.position().y()
            line.draw(painter, QPointF(draw_x, draw_y))


def _render_tight_text_layer(
    layouts: list[tuple[QTextLayout, float]],
    used_w: float,
    total_h: float,
    align_flag: Qt.AlignmentFlag,
    color: QColor,
    margin: int,
) -> QImage:
    """Render layouts into a tight ARGB32 image with surrounding margin."""
    img_w = max(4, int(math.ceil(used_w)) + margin * 2)
    img_h = max(4, int(math.ceil(total_h)) + margin * 2)
    img = QImage(img_w, img_h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    _draw_layouts(p, layouts, float(margin), float(margin), used_w, used_w, align_flag, color)
    p.end()
    return img


def render_caption_image(
    text: str,
    style: CaptionStyle,
    canvas_width: int,
    canvas_height: int,
) -> RenderedCaption:
    """Render a styled caption onto a transparent QImage matching canvas dimensions.

    Font size, outline, shadow, and paddings scale proportionally to canvas height
    relative to a 1080p reference height (1920 for portrait or 1080 for landscape),
    ensuring consistent look across 720p/1080p/4K videos.
    """
    canvas = QImage(canvas_width, canvas_height, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(Qt.GlobalColor.transparent)

    if not text or not text.strip():
        return RenderedCaption(image=canvas, box_rect=QRectF())

    # Scale relative to short-side 1080px so 1080x1920 and 1920x1080 share crisp sizing
    short_side = min(canvas_width, canvas_height)
    scale_factor = max(0.35, short_side / 1080.0)

    font = _build_font(style, scale_factor)
    align_map = {
        "left": Qt.AlignmentFlag.AlignLeft,
        "center": Qt.AlignmentFlag.AlignCenter,
        "right": Qt.AlignmentFlag.AlignRight,
    }
    align_flag = align_map.get(style.align, Qt.AlignmentFlag.AlignCenter)

    max_text_w = max(120.0, canvas_width * (style.max_width_pct / 100.0))
    layouts, used_w, total_h = _layout_paragraph_lines(
        text.strip(),
        font,
        max_text_w,
        align_flag,
        max(0.9, style.line_spacing),
    )

    outline_w = int(round(style.outline_width * scale_factor)) if style.outline_enabled else 0
    outline_w = max(0, min(28, outline_w))

    sh_dx = int(round(style.shadow_offset_x * scale_factor)) if style.shadow_enabled else 0
    sh_dy = int(round(style.shadow_offset_y * scale_factor)) if style.shadow_enabled else 0

    # Extra headroom for Khmer subscripts (ជើង) & upper vowels + outline
    extra_pad = outline_w + max(6, int(round(8 * scale_factor)))
    pad_x = int(round(style.bg_padding_x * scale_factor)) if style.bg_enabled else 0
    pad_y = int(round(style.bg_padding_y * scale_factor)) if style.bg_enabled else 0
    radius = int(round(style.bg_radius * scale_factor))

    box_w = used_w + (pad_x * 2) + (extra_pad * 2)
    box_h = total_h + (pad_y * 2) + (extra_pad * 2)

    center_x = canvas_width * (style.x_pct / 100.0)
    center_y = canvas_height * (style.y_pct / 100.0)

    box_x = max(8.0, min(canvas_width - box_w - 8.0, center_x - box_w / 2.0))
    box_y = max(8.0, min(canvas_height - box_h - 8.0, center_y - box_h / 2.0))
    box_rect = QRectF(box_x, box_y, box_w, box_h)

    text_origin_x = box_x + pad_x + extra_pad
    text_origin_y = box_y + pad_y + extra_pad

    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    # 1. Background Box / Pill
    if style.bg_enabled:
        bg_col = QColor(style.bg_color)
        bg_col.setAlpha(max(0, min(255, style.bg_opacity)))
        bg_path = QPainterPath()
        bg_path.addRoundedRect(box_rect, radius, radius)
        painter.fillPath(bg_path, bg_col)

    # 2. Drop Shadow (softened via smooth downscale/upscale of tight text mask)
    if style.shadow_enabled and (sh_dx != 0 or sh_dy != 0):
        sh_col = QColor(style.shadow_color)
        sh_col.setAlpha(max(0, min(255, style.shadow_opacity)))
        sh_margin = extra_pad + 6
        sh_img = _render_tight_text_layer(layouts, used_w, total_h, align_flag, sh_col, sh_margin)
        # Soft blur approximation using smooth downscale -> upscale
        soft_w = max(2, sh_img.width() // 3)
        soft_h = max(2, sh_img.height() // 3)
        blurred = sh_img.scaled(
            soft_w, soft_h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
        ).scaled(
            sh_img.width(),
            sh_img.height(),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        painter.drawImage(
            QPointF(text_origin_x - sh_margin + sh_dx, text_origin_y - sh_margin + sh_dy),
            blurred,
        )

    # 3. Outline / Stroke (concentric radial passes preserve 100% HarfBuzz Khmer shaping)
    if outline_w > 0:
        out_col = QColor(style.outline_color)
        rings = [outline_w] if outline_w <= 3 else [max(2, outline_w // 2), outline_w]
        for r in rings:
            steps = max(12, min(28, r * 4))
            for i in range(steps):
                angle = (2.0 * math.pi * i) / steps
                ox = math.cos(angle) * r
                oy = math.sin(angle) * r
                _draw_layouts(
                    painter,
                    layouts,
                    text_origin_x + ox,
                    text_origin_y + oy,
                    used_w,
                    used_w,
                    align_flag,
                    out_col,
                )

    # 4. Main Foreground Text
    fg_col = QColor(style.text_color)
    _draw_layouts(
        painter,
        layouts,
        text_origin_x,
        text_origin_y,
        used_w,
        used_w,
        align_flag,
        fg_col,
    )

    painter.end()
    return RenderedCaption(image=canvas, box_rect=box_rect)
