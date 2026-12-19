"""Caption motion graphics: pop, fade, slide, typewriter, word-by-word and karaoke.

The same AnimatedCaption object paints the live preview and the exported
frames, so what you see is what you export. Khmer text is shaped once for the
whole caption (HarfBuzz via Qt) and effects only clip, move, scale or recolour
parts of it, so subscripts (ជើង) and vowels never break apart.

Word-level effects split the caption on spaces or zero-width spaces (U+200B),
which Khmer typists already put between words. A caption with no separators is
split into groups of syllables instead.
"""

from __future__ import annotations

import math
from dataclasses import replace

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QPainterPath, QTransform

from app.caption_renderer import CaptionLayout, layout_caption, paint_caption, text_range_rects
from app.models import CaptionSegment, CaptionStyle
from app.text_units import split_spoken_syllables, split_syllables, split_units  # noqa: F401 (re-exported)

ANIMATIONS: dict[str, tuple[str, str]] = {
    "none": ("គ្មានចលនា", "None"),
    "pop": ("លោតចេញ (Pop)", "Pop In"),
    "fade": ("ស្រអាប់ចូល-ចេញ (Fade)", "Fade In/Out"),
    "slide_up": ("រអិលឡើង (Slide Up)", "Slide Up"),
    "typewriter": ("វាយអក្សរ (Typewriter)", "Typewriter"),
    "word_pop": ("ពាក្យម្ដងមួយ (Word Pop)", "Word by Word Pop"),
    "karaoke": ("បន្លិចពាក្យ (Karaoke)", "Karaoke Highlight"),
}

# Entrance and exit motions wrap any effect above (e.g. Karaoke + Pop In + Fade Out).
IN_MOTIONS: dict[str, tuple[str, str]] = {
    "none": ("គ្មាន", "None"),
    "fade": ("ស្រអាប់ចូល (Fade)", "Fade"),
    "pop": ("លោតចេញ (Pop)", "Pop"),
    "zoom_in": ("ពង្រីកចូល (Zoom)", "Zoom In"),
    "soft": ("ផុសស្រទន់ (Soft)", "Soft Focus"),
    "slide_up": ("រអិលពីក្រោម (Slide Up)", "Slide Up"),
    "slide_down": ("រអិលពីលើ (Slide Down)", "Slide Down"),
    "slide_left": ("រអិលពីស្ដាំ (Slide Left)", "Slide Left"),
    "slide_right": ("រអិលពីឆ្វេង (Slide Right)", "Slide Right"),
    "drop_bounce": ("ធ្លាក់លោត (Drop Bounce)", "Drop Bounce"),
    "spin": ("បង្វិលចូល (Spin)", "Spin In"),
    "stretch": ("យឺតចេញ (Stretch)", "Elastic Stretch"),
}
OUT_MOTIONS: dict[str, tuple[str, str]] = {
    "none": ("គ្មាន", "None"),
    "fade": ("ស្រអាប់ចេញ (Fade)", "Fade"),
    "pop_out": ("បង្រួមបាត់ (Pop Out)", "Pop Out"),
    "zoom_out": ("ពង្រីកបាត់ (Zoom Out)", "Zoom Out"),
    "slide_up": ("រអិលឡើងលើ (Slide Up)", "Slide Up"),
    "slide_down": ("រអិលចុះក្រោម (Slide Down)", "Slide Down"),
    "slide_left": ("រអិលទៅឆ្វេង (Slide Left)", "Slide Left"),
    "slide_right": ("រអិលទៅស្ដាំ (Slide Right)", "Slide Right"),
    "drop": ("ធ្លាក់ចុះ (Drop)", "Drop"),
    "spin_out": ("បង្វិលចេញ (Spin)", "Spin Out"),
    "shrink": ("បត់បាត់ (Fold)", "Fold Away"),
}
IN_SEC = 0.45
OUT_SEC = 0.35


def has_motion(style: CaptionStyle) -> bool:
    """True when a caption needs the animated renderer (any effect, in or out)."""
    return any(
        getattr(style, k, "none") not in ("", "none") for k in ("animation", "anim_in", "anim_out")
    )


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def _ease_out_cubic(p: float) -> float:
    return 1.0 - (1.0 - p) ** 3


