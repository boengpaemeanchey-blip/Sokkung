"""HarfBuzz-accurate Khmer & multilingual caption renderer using Qt6 QTextLayout."""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QTextLayout,
    QTextOption,
)

from app.models import CaptionStyle
from app.text_units import emphasis_ranges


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
    color: QColor | QBrush,
) -> None:
    """Draw all QTextLayout objects in one colour (or brush, e.g. a gradient) using QPainter."""
    painter.setPen(QPen(color) if isinstance(color, QColor) else QPen(color, 1.0))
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


@dataclass
class CaptionLayout:
    """Measured caption layout shared by the static and the animated renderers."""

    layouts: list[tuple[QTextLayout, float]]
    para_offsets: list[int]  # index of each paragraph's first char in the stripped text
    used_w: float
    total_h: float
    align_flag: Qt.AlignmentFlag
    box_rect: QRectF
    text_origin: QPointF
    outline_w: int
    sh_dx: int
    sh_dy: int
    extra_pad: int
    radius: int
    font_px: float = 0.0
    text: str = ""  # the laid-out (stripped) text
    emphasis: list[tuple[int, int]] | None = None  # highlighted word ranges ("color"/"box" looks)


def layout_caption(text: str, style: CaptionStyle, canvas_width: int, canvas_height: int) -> CaptionLayout | None:
    """Lay out stripped caption text and compute its box on the canvas (None if empty).

    Font size, outline, shadow, and paddings scale proportionally to the canvas
    short side relative to 1080 px, so 720p/1080p/4K videos look the same.
    """
    text = (text or "").strip()
    if not text:
        return None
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
    norm = text.replace("\r\n", "\n")
    layouts, used_w, total_h = _layout_paragraph_lines(
        norm, font, max_text_w, align_flag, max(0.9, style.line_spacing)
    )
    para_offsets: list[int] = []
    off = 0
    for para in norm.split("\n"):
        para_offsets.append(off)
        off += len(para) + 1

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
    origin = QPointF(box_x + pad_x + extra_pad, box_y + pad_y + extra_pad)
    emph = None
    if getattr(style, "emphasis", "none") in ("color", "box"):
        emph = emphasis_ranges(norm, getattr(style, "emphasis_target", "last")) or None
    return CaptionLayout(
        layouts, para_offsets, used_w, total_h, align_flag, box_rect, origin,
        outline_w, sh_dx, sh_dy, extra_pad, radius, float(font.pixelSize()), norm, emph,
    )


def text_range_rects(lay: CaptionLayout, start: int, end: int, exact: bool = False) -> list[QRectF]:
    """Canvas rects covering characters [start, end) of the stripped text, one per line.

    exact=True cuts the rects exactly at the character edges inside a line (for
    two-colour clipping) and only pads where the range reaches a line end.
    """
    rects: list[QRectF] = []
    pad = float(lay.extra_pad)
    for (layout, rel_y), p_off in zip(lay.layouts, lay.para_offsets):
        para_len = len(layout.text())
        a = max(start, p_off) - p_off
        b = min(end, p_off + para_len) - p_off
        if a >= b:
            continue
        for i in range(layout.lineCount()):
            line = layout.lineAt(i)
            ls, le = line.textStart(), line.textStart() + line.textLength()
            la, lb = max(a, ls), min(b, le)
            if la >= lb:
                continue
            nat = line.naturalTextRect()
            if lay.align_flag == Qt.AlignmentFlag.AlignCenter:
                x_in_box = (lay.used_w - nat.width()) / 2.0
            elif lay.align_flag == Qt.AlignmentFlag.AlignRight:
                x_in_box = lay.used_w - nat.width()
            else:
                x_in_box = 0.0
            draw_x = lay.text_origin.x() + x_in_box - nat.left()
            draw_y = lay.text_origin.y() + rel_y + line.position().y()
            x1 = line.cursorToX(la)[0]
            x2 = line.cursorToX(lb)[0]
            left, right = min(x1, x2), max(x1, x2)
            if exact:
                grow_l = pad * 2 if la == ls else 0.0
                grow_r = pad * 2 if para_text_end(layout.text(), lb) >= le else 0.0
                rects.append(QRectF(draw_x + left - grow_l, draw_y - pad, right - left + grow_l + grow_r, line.height() + pad * 2))
            else:
                rects.append(QRectF(draw_x + left - pad * 0.5, draw_y - pad, right - left + pad, line.height() + pad * 2))
    return rects


