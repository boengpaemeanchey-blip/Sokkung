"""Hook banner editor: bold text boxes (usually at the top) shown on every video."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.caption_animation import ANIMATIONS, IN_MOTIONS, OUT_MOTIONS
from app.models import HOOK_PRESETS, CaptionSegment, new_hook_segment

_TEXT = {
    "km": {
        "title": "ផ្ទាំងអក្សរ Hook (ខាងលើវីដេអូ)",
        "hint": "Hook បង្ហាញលើគ្រប់វីដេអូទាំងអស់ ទាំង Caption រួម និង Caption តាមវីដេអូ។",
        "add": "+ បន្ថែម Hook",
        "delete": "- លុប Hook",
        "text": "អក្សរ Hook:",
        "start": "ចាប់ផ្ដើម (វិនាទី):",
        "end": "បញ្ចប់ (0 = ដល់ចប់):",
        "preset": "ម៉ូដ:",
        "size": "ទំហំអក្សរ:",
        "text_color": "ពណ៌អក្សរ:",
        "bg_color": "ពណ៌ផ្ទៃ:",
        "bg_on": "មានផ្ទៃខាងក្រោយ",
        "y": "ទីតាំងបញ្ឈរ (Y %):",
        "anim": "ចលនាពាក្យ:",
        "in": "ចូល:",
        "out": "ចេញ:",
        "top": "ខាងលើ",
        "middle": "កណ្ដាល",
        "empty": "មិនទាន់មាន Hook ទេ។ ចុច '+ បន្ថែម Hook' ដើម្បីបង្កើត។",
    },
    "en": {
        "title": "Hook Text Banner (Top of Video)",
        "hint": "Hooks appear on every video, in both shared and per-video caption modes.",
        "add": "+ Add Hook",
        "delete": "- Delete Hook",
        "text": "Hook text:",
        "start": "Start (sec):",
        "end": "End (0 = to the end):",
        "preset": "Style:",
        "size": "Font size:",
        "text_color": "Text color:",
        "bg_color": "Box color:",
        "bg_on": "Background box",
        "y": "Vertical position (Y %):",
        "anim": "Word effect:",
        "in": "In:",
        "out": "Out:",
        "top": "Top",
        "middle": "Middle",
        "empty": "No hooks yet. Click '+ Add Hook' to create one.",
    },
}


class HookPanel(QWidget):
    """Edits a list of hook CaptionSegments in place and reports every change."""

    hooks_changed = Signal()
    hook_selected = Signal(int)  # index in hooks, -1 when none

    def __init__(self, color_button_cls, parent=None) -> None:
        super().__init__(parent)
        self.hooks: list[CaptionSegment] = []
        self._idx = -1
        self._updating = False
        self._lang = "km"

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self.lbl_hint = QLabel()
        self.lbl_hint.setObjectName("MutedLabel")
        self.lbl_hint.setWordWrap(True)
        lay.addWidget(self.lbl_hint)

        btn_row = QHBoxLayout()
        self.btn_add = QPushButton()
        self.btn_add.setObjectName("InfoBtn")
        self.btn_del = QPushButton()
        self.btn_del.setObjectName("DangerSoftBtn")
        self.btn_add.clicked.connect(self.add_hook)
        self.btn_del.clicked.connect(self.delete_hook)
        btn_row.addWidget(self.btn_add)
        btn_row.addWidget(self.btn_del)
        lay.addLayout(btn_row)

        self.list_hooks = QListWidget()
        self.list_hooks.setMaximumHeight(72)
        self.list_hooks.currentRowChanged.connect(self._on_row_changed)
        lay.addWidget(self.list_hooks)

        self.editor = QWidget()
        ed = QVBoxLayout(self.editor)
        ed.setContentsMargins(0, 0, 0, 0)
        ed.setSpacing(6)

        self.lbl_text = QLabel()
        ed.addWidget(self.lbl_text)
        self.txt_hook = QPlainTextEdit()
        self.txt_hook.setFixedHeight(62)
        self.txt_hook.textChanged.connect(self._on_edited)
        ed.addWidget(self.txt_hook)

        time_row = QHBoxLayout()
        self.lbl_start = QLabel()
        self.spin_start = QDoubleSpinBox()
        self.spin_start.setRange(0.0, 36000.0)
        self.spin_start.setDecimals(1)
        self.spin_start.setSingleStep(0.5)
        self.lbl_end = QLabel()
        self.spin_end = QDoubleSpinBox()
        self.spin_end.setRange(0.0, 36000.0)
        self.spin_end.setDecimals(1)
        self.spin_end.setSingleStep(0.5)
        for w in (self.spin_start, self.spin_end):
            w.valueChanged.connect(self._on_edited)
        time_row.addWidget(self.lbl_start)
        time_row.addWidget(self.spin_start, 1)
        time_row.addWidget(self.lbl_end)
        time_row.addWidget(self.spin_end, 1)
        ed.addLayout(time_row)

        style_row = QHBoxLayout()
        self.lbl_preset = QLabel()
        self.cmb_preset = QComboBox()
        self.cmb_preset.addItems(list(HOOK_PRESETS.keys()))
        self.cmb_preset.currentTextChanged.connect(self._on_preset_changed)
        self.lbl_size = QLabel()
        self.spin_size = QSpinBox()
        self.spin_size.setRange(16, 220)
        self.spin_size.valueChanged.connect(self._on_edited)
        style_row.addWidget(self.lbl_preset)
        style_row.addWidget(self.cmb_preset, 1)
        style_row.addWidget(self.lbl_size)
        style_row.addWidget(self.spin_size)
        ed.addLayout(style_row)

        anim_row = QHBoxLayout()
        self.lbl_anim = QLabel()
        self.cmb_anim = QComboBox()
        for aid in ANIMATIONS:
            self.cmb_anim.addItem(ANIMATIONS[aid][0], aid)
        self.cmb_anim.currentIndexChanged.connect(self._on_edited)
        anim_row.addWidget(self.lbl_anim)
        anim_row.addWidget(self.cmb_anim, 1)
        ed.addLayout(anim_row)

        io_row = QHBoxLayout()
        self.lbl_in = QLabel()
        self.cmb_in = QComboBox()
        for aid in IN_MOTIONS:
            self.cmb_in.addItem(IN_MOTIONS[aid][0], aid)
        self.lbl_out = QLabel()
        self.cmb_out = QComboBox()
        for aid in OUT_MOTIONS:
            self.cmb_out.addItem(OUT_MOTIONS[aid][0], aid)
        self.cmb_in.currentIndexChanged.connect(self._on_edited)
        self.cmb_out.currentIndexChanged.connect(self._on_edited)
        io_row.addWidget(self.lbl_in)
        io_row.addWidget(self.cmb_in, 1)
        io_row.addWidget(self.lbl_out)
        io_row.addWidget(self.cmb_out, 1)
        ed.addLayout(io_row)

        color_row = QHBoxLayout()
        self.lbl_text_color = QLabel()
        self.btn_text_color = color_button_cls("#111111")
        self.lbl_bg_color = QLabel()
        self.btn_bg_color = color_button_cls("#FFE135")
        self.chk_bg = QCheckBox()
        self.btn_text_color.color_changed.connect(self._on_edited)
        self.btn_bg_color.color_changed.connect(self._on_edited)
        self.chk_bg.toggled.connect(self._on_edited)
        color_row.addWidget(self.lbl_text_color)
        color_row.addWidget(self.btn_text_color)
        color_row.addWidget(self.lbl_bg_color)
        color_row.addWidget(self.btn_bg_color)
        color_row.addWidget(self.chk_bg)
        ed.addLayout(color_row)

        pos_row = QHBoxLayout()
        self.lbl_y = QLabel()
        self.spin_y = QDoubleSpinBox()
        self.spin_y.setRange(3.0, 97.0)
        self.spin_y.setDecimals(1)
        self.spin_y.valueChanged.connect(self._on_edited)
        self.btn_top = QPushButton()
        self.btn_mid = QPushButton()
        self.btn_top.clicked.connect(lambda: self.spin_y.setValue(18.0))
        self.btn_mid.clicked.connect(lambda: self.spin_y.setValue(50.0))
        pos_row.addWidget(self.lbl_y)
        pos_row.addWidget(self.spin_y, 1)
        pos_row.addWidget(self.btn_top)
        pos_row.addWidget(self.btn_mid)
        ed.addLayout(pos_row)

        lay.addWidget(self.editor)
        self.set_language("km")
        self.set_hooks([])

    # ------------------------------------------------------------------ public API
    def t(self, key: str) -> str:
        return _TEXT.get(self._lang, _TEXT["km"]).get(key, key)

    def set_language(self, lang: str) -> None:
        self._lang = lang if lang in _TEXT else "km"
        self.lbl_hint.setText(self.t("hint"))
        self.btn_add.setText(self.t("add"))
        self.btn_del.setText(self.t("delete"))
        self.lbl_text.setText(self.t("text"))
        self.lbl_start.setText(self.t("start"))
        self.lbl_end.setText(self.t("end"))
        self.lbl_preset.setText(self.t("preset"))
        self.lbl_size.setText(self.t("size"))
        self.lbl_text_color.setText(self.t("text_color"))
        self.lbl_bg_color.setText(self.t("bg_color"))
        self.chk_bg.setText(self.t("bg_on"))
        self.lbl_y.setText(self.t("y"))
        self.lbl_anim.setText(self.t("anim"))
        for cmb, table in ((self.cmb_anim, ANIMATIONS), (self.cmb_in, IN_MOTIONS), (self.cmb_out, OUT_MOTIONS)):
            for i in range(cmb.count()):
                km, en = table[cmb.itemData(i)]
                cmb.setItemText(i, km if self._lang == "km" else en)
        self.lbl_in.setText(self.t("in"))
        self.lbl_out.setText(self.t("out"))
        self.btn_top.setText(self.t("top"))
        self.btn_mid.setText(self.t("middle"))
        self._refresh_list()

    def set_hooks(self, hooks: list[CaptionSegment]) -> None:
        """Edit this list in place (the caller keeps the same list object)."""
        self.hooks = hooks
        self._idx = 0 if hooks else -1
        self._refresh_list()
        self._load_editor()

    def current_index(self) -> int:
        return self._idx

    def select(self, idx: int) -> None:
        if 0 <= idx < len(self.hooks):
            self.list_hooks.setCurrentRow(idx)

    def set_position(self, idx: int, x_pct: float, y_pct: float) -> None:
        """Move a hook (called while dragging it on the preview)."""
        if not (0 <= idx < len(self.hooks)):
            return
        self.hooks[idx].x_pct = x_pct
        self.hooks[idx].y_pct = y_pct
        if idx != self._idx:
            self.select(idx)
        self._updating = True
        self.spin_y.setValue(y_pct)
        self._updating = False
        self._update_row_label(idx)
        self.hooks_changed.emit()

    def add_hook(self) -> None:
        used = [h.y_pct or 18.0 for h in self.hooks]
        y = next((c for c in (18.0, 28.0, 38.0, 48.0) if all(abs(c - u) >= 9.0 for u in used)), 18.0)
        self.hooks.append(new_hook_segment(y_pct=y))
        self._idx = len(self.hooks) - 1
        self._refresh_list()
        self._load_editor()
        self.hooks_changed.emit()
        self.hook_selected.emit(self._idx)
        self.txt_hook.setFocus()
        self.txt_hook.selectAll()

    def delete_hook(self) -> None:
        if not (0 <= self._idx < len(self.hooks)):
            return
        del self.hooks[self._idx]
        self._idx = min(self._idx, len(self.hooks) - 1)
        self._refresh_list()
        self._load_editor()
        self.hooks_changed.emit()
        self.hook_selected.emit(self._idx)

    # ------------------------------------------------------------------ internals
    def _row_label(self, i: int, h: CaptionSegment) -> str:
        end = "End" if h.is_full_duration() else f"{h.end_sec:.1f}s"
        first = h.text.replace("\n", " ")[:24] or "(empty)"
        return f"Hook {i + 1} [{h.start_sec:.1f}s->{end} | Y:{(h.y_pct or 18.0):.0f}%] {first}"

    def _update_row_label(self, i: int) -> None:
        item = self.list_hooks.item(i)
        if item is not None and 0 <= i < len(self.hooks):
            item.setText(self._row_label(i, self.hooks[i]))

    def _refresh_list(self) -> None:
        self._updating = True
        self.list_hooks.clear()
        for i, h in enumerate(self.hooks):
            self.list_hooks.addItem(self._row_label(i, h))
        if not self.hooks:
            self.list_hooks.addItem(self.t("empty"))
            self.list_hooks.setEnabled(False)
        else:
            self.list_hooks.setEnabled(True)
            self.list_hooks.setCurrentRow(max(0, self._idx))
        self.btn_del.setEnabled(bool(self.hooks))
        self.editor.setVisible(bool(self.hooks))
        self._updating = False

    def _load_editor(self) -> None:
        if not (0 <= self._idx < len(self.hooks)):
            return
        h = self.hooks[self._idx]
        ov = h.style_overrides
        self._updating = True
        self.txt_hook.setPlainText(h.text)
        self.spin_start.setValue(h.start_sec)
        self.spin_end.setValue(h.end_sec)
        preset = str(ov.get("hook_preset", "Yellow Box"))
        if preset in HOOK_PRESETS:
            self.cmb_preset.setCurrentText(preset)
        self.spin_size.setValue(int(ov.get("font_size", 64)))
        self.btn_text_color.set_color(str(ov.get("text_color", "#111111")))
        self.btn_bg_color.set_color(str(ov.get("bg_color", "#FFE135")))
        self.chk_bg.setChecked(bool(ov.get("bg_enabled", True)))
        self.spin_y.setValue(float(h.y_pct if h.y_pct is not None else 18.0))
        for cmb, key in ((self.cmb_anim, "animation"), (self.cmb_in, "anim_in"), (self.cmb_out, "anim_out")):
            ai = cmb.findData(str(ov.get(key, "none")))
            cmb.setCurrentIndex(ai if ai >= 0 else 0)
        self._updating = False

    def _on_row_changed(self, row: int) -> None:
        if self._updating or not (0 <= row < len(self.hooks)):
            return
        self._idx = row
        self._load_editor()
        self.hook_selected.emit(row)

    def _on_preset_changed(self, name: str) -> None:
        if self._updating or not (0 <= self._idx < len(self.hooks)) or name not in HOOK_PRESETS:
            return
        h = self.hooks[self._idx]
        size = h.style_overrides.get("font_size")
        keep = {k: h.style_overrides[k] for k in ("animation", "anim_in", "anim_out") if k in h.style_overrides}
        h.style_overrides = dict(HOOK_PRESETS[name], hook_preset=name, **keep)
        if size:
            h.style_overrides["font_size"] = size  # keep the size the user chose
        self._load_editor()
        self._update_row_label(self._idx)
        self.hooks_changed.emit()

    def _on_edited(self, *_args) -> None:
        if self._updating or not (0 <= self._idx < len(self.hooks)):
            return
        h = self.hooks[self._idx]
        h.text = self.txt_hook.toPlainText()
        h.start_sec = self.spin_start.value()
        h.end_sec = self.spin_end.value()
        h.y_pct = self.spin_y.value()
        if h.x_pct is None:
            h.x_pct = 50.0
        h.style_overrides["font_size"] = self.spin_size.value()
        h.style_overrides["text_color"] = self.btn_text_color.color()
        h.style_overrides["bg_color"] = self.btn_bg_color.color()
        h.style_overrides["bg_enabled"] = self.chk_bg.isChecked()
        h.style_overrides["animation"] = self.cmb_anim.currentData() or "none"
        h.style_overrides["anim_in"] = self.cmb_in.currentData() or "none"
        h.style_overrides["anim_out"] = self.cmb_out.currentData() or "none"
        self._update_row_label(self._idx)
        self.hooks_changed.emit()
        self.hook_selected.emit(self._idx)
