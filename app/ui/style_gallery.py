"""Subtitle style gallery: visual preset thumbnails, a thumbnail strip and a quick style bar.

Thumbnails are drawn by the same caption renderer as the preview and the
export (Qt QTextLayout + HarfBuzz), so Khmer looks right in the gallery too.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.caption_renderer import layout_caption, paint_caption
from app.models import CaptionStyle, preset_values

SAMPLE_TEXT = "សួស្ដី បងប្អូន"

# (gradient spec, Khmer label, English label). "" = one solid colour.
TEXT_GRADIENTS: list[tuple[str, str, str]] = [
    ("", "គ្មាន (ពណ៌តែមួយ)", "None (solid colour)"),
    ("#A7F3D0,#34D399,#22D3EE", "Mint", "Mint"),
    ("#FDE047,#FB923C,#F43F5E", "Sunset", "Sunset"),
    ("#F43F5E,#F59E0B,#22C55E,#3B82F6,#A855F7", "ឥន្ទធនូ (Rainbow)", "Rainbow"),
    ("#FEF08A,#F59E0B", "មាស (Gold)", "Gold"),
    ("#93C5FD,#A78BFA,#F472B6", "Candy", "Candy"),
    ("#67E8F9,#3B82F6", "សមុទ្រ (Ocean)", "Ocean"),
]

# Quick colour swatches: (solid colour, gradient spec or "").
SWATCHES: list[tuple[str, str]] = [
    ("#FFFFFF", ""),
    ("#FFE135", ""),
    ("#34D399", "#A7F3D0,#34D399,#22D3EE"),
    ("#60A5FA", ""),
    ("#F43F5E", "#F43F5E,#F59E0B,#22C55E,#3B82F6,#A855F7"),
    ("#FF3B30", ""),
    ("#FF4FA3", ""),
    ("#39FF14", ""),
]

# Quick text effects: the outline / shadow / glow values each one sets.
EFFECTS: dict[str, dict] = {
    "outline": {"outline_enabled": True, "outline_width": 6, "outline_color": "#000000",
                "shadow_enabled": False, "glow_enabled": False},
    "plain": {"outline_enabled": False, "shadow_enabled": False, "glow_enabled": False},
    "glow": {"outline_enabled": False, "shadow_enabled": False, "glow_enabled": True},
    "shadow": {"outline_enabled": False, "shadow_enabled": True, "shadow_color": "#000000",
               "shadow_opacity": 230, "shadow_offset_x": 4, "shadow_offset_y": 5, "glow_enabled": False},
}

_SIZE_KEYS = ("outline_width", "shadow_offset_x", "shadow_offset_y", "bg_padding_x", "bg_padding_y", "bg_radius")


def thumbnail_style(
    base: CaptionStyle, values: dict, w: int, h: int, text: str, fill: float = 0.24, fit_h: int | None = None
) -> CaptionStyle:
    """Copy of base + preset values, centred and sized so the text fills a w x h thumbnail."""
    vals = {k: v for k, v in values.items() if hasattr(base, k)}
    st = replace(base, **vals)
    st = replace(st, x_pct=50.0, y_pct=50.0, max_width_pct=94.0, align="center", line_spacing=1.0)
    if st.animation in ("karaoke", "word_pop") and st.emphasis == "none":
        # show the animated word colour as a static hint
        st = replace(st, emphasis="color", emphasis_target="last", emphasis_color=st.highlight_color)
    fit_h = fit_h or h
    sf = max(0.35, min(w, h) / 1080.0)
    k = (fit_h * fill) / max(1.0, st.font_size * sf)
    for _ in range(3):
        scaled = replace(
            st,
            font_size=max(6, int(round(st.font_size * k))),
            **{key: int(round(getattr(st, key) * k)) for key in _SIZE_KEYS},
        )
        lay = layout_caption(text, scaled, w, h)
        if lay is None:
            return scaled
        over = max(lay.box_rect.width() / (w * 0.92), lay.box_rect.height() / (h * 0.96) if fit_h == h else 0.0)
        if over <= 1.0:
            return scaled
        k /= over * 1.02
    return scaled


def render_style_thumbnail(
    base: CaptionStyle,
    values: dict,
    w: int,
    h: int,
    text: str = SAMPLE_TEXT,
    background: bool = True,
    dpr: float = 1.0,
    fill: float = 0.24,
    icon: bool = False,
) -> QImage:
    """Image of one style on a soft grey card (or transparent), at device pixel ratio dpr.

    icon=True sizes the letters to the image and lets the (tall) Khmer line box
    overflow, so a single letter fills a small button.
    """
    out_w, out_h = max(8, int(round(w * dpr))), max(8, int(round(h * dpr)))
    # tiny icons are drawn larger and scaled down, so paddings and outlines keep their proportions
    ss = max(1, -(-140 // min(out_w, out_h)))
    pw, ph = out_w * ss, out_h * ss
    img = QImage(pw, ph, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    card = QPainterPath()
    card.addRoundedRect(QRectF(0, 0, pw, ph), 8 * dpr * ss, 8 * dpr * ss)
    if background:
        grad = QLinearGradient(QPointF(0, 0), QPointF(pw, ph))
        grad.setColorAt(0.0, QColor("#a3a9b5"))
        grad.setColorAt(1.0, QColor("#5d6472"))
        p.fillPath(card, grad)
    p.setClipPath(card)
    lay_h = ph * 4 if icon else ph
    st = thumbnail_style(base, values, pw, lay_h, text, fill, fit_h=ph)
    lay = layout_caption(text, st, pw, lay_h)
    if lay is not None:
        if icon:
            p.translate(0.0, (ph - lay_h) / 2.0 - lay.font_px * 0.12)
        paint_caption(p, lay, st)
    p.end()
    if ss > 1:
        img = img.scaled(out_w, out_h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    img.setDevicePixelRatio(dpr)
    return img


def _label_for(name: str) -> str:
    return name


class StyleGallery(QWidget):
    """Grid (or single row) of clickable style thumbnails."""

    preset_chosen = Signal(str)

    def __init__(
        self,
        names: list[str],
        columns: int = 3,
        thumb: QSize = QSize(132, 74),
        show_labels: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.names = list(names)
        self.thumb = thumb
        self.show_labels = show_labels
        self.base = CaptionStyle()
        self.buttons: dict[str, QToolButton] = {}
        self._current: str | None = None
        self._rerender = QTimer(self)
        self._rerender.setSingleShot(True)
        self._rerender.setInterval(250)
        self._rerender.timeout.connect(self.render_all)

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(4 if show_labels else 6)
        for i, name in enumerate(self.names):
            b = QToolButton()
            b.setObjectName("StyleThumb")
            b.setCheckable(True)
            b.setIconSize(thumb)
            b.setToolTip(name)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            if show_labels:
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                fm = b.fontMetrics()
                b.setText(fm.elidedText(_label_for(name), Qt.TextElideMode.ElideRight, thumb.width()))
            else:
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            b.clicked.connect(lambda _=False, n=name: self._on_click(n))
            self.buttons[name] = b
            if columns <= 0:
                grid.addWidget(b, 0, i)
            else:
                grid.addWidget(b, i // columns, i % columns)
        self.setStyleSheet(
            "QToolButton#StyleThumb { background: transparent; border: 2px solid transparent; "
            "border-radius: 10px; padding: 2px; color: #aab3c5; font-size: 11px; }"
            "QToolButton#StyleThumb:hover { border-color: #4b5878; color: #e2e8f0; }"
            "QToolButton#StyleThumb:checked { border-color: #f97316; color: #ffffff; }"
        )
        self.render_all()

    def _on_click(self, name: str) -> None:
        self.set_current(name)
        self.preset_chosen.emit(name)

    def set_current(self, name: str | None) -> None:
        self._current = name
        for n, b in self.buttons.items():
            b.setChecked(n == name)

    def current(self) -> str | None:
        return self._current

    def set_font_family(self, family: str) -> None:
        """Thumbnails follow the caption font; re-render shortly after it changes."""
        if family and family != self.base.font_family:
            self.base = replace(self.base, font_family=family)
            self._rerender.start()

    def render_all(self) -> None:
        dpr = max(1.0, self.devicePixelRatioF())
        for name, b in self.buttons.items():
            img = render_style_thumbnail(
                self.base, preset_values(name), self.thumb.width(), self.thumb.height(), dpr=dpr,
                fill=0.24 if self.show_labels else 0.34,
            )
            b.setIcon(QIcon(QPixmap.fromImage(img)))


class StyleStrip(QScrollArea):
    """One scrollable row of small style thumbnails (shown under the video preview)."""

    preset_chosen = Signal(str)

    def __init__(self, names: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.gallery = StyleGallery(names, columns=0, thumb=QSize(92, 40), show_labels=False)
        self.gallery.preset_chosen.connect(self.preset_chosen)
        self.setWidget(self.gallery)
        self.setWidgetResizable(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedHeight(40 + 14 + self.horizontalScrollBar().sizeHint().height() + 4)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("QScrollArea { background: transparent; }")

    def wheelEvent(self, event) -> None:  # scroll sideways with the mouse wheel
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - event.angleDelta().y())
        event.accept()


def _swatch_css(solid: str, gradient: str) -> str:
    if gradient:
        cols = [c.strip() for c in gradient.split(",") if c.strip()]
        stops = ", ".join(f"stop:{i / max(1, len(cols) - 1):.2f} {c}" for i, c in enumerate(cols))
        return f"qlineargradient(x1:0, y1:0, x2:1, y2:1, {stops})"
    return solid


def _align_icon(kind: str, size: int = 22) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(QColor("#e2e8f0"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for i, frac in enumerate((1.0, 0.62, 0.85, 0.5)):
        y = 4 + i * 4.6
        lw = (size - 6) * frac
        if kind == "left":
            x0 = 3
        elif kind == "right":
            x0 = size - 3 - lw
        else:
            x0 = (size - lw) / 2
        p.drawLine(QPointF(x0, y), QPointF(x0 + lw, y))
    p.end()
    return QIcon(pm)


class QuickStyleBar(QFrame):
    """Compact one-click style controls: font variant, colours, effect, alignment, word highlight."""

    font_variant = Signal(bool, bool)  # bold, italic
    color_picked = Signal(str, str)  # solid colour, gradient spec ("" = solid)
    effect_picked = Signal(str)  # key of EFFECTS
    align_picked = Signal(str)  # left / center / right
    emphasis_picked = Signal(str)  # none / color / box

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("QuickStyleBar")
        self.setFixedWidth(160)
        self.setStyleSheet(
            "QFrame#QuickStyleBar { background: #151a2b; border: 1px solid #2a3350; border-radius: 12px; }"
            "QLabel#QuickLbl { color: #8b95ad; font-size: 11px; background: transparent; border: none; }"
            "QToolButton#QuickBtn { background: #1f2640; border: 1.5px solid #2f3a5c; border-radius: 7px; "
            "color: #e2e8f0; min-width: 28px; min-height: 28px; max-width: 28px; max-height: 28px; padding: 0px; }"
            "QToolButton#QuickBtn:hover { border-color: #64748b; }"
            "QToolButton#QuickBtn:checked { border-color: #34d399; background: #12302a; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(9, 8, 9, 9)
        lay.setSpacing(4)
        self.title = QLabel()
        self.title.setObjectName("QuickLbl")
        self.title.setStyleSheet("color: #fbbf24; font-size: 12px; font-weight: bold;")
        lay.addWidget(self.title)

        self.labels: dict[str, QLabel] = {}
        self.font_btns: dict[tuple[bool, bool], QToolButton] = {}
        self.effect_btns: dict[str, QToolButton] = {}
        self.align_btns: dict[str, QToolButton] = {}
        self.emph_btns: dict[str, QToolButton] = {}
        self.swatch_btns: list[QToolButton] = []

        # font variants
        row = self._section(lay, "font")
        for bold, italic in ((False, False), (False, True), (True, False), (True, True)):
            b = self._btn("Aa")
            f = QFont(b.font())
            f.setBold(bold)
            f.setItalic(italic)
            f.setPixelSize(13)
            b.setFont(f)
            b.clicked.connect(lambda _=False, bo=bold, it=italic: self.font_variant.emit(bo, it))
            row.addWidget(b, 0, len(self.font_btns))
            self.font_btns[(bold, italic)] = b

        # colours
        row = self._section(lay, "color")
        for i, (solid, grad) in enumerate(SWATCHES):
            b = QToolButton()
            b.setObjectName("Swatch")
            b.setFixedSize(26, 26)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(grad or solid)
            b.setStyleSheet(
                f"QToolButton#Swatch {{ background: {_swatch_css(solid, grad)}; border: 2px solid #2f3a5c; "
                f"border-radius: 13px; }} QToolButton#Swatch:hover {{ border-color: #e2e8f0; }}"
            )
            b.clicked.connect(lambda _=False, s=solid, g=grad: self.color_picked.emit(s, g))
            row.addWidget(b, i // 4, i % 4)
            self.swatch_btns.append(b)

        # effects (icons drawn with the caption renderer)
        row = self._section(lay, "effect")
        icon_base = replace(CaptionStyle(), text_color="#FFFFFF", bold=True, bg_enabled=False)
        for i, key in enumerate(EFFECTS):
            b = self._btn("")
            vals = dict(EFFECTS[key])
            if key == "outline":
                vals["outline_width"] = 9
            img = render_style_thumbnail(icon_base, vals, 26, 26, text="ក", background=False,
                                         dpr=max(1.0, self.devicePixelRatioF()), fill=0.62, icon=True)
            b.setIcon(QIcon(QPixmap.fromImage(img)))
            b.setIconSize(QSize(26, 26))
            b.clicked.connect(lambda _=False, k=key: self.effect_picked.emit(k))
            row.addWidget(b, 0, i)
            self.effect_btns[key] = b

        # alignment
        row = self._section(lay, "align")
        for i, key in enumerate(("left", "center", "right")):
            b = self._btn("")
            b.setIcon(_align_icon(key))
            b.setIconSize(QSize(20, 20))
            b.clicked.connect(lambda _=False, k=key: self.align_picked.emit(k))
            row.addWidget(b, 0, i)
            self.align_btns[key] = b

        # highlighted word
        row = self._section(lay, "emph")
        emph_base = replace(CaptionStyle(), text_color="#FFFFFF", bold=True, outline_enabled=True,
                            outline_width=5, shadow_enabled=False, emphasis_target="last")
        looks = {
            "none": {"emphasis": "none"},
            "color": {"emphasis": "color", "emphasis_color": "#39FF14"},
            "box": {"emphasis": "box", "emphasis_color": "#FFE135", "emphasis_text_color": "#000000",
                    "outline_enabled": False},
        }
        for i, (key, vals) in enumerate(looks.items()):
            b = self._btn("")
            img = render_style_thumbnail(emph_base, vals, 26, 26, text="ក ខ", background=False,
                                         dpr=max(1.0, self.devicePixelRatioF()), fill=0.42, icon=True)
            b.setIcon(QIcon(QPixmap.fromImage(img)))
            b.setIconSize(QSize(26, 26))
            b.clicked.connect(lambda _=False, k=key: self.emphasis_picked.emit(k))
            row.addWidget(b, 0, i)
            self.emph_btns[key] = b
        lay.addStretch(1)

    def _section(self, lay: QVBoxLayout, key: str) -> QGridLayout:
        lbl = QLabel()
        lbl.setObjectName("QuickLbl")
        self.labels[key] = lbl
        lay.addSpacing(2)
        lay.addWidget(lbl)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(5)
        grid.setVerticalSpacing(5)
        holder = QHBoxLayout()
        holder.setContentsMargins(0, 0, 0, 0)
        holder.addLayout(grid)
        holder.addStretch(1)
        lay.addLayout(holder)
        return grid

    def _btn(self, text: str) -> QToolButton:
        b = QToolButton()
        b.setObjectName("QuickBtn")
        b.setText(text)
        b.setCheckable(True)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        return b

    def set_texts(self, title: str, labels: dict[str, str], tips: dict[str, str]) -> None:
        self.title.setText(title)
        for k, lbl in self.labels.items():
            lbl.setText(labels.get(k, k))
        names = {
            (False, False): "regular", (False, True): "italic", (True, False): "bold", (True, True): "bold_italic",
        }
        for key, b in self.font_btns.items():
            b.setToolTip(tips.get(names[key], ""))
        for key, b in self.effect_btns.items():
            b.setToolTip(tips.get("fx_" + key, key))
        for key, b in self.align_btns.items():
            b.setToolTip(tips.get("align_" + key, key))
        for key, b in self.emph_btns.items():
            b.setToolTip(tips.get("emph_" + key, key))

    def sync(self, style: CaptionStyle) -> None:
        """Show which quick options match the caption's current style."""
        for key, b in self.font_btns.items():
            b.setChecked(key == (bool(style.bold), bool(style.italic)))
        if style.glow_enabled:
            fx = "glow"
        elif style.outline_enabled:
            fx = "outline"
        elif style.shadow_enabled:
            fx = "shadow"
        else:
            fx = "plain"
        for key, b in self.effect_btns.items():
            b.setChecked(key == fx)
        for key, b in self.align_btns.items():
            b.setChecked(key == style.align)
        for key, b in self.emph_btns.items():
            b.setChecked(key == (style.emphasis if style.emphasis in ("color", "box") else "none"))