def para_text_end(text: str, pos: int) -> int:
    """Index after any spaces that follow pos (a word at a line end may be followed by one)."""
    while pos < len(text) and text[pos] in " \u200b":
        pos += 1
    return pos


def word_box_rects(lay: CaptionLayout, start: int, end: int) -> list[QRectF]:
    """Rounded 'block' rects hugging characters [start, end), one per line."""
    out: list[QRectF] = []
    em = lay.font_px
    txt = lay.text
    joined_l = start > 0 and start <= len(txt) and not txt[start - 1].isspace() and txt[start - 1] != "\u200b"
    joined_r = end < len(txt) and not txt[end].isspace() and txt[end] != "\u200b"
    rects = text_range_rects(lay, start, end)
    for i, r in enumerate(rects):
        # text_range_rects pads by extra_pad; trim back to the glyph line, then add a small margin
        inner = r.adjusted(lay.extra_pad * 0.5, lay.extra_pad, -lay.extra_pad * 0.5, -lay.extra_pad)
        ml = em * (0.04 if joined_l and i == 0 else 0.16)
        mr = em * (0.04 if joined_r and i == len(rects) - 1 else 0.16)
        out.append(inner.adjusted(-ml, em * 0.02, mr, -em * 0.02))
    return out


def _gradient_brush(spec: str, lay: CaptionLayout) -> QBrush | None:
    """Left-to-right gradient brush across the caption text, from '#RRGGBB,#RRGGBB[,...]'."""
    cols = [QColor(c.strip()) for c in (spec or "").split(",") if c.strip()]
    cols = [c for c in cols if c.isValid()]
    if len(cols) < 2:
        return None
    x0 = lay.text_origin.x()
    grad = QLinearGradient(QPointF(x0, 0.0), QPointF(x0 + max(1.0, lay.used_w), 0.0))
    for i, c in enumerate(cols):
        grad.setColorAt(i / (len(cols) - 1), c)
    return QBrush(grad)