def _ease_out_back(p: float) -> float:
    c1, c3 = 1.70158, 2.70158
    return 1.0 + c3 * (p - 1.0) ** 3 + c1 * (p - 1.0) ** 2


def _ease_out_elastic(p: float) -> float:
    if p <= 0.0 or p >= 1.0:
        return _clamp(p)
    return 2.0 ** (-10.0 * p) * math.sin((p * 10.0 - 0.75) * (2.0 * math.pi / 3.0)) + 1.0


def _ease_out_bounce(p: float) -> float:
    n1, d1 = 7.5625, 2.75
    if p < 1 / d1:
        return n1 * p * p
    if p < 2 / d1:
        p -= 1.5 / d1
        return n1 * p * p + 0.75
    if p < 2.5 / d1:
        p -= 2.25 / d1
        return n1 * p * p + 0.9375
    p -= 2.625 / d1
    return n1 * p * p + 0.984375


def _ease_in_cubic(p: float) -> float:
    return p ** 3


def _ease_in_back(p: float) -> float:
    c1 = 1.70158
    return (c1 + 1.0) * p ** 3 - c1 * p ** 2


def _ease_in_out_sine(p: float) -> float:
    return -(math.cos(math.pi * p) - 1.0) / 2.0


def _motion_state(name: str, p: float, entering: bool, box: QRectF, w: int, h: int):
    """(opacity, dx, dy, scale_x, scale_y, rotate_deg) for a motion at progress p (0..1).

    Entering: p=0 is fully hidden, p=1 is in place. Exiting: p=0 in place, p=1 gone.
    """
    bh = max(40.0, box.height())
    if entering:
        e = _ease_out_cubic(p)
        if name == "fade":
            return _ease_in_out_sine(p), 0, 0, 1, 1, 0
        if name == "pop":
            s = 0.5 + 0.5 * _ease_out_back(p)
            return _clamp(p * 3.0), 0, 0, s, s, 0
        if name == "zoom_in":
            s = 1.0 + 0.45 * (1.0 - e)
            return _clamp(p * 1.6), 0, 0, s, s, 0
        if name == "soft":
            s = 1.0 + 0.08 * (1.0 - e)
            return _ease_in_out_sine(p), 0, (1.0 - e) * bh * 0.15, s, s, 0
        if name == "slide_up":
            return _clamp(p * 1.8), 0, (1.0 - e) * bh * 1.1, 1, 1, 0
        if name == "slide_down":
            return _clamp(p * 1.8), 0, -(1.0 - e) * bh * 1.1, 1, 1, 0
        if name == "slide_left":
            return _clamp(p * 1.8), (1.0 - e) * w * 0.22, 0, 1, 1, 0
        if name == "slide_right":
            return _clamp(p * 1.8), -(1.0 - e) * w * 0.22, 0, 1, 1, 0
        if name == "drop_bounce":
            return _clamp(p * 4.0), 0, -(1.0 - _ease_out_bounce(p)) * h * 0.22, 1, 1, 0
        if name == "spin":
            s = 0.3 + 0.7 * _ease_out_back(p)
            return _clamp(p * 2.5), 0, 0, s, s, -120.0 * (1.0 - e)
        if name == "stretch":
            return _clamp(p * 3.0), 0, 0, max(0.02, _ease_out_elastic(p)), 1, 0
        return 1, 0, 0, 1, 1, 0
    e = _ease_in_cubic(p)
    if name == "fade":
        return 1.0 - _ease_in_out_sine(p), 0, 0, 1, 1, 0
    if name == "pop_out":
        s = max(0.02, 1.0 - 0.7 * _ease_in_back(p))
        return 1.0 - e, 0, 0, s, s, 0
    if name == "zoom_out":
        s = 1.0 + 0.45 * e
        return 1.0 - _ease_in_out_sine(p), 0, 0, s, s, 0
    if name == "slide_up":
        return 1.0 - e, 0, -e * bh * 1.1, 1, 1, 0
    if name == "slide_down":
        return 1.0 - e, 0, e * bh * 1.1, 1, 1, 0
    if name == "slide_left":
        return 1.0 - e, -e * w * 0.22, 0, 1, 1, 0
    if name == "slide_right":
        return 1.0 - e, e * w * 0.22, 0, 1, 1, 0
    if name == "drop":
        return 1.0 - e, 0, e * h * 0.25, 1, 1, 12.0 * e
    if name == "spin_out":
        s = max(0.02, 1.0 - 0.7 * e)
        return 1.0 - e, 0, 0, s, s, 120.0 * e
    if name == "shrink":
        return 1.0 - e * 0.5, 0, 0, 1, max(0.02, 1.0 - e), 0
    return 1, 0, 0, 1, 1, 0