def _glow_layer(lay: CaptionLayout, color: QColor) -> tuple[QPointF, QImage]:
    """Thickened, blurred copy of the text in one colour, and where to draw it."""
    spread = max(2.0, lay.font_px * 0.07)
    margin = lay.extra_pad + int(lay.font_px * 0.55) + 6
    img_w = max(4, int(math.ceil(lay.used_w)) + margin * 2)
    img_h = max(4, int(math.ceil(lay.total_h)) + margin * 2)
    img = QImage(img_w, img_h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    for i in range(12):
        ang = 2.0 * math.pi * i / 12
        _draw_layouts(
            p, lay.layouts, margin + math.cos(ang) * spread, margin + math.sin(ang) * spread,
            lay.used_w, lay.used_w, lay.align_flag, color,
        )
    p.end()
    soft = _soft(img, max(3, int(round(lay.font_px / 7.0))))
    out = QImage(img_w, img_h, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    for _ in range(3):  # stack the blur so the halo is bright near the letters
        p.drawImage(0, 0, soft)
    p.end()
    return QPointF(lay.text_origin.x() - margin, lay.text_origin.y() - margin), out


def _soft(img: QImage, factor: int) -> QImage:
    """Cheap blur: smooth downscale then upscale."""
    w, h = img.width(), img.height()
    small = img.scaled(
        max(2, w // factor), max(2, h // factor),
        Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation,
    )
    return small.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def paint_caption(
    painter: QPainter,
    lay: CaptionLayout,
    style: CaptionStyle,
    draw_background: bool = True,
    draw_text: bool = True,
    text_color: str | None = None,
) -> None:
    """Paint background box, shadow, outline and text of a laid-out caption."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    layouts, used_w, total_h, align_flag = lay.layouts, lay.used_w, lay.total_h, lay.align_flag
    text_origin_x, text_origin_y = lay.text_origin.x(), lay.text_origin.y()

    # 1. Background Box / Pill
    if draw_background and style.bg_enabled:
        bg_col = QColor(style.bg_color)
        bg_col.setAlpha(max(0, min(255, style.bg_opacity)))
        bg_path = QPainterPath()
        bg_path.addRoundedRect(lay.box_rect, lay.radius, lay.radius)
        painter.fillPath(bg_path, bg_col)
    if not draw_text:
        return

    # 2. Glow (soft neon halo in glow_color around the letters)
    if getattr(style, "glow_enabled", False):
        painter.drawImage(*_glow_layer(lay, QColor(style.glow_color)))

    # 3. Drop Shadow (softened via smooth downscale/upscale of tight text mask)
    if style.shadow_enabled and (lay.sh_dx != 0 or lay.sh_dy != 0):
        sh_col = QColor(style.shadow_color)
        sh_col.setAlpha(max(0, min(255, style.shadow_opacity)))
        sh_margin = lay.extra_pad + 6
        sh_img = _render_tight_text_layer(layouts, used_w, total_h, align_flag, sh_col, sh_margin)
        painter.drawImage(
            QPointF(text_origin_x - sh_margin + lay.sh_dx, text_origin_y - sh_margin + lay.sh_dy),
            _soft(sh_img, 3),
        )

    # 4. Highlighted word: a colour block behind it ("box", under the outline so
    #    touching letters stay clean) and/or its own text colour
    mode = getattr(style, "emphasis", "none")
    emph_clip: QPainterPath | None = None
    emph_col: QColor | None = None
    if lay.emphasis and mode in ("color", "box"):
        emph_clip = QPainterPath()
        for a, b in lay.emphasis:
            for r in text_range_rects(lay, a, b, exact=True):
                emph_clip.addRect(r)
        if mode == "box":
            box_col = QColor(style.emphasis_color)
            rad = lay.font_px * 0.16
            for a, b in lay.emphasis:
                for r in word_box_rects(lay, a, b):
                    path = QPainterPath()
                    path.addRoundedRect(r, rad, rad)
                    painter.fillPath(path, box_col)
            emph_col = QColor(style.emphasis_text_color)
        else:
            emph_col = QColor(style.emphasis_color)
        if text_color:
            emph_col = QColor(text_color)

    # 5. Outline / Stroke (concentric radial passes preserve 100% HarfBuzz Khmer shaping)
    if lay.outline_w > 0:
        out_col = QColor(style.outline_color)
        ow = lay.outline_w
        rings = [ow] if ow <= 3 else [max(2, ow // 2), ow]
        for r in rings:
            steps = max(12, min(28, r * 4))
            for i in range(steps):
                angle = (2.0 * math.pi * i) / steps
                _draw_layouts(
                    painter, layouts,
                    text_origin_x + math.cos(angle) * r, text_origin_y + math.sin(angle) * r,
                    used_w, used_w, align_flag, out_col,
                )

    # 6. Main Foreground Text (solid, gradient or override colour)
    fg: QColor | QBrush = QColor(text_color or style.text_color)
    if not text_color and getattr(style, "text_gradient", ""):
        fg = _gradient_brush(style.text_gradient, lay) or fg
    if emph_clip is None:
        _draw_layouts(painter, layouts, text_origin_x, text_origin_y, used_w, used_w, align_flag, fg)
        return
    everything = QPainterPath()
    everything.addRect(lay.box_rect.adjusted(-4000, -4000, 4000, 4000))
    painter.save()
    painter.setClipPath(everything.subtracted(emph_clip), Qt.ClipOperation.IntersectClip)
    _draw_layouts(painter, layouts, text_origin_x, text_origin_y, used_w, used_w, align_flag, fg)
    painter.restore()
    painter.save()
    painter.setClipPath(emph_clip, Qt.ClipOperation.IntersectClip)
    _draw_layouts(painter, layouts, text_origin_x, text_origin_y, used_w, used_w, align_flag, emph_col)
    painter.restore()


def render_caption_image(
    text: str,
    style: CaptionStyle,
    canvas_width: int,
    canvas_height: int,
    draw_background: bool = True,
    draw_text: bool = True,
    text_color: str | None = None,
) -> RenderedCaption:
    """Render a styled caption onto a transparent QImage matching canvas dimensions."""
    canvas = QImage(canvas_width, canvas_height, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(Qt.GlobalColor.transparent)
    lay = layout_caption(text, style, canvas_width, canvas_height)
    if lay is None:
        return RenderedCaption(image=canvas, box_rect=QRectF())
    painter = QPainter(canvas)
    paint_caption(painter, lay, style, draw_background, draw_text, text_color)
    painter.end()
    return RenderedCaption(image=canvas, box_rect=lay.box_rect)