def _start_times(units: list[tuple[int, int]], span: float) -> list[float]:
    """Start time of each unit, spreading `span` seconds by unit length."""
    lengths = [max(1, b - a) for a, b in units]
    total = float(sum(lengths)) or 1.0
    out, acc = [], 0.0
    for n in lengths:
        out.append(acc / total * span)
        acc += n
    return out


class AnimatedCaption:
    """One caption (or hook) with its animation, painted at any local time."""

    POP_SEC = 0.18  # per-word pop length for word effects

    def __init__(self, text: str, style: CaptionStyle, canvas_w: int, canvas_h: int) -> None:
        self.text = (text or "").strip()
        self.style = style
        self.w, self.h = canvas_w, canvas_h
        self.kind = style.animation if style.animation in ANIMATIONS else "none"
        self.motion_in = getattr(style, "anim_in", "none") if getattr(style, "anim_in", "none") in IN_MOTIONS else "none"
        self.motion_out = getattr(style, "anim_out", "none") if getattr(style, "anim_out", "none") in OUT_MOTIONS else "none"
        self.speed = max(0.25, min(4.0, float(style.anim_speed or 1.0)))
        self.lay: CaptionLayout | None = layout_caption(self.text, style, canvas_w, canvas_h)
        self.box_rect = self.lay.box_rect if self.lay else QRectF()
        self._images: dict[str, tuple[QImage, QPointF]] = {}
        self._units: list[tuple[int, int]] = []
        self._unit_rects: list[list[QRectF]] = []
        if self.lay is not None and self.kind in ("typewriter", "word_pop", "karaoke"):
            self._units = split_syllables(self.text) if self.kind == "typewriter" else split_units(self.text)
            self._unit_rects = [text_range_rects(self.lay, a, b) for a, b in self._units]

    # ------------------------------------------------------------------ layers
    def _layer(self, name: str) -> tuple[QImage, QPointF]:
        """Cached tight image of one layer: full, bg, text or hl (highlight text)."""
        if name not in self._images:
            assert self.lay is not None
            margin = 24 + self.lay.extra_pad * 2 + abs(self.lay.sh_dx) + abs(self.lay.sh_dy)
            r = self.lay.box_rect.adjusted(-margin, -margin, margin, margin).intersected(QRectF(0, 0, self.w, self.h))
            r = r.toAlignedRect()
            img = QImage(r.width(), r.height(), QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            p.translate(-r.x(), -r.y())
            if name == "full":
                paint_caption(p, self.lay, self.style)
            elif name == "bg":
                paint_caption(p, self.lay, self.style, draw_text=False)
            elif name == "text":
                paint_caption(p, self.lay, self.style, draw_background=False)
            else:  # highlight text
                paint_caption(p, self.lay, self.style, draw_background=False, text_color=self.style.highlight_color)
            p.end()
            self._images[name] = (img, QPointF(r.x(), r.y()))
        return self._images[name]

    def _draw(self, painter: QPainter, name: str, clip: QPainterPath | None = None) -> None:
        img, at = self._layer(name)
        if clip is not None:
            painter.save()
            painter.setClipPath(clip, Qt.ClipOperation.IntersectClip)
            painter.drawImage(at, img)
            painter.restore()
        else:
            painter.drawImage(at, img)

    @staticmethod
    def _rects_path(rects: list[QRectF]) -> QPainterPath:
        path = QPainterPath()
        for r in rects:
            path.addRect(r)
        return path

    # ------------------------------------------------------------------ timing
    def _intro(self) -> float:
        return 0.35 / self.speed

    def _reveal_span(self, seg_dur: float) -> float:
        n = max(1, len(self._units))
        per = 0.07 if self.kind == "typewriter" else 0.32
        return min(max(0.1, seg_dur * 0.8), n * per / self.speed)

    def _active_unit(self, t: float, seg_dur: float) -> int:
        starts = _start_times(self._units, max(0.1, seg_dur))
        idx = 0
        for i, s0 in enumerate(starts):
            if t >= s0:
                idx = i
        return idx

    def _in_out_windows(self, seg_dur: float) -> tuple[float, float]:
        """Lengths of the entrance and exit motions, shortened for very short captions."""
        d_in = IN_SEC / self.speed if self.motion_in != "none" else 0.0
        d_out = OUT_SEC / self.speed if self.motion_out != "none" else 0.0
        if d_in + d_out > seg_dur * 0.8 and d_in + d_out > 0:
            k = seg_dur * 0.8 / (d_in + d_out)
            d_in, d_out = d_in * k, d_out * k
        return d_in, d_out

    def state_key(self, t: float, seg_dur: float, fps: float) -> tuple:
        """Equal keys mean identical pixels, so exported frames can be reused."""
        if self.lay is None:
            return ("empty",)
        d_in, d_out = self._in_out_windows(max(0.05, seg_dur))
        if (d_in and t < d_in) or (d_out and t > seg_dur - d_out):
            return ("f", round(t * fps))
        return self._effect_key(t, seg_dur, fps)

    def _effect_key(self, t: float, seg_dur: float, fps: float) -> tuple:
        frame = ("f", round(t * fps))
        k = self.kind
        if k == "none":
            return ("s",)
        if k in ("pop", "slide_up"):
            return frame if t < self._intro() else ("s",)
        if k == "fade":
            return frame if (t < self._intro() or t > seg_dur - 0.25 / self.speed) else ("s",)
        if k == "typewriter":
            n = len(self._units)
            return ("tw", min(n, int(_clamp(t / self._reveal_span(seg_dur)) * n + 1e-6)))
        if k == "word_pop":
            span = self._reveal_span(seg_dur)
            starts = _start_times(self._units, span)
            if any(s0 <= t < s0 + self.POP_SEC / self.speed for s0 in starts):
                return frame
            return ("wp", sum(1 for s0 in starts if t >= s0))
        if k == "karaoke":
            return ("k", self._active_unit(t, seg_dur))
        return frame

    # ------------------------------------------------------------------ painting
    def paint(self, painter: QPainter, t: float, seg_dur: float) -> None:
        """Paint the caption at local time t (seconds since it appeared)."""
        if self.lay is None:
            return
        t = max(0.0, t)
        seg_dur = max(0.05, seg_dur)
        d_in, d_out = self._in_out_windows(seg_dur)
        state = None
        if d_in and t < d_in:
            state = _motion_state(self.motion_in, _clamp(t / d_in), True, self.box_rect, self.w, self.h)
        elif d_out and t > seg_dur - d_out:
            state = _motion_state(self.motion_out, _clamp((t - (seg_dur - d_out)) / d_out), False, self.box_rect, self.w, self.h)
        if state is None:
            self._paint_effect(painter, t, seg_dur)
            return
        opacity, dx, dy, sx, sy, rot = state
        if opacity <= 0.003:
            return
        c = self.box_rect.center()
        painter.save()
        painter.setOpacity(painter.opacity() * _clamp(opacity))
        tr = QTransform().translate(c.x() + dx, c.y() + dy).rotate(rot).scale(sx, sy).translate(-c.x(), -c.y())
        painter.setTransform(tr, True)
        self._paint_effect(painter, t, seg_dur)
        painter.restore()

    def _paint_effect(self, painter: QPainter, t: float, seg_dur: float) -> None:
        k = self.kind
        center = self.box_rect.center()

        if k == "none":
            self._draw(painter, "full")
            return

        if k in ("fade", "slide_up", "pop"):
            d = self._intro()
            p = _clamp(t / d)
            painter.save()
            if k == "fade":
                painter.setOpacity(painter.opacity() * _clamp(min(p, (seg_dur - t) / (0.25 / self.speed))))
            elif k == "slide_up":
                painter.setOpacity(painter.opacity() * p)
                painter.translate(0.0, (1.0 - _ease_out_cubic(p)) * max(40.0, self.box_rect.height() * 0.9))
            else:  # pop
                painter.setOpacity(painter.opacity() * _clamp(p * 2.5))
                sc = 0.55 + 0.45 * _ease_out_back(p)
                painter.setTransform(
                    QTransform().translate(center.x(), center.y()).scale(sc, sc).translate(-center.x(), -center.y()),
                    True,
                )
            self._draw(painter, "full")
            painter.restore()
            return

        if k == "typewriter":
            self._draw(painter, "bg")
            n = len(self._units)
            shown = min(n, int(_clamp(t / self._reveal_span(seg_dur)) * n + 1e-6))
            if shown >= n:
                self._draw(painter, "text")
            elif shown > 0:
                rects = [r for rs in self._unit_rects[:shown] for r in rs]
                self._draw(painter, "text", self._rects_path(rects))
            return

        if k == "word_pop":
            self._draw(painter, "bg")
            span = self._reveal_span(seg_dur)
            starts = _start_times(self._units, span)
            pop = self.POP_SEC / self.speed
            if t >= starts[-1] + pop if starts else True:
                self._draw(painter, "text")
                return
            for s0, rects in zip(starts, self._unit_rects):
                if t < s0 or not rects:
                    continue
                u = _clamp((t - s0) / pop)
                clip = self._rects_path(rects)
                c = clip.boundingRect().center()
                sc = 0.45 + 0.55 * _ease_out_back(u)
                painter.save()
                painter.setOpacity(painter.opacity() * _clamp(u * 2.0))
                painter.setTransform(QTransform().translate(c.x(), c.y()).scale(sc, sc).translate(-c.x(), -c.y()), True)
                self._draw(painter, "text", clip)
                painter.restore()
            return

        if k == "karaoke":
            self._draw(painter, "bg")
            if not self._units:
                self._draw(painter, "text")
                return
            i = self._active_unit(t, seg_dur)
            active = self._rects_path(self._unit_rects[i])
            outside = QPainterPath()
            outside.addRect(QRectF(0, 0, self.w, self.h))
            self._draw(painter, "text", outside.subtracted(active))
            c = active.boundingRect().center()
            painter.save()
            painter.setTransform(QTransform().translate(c.x(), c.y()).scale(1.08, 1.08).translate(-c.x(), -c.y()), True)
            self._draw(painter, "hl", active)
            painter.restore()
            return

        self._draw(painter, "full")


def segment_window(seg: CaptionSegment, total_dur: float) -> tuple[float, float]:
    """Visible [start, end] of a segment on the output timeline."""
    end = total_dur if seg.is_full_duration() else seg.end_sec
    return seg.start_sec, max(seg.start_sec, end)


class AnimatedTrack:
    """All animated captions of one export, rendered frame by frame as raw BGRA."""

    def __init__(self, layers: list[tuple[CaptionSegment, CaptionStyle]], w: int, h: int, total_dur: float, fps: float) -> None:
        self.w, self.h, self.fps = w, h, fps
        self.items: list[tuple[float, float, AnimatedCaption]] = []
        for seg, st in layers:
            if not seg.text.strip():
                continue
            s0, e0 = segment_window(seg, total_dur)
            self.items.append((s0, e0, AnimatedCaption(seg.text, st, w, h)))
        self._last_key: tuple | None = None
        self._last_bytes: bytes = b""
        self._blank = bytes(w * h * 4)

    def __bool__(self) -> bool:
        return bool(self.items)

    def frame_bytes(self, t: float) -> bytes:
        visible = [(i, t - s0, e0 - s0, a) for i, (s0, e0, a) in enumerate(self.items) if s0 <= t <= e0]
        if not visible:
            return self._blank
        key = tuple((i, a.state_key(lt, dur, self.fps)) for i, lt, dur, a in visible)
        if key == self._last_key:
            return self._last_bytes
        img = QImage(self.w, self.h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        for _i, lt, dur, a in visible:
            a.paint(p, lt, dur)
        p.end()
        self._last_key = key
        self._last_bytes = bytes(img.constBits())
        return self._last_bytes


def with_animation(style: CaptionStyle, kind: str) -> CaptionStyle:
    """Copy of a style with another animation (helper for tests and presets)."""
    return replace(style, animation=kind)
