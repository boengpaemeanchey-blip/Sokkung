"""Khmer Voice Cloning tab powered by OpenBMB/VoxCPM2 with Mic recording & profiles."""

from __future__ import annotations

import math
import shutil
import tempfile
import uuid
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtMultimedia import (
    QAudioInput,
    QAudioOutput,
    QMediaCaptureSession,
    QMediaDevices,
    QMediaFormat,
    QMediaPlayer,
    QMediaRecorder,
)
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme import build_dark_palette
from app.voice_cloner import (
    VOICE_STYLE_PRESETS,
    GpuProbeWorker,
    VoiceCloneWorker,
    VoiceJobItem,
    VoxCpmInstallWorker,
    get_voice_sample_path,
    gpu_needs_repair,
    is_voxcpm_installed,
    resolve_voice_style_prompt,
)
from app.voice_profiles import (
    VoiceProfile,
    convert_to_clean_wav,
    delete_voice_profile,
    list_voice_profiles,
    save_voice_profile,
)


class _MotionWaveWidget(QWidget):
    """Animated equalizer bars reflecting the active voice style's energy."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(58, 38)
        self._accent = QColor("#38bdf8")
        self._energy = 0.5
        self._boosted = False
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def set_style(self, accent_hex: str, energy: float) -> None:
        self._accent = QColor(accent_hex)
        self._energy = max(0.2, min(1.0, float(energy)))
        self.update()

    def set_boost(self, boosted: bool) -> None:
        self._boosted = boosted

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        speed = 0.28 if self._boosted else (0.09 + self._energy * 0.12)
        self._phase = (self._phase + speed) % (math.tau * 4)
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bars = 9
        w = self.width()
        h = self.height()
        gap = 3.0
        bar_w = (w - gap * (bars - 1)) / bars
        amp_scale = 1.0 if self._boosted else (0.45 + 0.55 * self._energy)
        for i in range(bars):
            val = 0.25 + 0.75 * abs(math.sin(self._phase + i * 0.68))
            bh = max(5.0, (h - 6.0) * val * amp_scale)
            bx = i * (bar_w + gap)
            by = (h - bh) / 2.0
            col = QColor(self._accent)
            col.setAlpha(155 + int(90 * val))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(bx, by, bar_w, bh), bar_w / 2.0, bar_w / 2.0)
        p.end()


class _AnimatedStyleStage(QFrame):
    """Clipped slide stage animating smooth horizontal slide + fade transitions."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(84)
        self.setStyleSheet("QFrame { background: transparent; border: none; }")
        self._index = 0
        self._lang = "km"
        self._anim_group: QParallelAnimationGroup | None = None

        self._active_card = QFrame(self)
        self._active_card.setObjectName("ActiveStyleCard")
        cl = QHBoxLayout(self._active_card)
        cl.setContentsMargins(12, 8, 12, 8)
        cl.setSpacing(10)

        self.lbl_icon = QLabel("🎙️")
        self.lbl_icon.setFixedSize(44, 44)
        self.lbl_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(self.lbl_icon)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        self.lbl_title = QLabel()
        self.lbl_title.setStyleSheet("font-size: 14px; color: #ffffff; background: transparent; border: none;")
        self.lbl_desc = QLabel()
        self.lbl_desc.setWordWrap(True)
        self.lbl_desc.setStyleSheet("font-size: 11px; color: #cbd5e1; background: transparent; border: none;")
        text_col.addWidget(self.lbl_title)
        text_col.addWidget(self.lbl_desc)
        cl.addLayout(text_col, 1)

        self.wave = _MotionWaveWidget()
        cl.addWidget(self.wave)

        self._ghost = QLabel(self)
        self._ghost.hide()
        self._ghost.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._apply_preset(0)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._active_card.setGeometry(0, 0, self.width(), self.height())
        if self._ghost.isVisible():
            self._ghost.resize(self.width(), self.height())

    def _apply_preset(self, idx: int) -> None:
        preset = VOICE_STYLE_PRESETS[idx]
        accent = str(preset.get("accent", "#38bdf8"))
        c = QColor(accent)
        bg_rgba = f"rgba({c.red()}, {c.green()}, {c.blue()}, 42)"
        icon_bg = f"rgba({c.red()}, {c.green()}, {c.blue()}, 55)"
        self._active_card.setStyleSheet(
            f"QFrame#ActiveStyleCard {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, "
            f"stop:0 {bg_rgba}, stop:1 #111827); "
            f"border: 1.5px solid {accent}; border-radius: 10px; }}"
        )
        self.lbl_icon.setText(str(preset.get("icon", "🎙️")))
        self.lbl_icon.setStyleSheet(
            f"font-size: 20px; background: {icon_bg}; border: 1px solid {accent}; "
            f"border-radius: 10px; color: #ffffff;"
        )
        tkey = "label_km" if self._lang == "km" else "label_en"
        self.lbl_title.setText(str(preset.get(tkey, "")))
        self.lbl_desc.setText(str(preset.get("desc_km", "")))
        self.wave.set_style(accent, float(preset.get("energy", 0.5)))

    def set_language(self, lang: str) -> None:
        self._lang = lang
        self._apply_preset(self._index)

    def show_style(self, idx: int, animate: bool = True) -> None:
        if not (0 <= idx < len(VOICE_STYLE_PRESETS)):
            return
        old_idx = self._index
        self._index = idx
        w = max(120, self.width())
        h = self.height()

        if not animate or old_idx == idx or w <= 0 or not self.isVisible():
            self._apply_preset(idx)
            self._active_card.setGeometry(0, 0, w, h)
            return

        if self._anim_group is not None:
            self._anim_group.stop()
            self._ghost.hide()
            self._active_card.setGraphicsEffect(None)
            self._ghost.setGraphicsEffect(None)

        snap = self._active_card.grab()
        self._ghost.setPixmap(snap)
        self._ghost.setGeometry(0, 0, w, h)
        self._ghost.show()
        self._ghost.raise_()
        self._active_card.raise_()

        self._apply_preset(idx)
        direction = 1 if idx > old_idx else -1
        shift = min(w, 160)

        eff_out = QGraphicsOpacityEffect(self._ghost)
        eff_in = QGraphicsOpacityEffect(self._active_card)
        self._ghost.setGraphicsEffect(eff_out)
        self._active_card.setGraphicsEffect(eff_in)

        a_out_pos = QPropertyAnimation(self._ghost, b"pos")
        a_out_pos.setDuration(260)
        a_out_pos.setStartValue(QPoint(0, 0))
        a_out_pos.setEndValue(QPoint(-direction * shift, 0))
        a_out_pos.setEasingCurve(QEasingCurve.Type.OutCubic)

        a_out_op = QPropertyAnimation(eff_out, b"opacity")
        a_out_op.setDuration(220)
        a_out_op.setStartValue(1.0)
        a_out_op.setEndValue(0.0)

        a_in_pos = QPropertyAnimation(self._active_card, b"pos")
        a_in_pos.setDuration(260)
        a_in_pos.setStartValue(QPoint(direction * shift, 0))
        a_in_pos.setEndValue(QPoint(0, 0))
        a_in_pos.setEasingCurve(QEasingCurve.Type.OutCubic)

        a_in_op = QPropertyAnimation(eff_in, b"opacity")
        a_in_op.setDuration(260)
        a_in_op.setStartValue(0.0)
        a_in_op.setEndValue(1.0)
        a_in_op.setEasingCurve(QEasingCurve.Type.OutCubic)

        grp = QParallelAnimationGroup(self)
        for anim in (a_out_pos, a_out_op, a_in_pos, a_in_op):
            grp.addAnimation(anim)

        def _cleanup() -> None:
            self._ghost.hide()
            self._ghost.setGraphicsEffect(None)
            self._active_card.setGraphicsEffect(None)
            self._active_card.move(0, 0)

        grp.finished.connect(_cleanup)
        self._anim_group = grp
        grp.start()


class VoiceStyleCarousel(QWidget):
    """Interactive animated slide deck + quick pill chips for choosing voice roles."""

    style_selected = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._current_idx = 0
        self._lang = "km"
        self._chip_btns: list[QPushButton] = []
        self._dot_btns: list[QPushButton] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(6)

        # Animated Spotlight Slide Row
        stage_row = QHBoxLayout()
        stage_row.setSpacing(6)
        self.btn_prev = QPushButton("◀")
        self.btn_prev.setObjectName("PresetBtn")
        self.btn_prev.setFixedSize(30, 68)
        self.btn_prev.clicked.connect(lambda: self._step(-1))

        self.stage = _AnimatedStyleStage()

        self.btn_next = QPushButton("▶")
        self.btn_next.setObjectName("PresetBtn")
        self.btn_next.setFixedSize(30, 68)
        self.btn_next.clicked.connect(lambda: self._step(1))

        stage_row.addWidget(self.btn_prev)
        stage_row.addWidget(self.stage, 1)
        stage_row.addWidget(self.btn_next)
        lay.addLayout(stage_row)

        # Slide Dots Indicator
        dots_row = QHBoxLayout()
        dots_row.setSpacing(5)
        dots_row.addStretch()
        for i in range(len(VOICE_STYLE_PRESETS)):
            d = QPushButton()
            d.setCursor(Qt.CursorShape.PointingHandCursor)
            d.clicked.connect(lambda _=False, idx=i: self.set_index(idx, animate=True, emit=True))
            self._dot_btns.append(d)
            dots_row.addWidget(d)
        dots_row.addStretch()
        lay.addLayout(dots_row)

        # 3x3 Quick-Tap Colorful Pill Grid
        grid = QGridLayout()
        grid.setSpacing(5)
        for i, preset in enumerate(VOICE_STYLE_PRESETS):
            btn = QPushButton(f"{preset['icon']} {preset['short_km']}")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, idx=i: self.set_index(idx, animate=True, emit=True))
            self._chip_btns.append(btn)
            grid.addWidget(btn, i // 3, i % 3)
        lay.addLayout(grid)

        self._refresh_indicators()

    def _step(self, delta: int) -> None:
        n = len(VOICE_STYLE_PRESETS)
        nxt = (self._current_idx + delta) % n
        self.set_index(nxt, animate=True, emit=True)

    def set_language(self, lang: str) -> None:
        self._lang = lang
        key = "short_km" if lang == "km" else "short_en"
        for i, preset in enumerate(VOICE_STYLE_PRESETS):
            self._chip_btns[i].setText(f"{preset['icon']} {preset[key]}")
        self.stage.set_language(lang)

    def set_boost(self, boosted: bool) -> None:
        self.stage.wave.set_boost(boosted)

    def set_index(self, idx: int, animate: bool = True, emit: bool = False) -> None:
        if not (0 <= idx < len(VOICE_STYLE_PRESETS)):
            return
        self._current_idx = idx
        self.stage.show_style(idx, animate=animate)
        self._refresh_indicators()
        if emit:
            self.style_selected.emit(idx)

    def _refresh_indicators(self) -> None:
        for i, preset in enumerate(VOICE_STYLE_PRESETS):
            accent = str(preset.get("accent", "#38bdf8"))
            is_cur = i == self._current_idx
            dot = self._dot_btns[i]
            if is_cur:
                dot.setFixedSize(20, 7)
                dot.setStyleSheet(f"background: {accent}; border: none; border-radius: 3px; padding: 0px;")
            else:
                dot.setFixedSize(7, 7)
                dot.setStyleSheet("background: #334155; border: none; border-radius: 3px; padding: 0px;")

            chip = self._chip_btns[i]
            if is_cur:
                c = QColor(accent)
                tint = f"rgba({c.red()}, {c.green()}, {c.blue()}, 75)"
                chip.setStyleSheet(
                    f"QPushButton {{ background-color: {tint}; border: 2px solid {accent}; "
                    f"border-radius: 8px; color: #ffffff; font-size: 13px; padding: 6px 8px; }}"
                )
            else:
                chip.setStyleSheet(
                    "QPushButton { background-color: #1e263b; border: 1px solid #364363; "
                    "border-radius: 8px; color: #f1f5f9; font-size: 13px; padding: 6px 8px; }"
                    f"QPushButton:hover {{ border-color: {accent}; background-color: #28334f; color: #ffffff; }}"
                )


class _SectionCard(QFrame):
    """Colored-stripe section card matching MainWindow style."""

    def __init__(self, title: str, accent_name: str, title_color: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName(accent_name)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 12)
        outer.setSpacing(8)

        self.title_label = QLabel(title)
        self.title_label.setStyleSheet(
            f"color: {title_color}; font-size: 14px; padding: 2px 0px 5px 0px; "
            f"border-bottom: 1px solid #263046; background: transparent;"
        )
        outer.addWidget(self.title_label)

        self.body = QWidget()
        self.body.setStyleSheet("background: transparent;")
        outer.addWidget(self.body)


class VoiceCloneTab(QWidget):
    """Tab widget for recording/importing speaker voices and generating Khmer cloned speech."""

    request_caption_text = Signal()
    request_batch_clone = Signal(dict)  # passes voice config dict to MainWindow
    voiceover_selected = Signal(str, int)  # wav_path, voiceover_vol_pct

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._lang = "km"
        self._gender = "male"
        self._playing_sample = False
        self._profiles: list[VoiceProfile] = []
        self._ref_wav_path: str = ""
        self._generated_wav_path: str = ""
        self._is_recording: bool = False
        self._rec_seconds: int = 0

        self._install_worker: VoxCpmInstallWorker | None = None
        self._gpu_probe: GpuProbeWorker | None = None
        self._clone_worker: VoiceCloneWorker | None = None

        # Audio playback for reference, preview samples & generated clips
        self._player = QMediaPlayer(self)
        self._audio_out = QAudioOutput(self)
        self._audio_out.setVolume(1.0)
        self._player.setAudioOutput(self._audio_out)
        self._player.playbackStateChanged.connect(self._on_player_state_changed)

        # Microphone capture setup
        self._capture = QMediaCaptureSession(self)
        self._mic_input: QAudioInput | None = None
        self._recorder = QMediaRecorder(self)
        self._capture.setRecorder(self._recorder)
        self._recorder.recorderStateChanged.connect(self._on_recorder_state)
        self._rec_timer = QTimer(self)
        self._rec_timer.setInterval(1000)
        self._rec_timer.timeout.connect(self._on_rec_tick)

        self._build_ui()
        self._refresh_mics()
        self._refresh_profiles()
        self.refresh_engine_status()

    def set_language(self, lang: str) -> None:
        self._lang = lang
        if hasattr(self, "cmb_voice_style"):
            key = "label_km" if lang == "km" else "label_en"
            for i, preset in enumerate(VOICE_STYLE_PRESETS):
                if i < self.cmb_voice_style.count():
                    self.cmb_voice_style.setItemText(i, f"{preset['icon']} {preset[key]}")
        if hasattr(self, "style_carousel"):
            self.style_carousel.set_language(lang)
        if hasattr(self, "lbl_voice_style"):
            self.lbl_voice_style.setText("Style សម្លេង:" if lang == "km" else "Voice Style:")
        if hasattr(self, "lbl_gender"):
            self.lbl_gender.setText("ភេទសម្លេង:" if lang == "km" else "Voice Gender:")
            self.btn_gender_male.setText("👨 សម្លេងប្រុស" if lang == "km" else "👨 Male")
            self.btn_gender_female.setText("👩 សម្លេងស្រី" if lang == "km" else "👩 Female")
            if not self._playing_sample:
                self.btn_preview_style.setText("▶ ស្ដាប់គំរូ Style" if lang == "km" else "▶ Preview Sample")

    def set_caption_text(self, text: str) -> None:
        if text.strip():
            self.txt_tts.setPlainText(text.strip())

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.viewport().setObjectName("ScrollViewport")

        content = QWidget()
        content.setObjectName("ScrollContent")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(12)

        # 1. Engine Status Card
        card_eng = _SectionCard("ស្ថានភាពម៉ាស៊ីន AI (OpenBMB / VoxCPM2)", "SectionBlue", "#38bdf8")
        elay = QVBoxLayout(card_eng.body)
        elay.setContentsMargins(0, 0, 0, 0)
        elay.setSpacing(6)

        self.lbl_engine_status = QLabel("កំពុងពិនិត្យ VoxCPM2...")
        self.lbl_engine_status.setWordWrap(True)
        elay.addWidget(self.lbl_engine_status)

        eng_btns = QHBoxLayout()
        self.btn_install_ai = QPushButton("ដំឡើង VoxCPM2 AI")
        self.btn_install_ai.setObjectName("InfoBtn")
        self.btn_install_ai.clicked.connect(lambda: self._install_voxcpm(False))
        self.btn_recheck_ai = QPushButton("ពិនិត្យម្ដងទៀត")
        self.btn_recheck_ai.setObjectName("PresetBtn")
        self.btn_recheck_ai.clicked.connect(self.refresh_engine_status)
        self.btn_repair_gpu = QPushButton("🛠 ជួសជុល GPU")
        self.btn_repair_gpu.setObjectName("TealSoftBtn")
        self.btn_repair_gpu.setToolTip(
            "ដំឡើង PyTorch ឡើងវិញ តាមជំនាន់ GPU របស់កុំព្យូទ័រនេះ (ឧ. RTX 50 ត្រូវការ CUDA 13)។ "
            "Model សំឡេងដែលបានទាញយករួច មិនបាត់ទេ។"
        )
        self.btn_repair_gpu.clicked.connect(self._repair_gpu)
        self.btn_repair_gpu.setVisible(False)
        eng_btns.addWidget(self.btn_install_ai)
        eng_btns.addWidget(self.btn_repair_gpu)
        eng_btns.addWidget(self.btn_recheck_ai)
        elay.addLayout(eng_btns)
        lay.addWidget(card_eng)

        # 2. Personal Voice Profile & Mic Recording Card
        card_ref = _SectionCard("សម្លេងគំរូរបស់បង (Voice Profile & Mic)", "SectionPurple", "#c084fc")
        rlay = QVBoxLayout(card_ref.body)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.setSpacing(8)

        prof_row = QHBoxLayout()
        self.cmb_profiles = QComboBox()
        self.cmb_profiles.view().setPalette(build_dark_palette())
        self.cmb_profiles.currentIndexChanged.connect(self._on_profile_selected)
        self.btn_del_profile = QPushButton("លុប")
        self.btn_del_profile.setObjectName("DangerSoftBtn")
        self.btn_del_profile.setFixedWidth(56)
        self.btn_del_profile.clicked.connect(self._delete_selected_profile)
        prof_row.addWidget(self.cmb_profiles, 1)
        prof_row.addWidget(self.btn_del_profile)
        rlay.addLayout(prof_row)

        # Mic selector + Record button
        mic_row = QHBoxLayout()
        self.cmb_mics = QComboBox()
        self.cmb_mics.view().setPalette(build_dark_palette())
        self.btn_record = QPushButton("ថតសម្លេង")
        self.btn_record.setObjectName("DangerBtn")
        self.btn_record.clicked.connect(self._toggle_record_mic)
        self.lbl_rec_time = QLabel("00:00")
        self.lbl_rec_time.setFixedWidth(44)
        self.lbl_rec_time.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mic_row.addWidget(self.cmb_mics, 1)
        mic_row.addWidget(self.btn_record)
        mic_row.addWidget(self.lbl_rec_time)
        rlay.addLayout(mic_row)

        ref_btns = QHBoxLayout()
        self.btn_pick_ref = QPushButton("រើស File សម្លេង/វីដេអូ")
        self.btn_pick_ref.setObjectName("PresetBtn")
        self.btn_pick_ref.clicked.connect(self._browse_ref_audio)
        self.btn_play_ref = QPushButton("ស្ដាប់សម្លេងគំរូ")
        self.btn_play_ref.setObjectName("TealSoftBtn")
        self.btn_play_ref.clicked.connect(lambda: self._play_wav(self._ref_wav_path))
        self.btn_save_profile = QPushButton("រក្សាទុកសម្លេង")
        self.btn_save_profile.setObjectName("SuccessBtn")
        self.btn_save_profile.clicked.connect(self._save_current_profile)
        ref_btns.addWidget(self.btn_pick_ref)
        ref_btns.addWidget(self.btn_play_ref)
        ref_btns.addWidget(self.btn_save_profile)
        rlay.addLayout(ref_btns)

        self.lbl_ref_file = QLabel("មិនទាន់មានសម្លេងគំរូ (ថត Mic ឬរើស File 5–15 វិនាទី)")
        self.lbl_ref_file.setObjectName("MutedLabel")
        self.lbl_ref_file.setWordWrap(True)
        rlay.addWidget(self.lbl_ref_file)

        self.txt_prompt_text = QLineEdit()
        self.txt_prompt_text.setPlaceholderText("អត្ថបទដែលបងនិយាយក្នុងសម្លេងគំរូ (ទុកទទេសម្រាប់ Zero-Shot Clone)")
        rlay.addWidget(self.txt_prompt_text)
        lay.addWidget(card_ref)

        # 3. Khmer Text-to-Speech Generation Card
        card_gen = _SectionCard("សរសេរអត្ថបទខ្មែរដើម្បី Clone សម្លេង", "SectionPink", "#f472b6")
        glay = QVBoxLayout(card_gen.body)
        glay.setContentsMargins(0, 0, 0, 0)
        glay.setSpacing(8)

        mode_row = QHBoxLayout()
        self.radio_clone = QRadioButton("Clone សម្លេងបង")
        self.radio_design = QRadioButton("បង្កើតសម្លេងថ្មី (Design)")
        self.radio_clone.setChecked(True)
        self.radio_clone.toggled.connect(self._on_voice_style_changed)
        mode_row.addWidget(self.radio_clone)
        mode_row.addWidget(self.radio_design)
        glay.addLayout(mode_row)

        # Gender Selector (Male / Female) + Instant Sample Preview
        gender_row = QHBoxLayout()
        gender_row.setSpacing(6)
        self.lbl_gender = QLabel("ភេទសម្លេង:")
        self.btn_gender_male = QPushButton("👨 សម្លេងប្រុស")
        self.btn_gender_female = QPushButton("👩 សម្លេងស្រី")
        for b in (self.btn_gender_male, self.btn_gender_female):
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_gender_male.setChecked(True)
        self.btn_gender_male.clicked.connect(lambda: self._set_gender("male"))
        self.btn_gender_female.clicked.connect(lambda: self._set_gender("female"))

        self.btn_preview_style = QPushButton("▶ ស្ដាប់គំរូ Style")
        self.btn_preview_style.setObjectName("InfoBtn")
        self.btn_preview_style.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_preview_style.clicked.connect(self._toggle_play_style_sample)

        gender_row.addWidget(self.lbl_gender)
        gender_row.addWidget(self.btn_gender_male)
        gender_row.addWidget(self.btn_gender_female)
        gender_row.addStretch()
        gender_row.addWidget(self.btn_preview_style)
        glay.addLayout(gender_row)
        self._refresh_gender_buttons()

        # Speaking Style / Role Presets with Animated Carousel + Quick Dropdown
        style_row = QHBoxLayout()
        self.lbl_voice_style = QLabel("Style សម្លេង:")
        self.cmb_voice_style = QComboBox()
        self.cmb_voice_style.view().setPalette(build_dark_palette())
        for preset in VOICE_STYLE_PRESETS:
            self.cmb_voice_style.addItem(f"{preset['icon']} {preset['label_km']}", preset)
        self.cmb_voice_style.currentIndexChanged.connect(lambda _idx: self._on_voice_style_changed(from_preset=True))
        style_row.addWidget(self.lbl_voice_style)
        style_row.addWidget(self.cmb_voice_style, 1)
        glay.addLayout(style_row)

        self.style_carousel = VoiceStyleCarousel()
        self.style_carousel.style_selected.connect(self.cmb_voice_style.setCurrentIndex)
        glay.addWidget(self.style_carousel)

        self.txt_style_prompt = QLineEdit()
        self.txt_style_prompt.setPlaceholderText("ពណ៌នា Style សម្លេង (ទុកទទេ = សម្លេងដើមធម្មតា)")
        glay.addWidget(self.txt_style_prompt)

        txt_hdr = QHBoxLayout()
        txt_hdr.addWidget(QLabel("អត្ថបទដែលចង់ឱ្យនិយាយ (ខ្មែរ / English):"), 1)
        self.btn_copy_cap = QPushButton("ទាញពី Caption")
        self.btn_copy_cap.setObjectName("TealSoftBtn")
        self.btn_copy_cap.clicked.connect(self.request_caption_text.emit)
        txt_hdr.addWidget(self.btn_copy_cap)
        glay.addLayout(txt_hdr)

        self.txt_tts = QPlainTextEdit()
        self.txt_tts.setMinimumHeight(96)
        self.txt_tts.setMaximumHeight(140)
        self.txt_tts.setPlainText("សួស្ដីបងប្អូនទាំងអស់គ្នា នេះជាសម្លេងភាសាខ្មែរដែល Clone ដោយប្រើ VoxCPM 2")
        glay.addWidget(self.txt_tts)

        opt_form = QFormLayout()
        opt_form.setContentsMargins(0, 0, 0, 0)
        self.spin_cfg = QDoubleSpinBox()
        self.spin_cfg.setRange(1.0, 4.0)
        self.spin_cfg.setSingleStep(0.2)
        self.spin_cfg.setValue(2.0)
        opt_form.addRow("ភាពដូចសម្លេង (CFG):", self.spin_cfg)

        self.spin_steps = QSpinBox()
        self.spin_steps.setRange(5, 30)
        self.spin_steps.setValue(10)
        opt_form.addRow("គុណភាព Steps:", self.spin_steps)
        glay.addLayout(opt_form)

        gen_btns = QHBoxLayout()
        self.btn_generate = QPushButton("បង្កើតសម្លេងខ្មែរ")
        self.btn_generate.setObjectName("PrimaryBtn")
        self.btn_generate.setMinimumHeight(42)
        self.btn_generate.clicked.connect(self._generate_single_voice)

        self.btn_batch_clone = QPushButton("Clone គ្រប់វីដេអូក្នុង Batch")
        self.btn_batch_clone.setObjectName("PurpleBtn")
        self.btn_batch_clone.setMinimumHeight(42)
        self.btn_batch_clone.clicked.connect(self._emit_batch_clone)
        gen_btns.addWidget(self.btn_generate)
        gen_btns.addWidget(self.btn_batch_clone)
        glay.addLayout(gen_btns)

        self.lbl_gen_status = QLabel("រួចរាល់")
        self.lbl_gen_status.setObjectName("MutedLabel")
        self.lbl_gen_status.setWordWrap(True)
        glay.addWidget(self.lbl_gen_status)
        lay.addWidget(card_gen)

        # 4. Output Audio & Attach to Video Card
        card_out = _SectionCard("សម្លេងលទ្ធផល និងដាក់ចូលវីដេអូ", "SectionGreen", "#34d399")
        olay = QVBoxLayout(card_out.body)
        olay.setContentsMargins(0, 0, 0, 0)
        olay.setSpacing(8)

        play_row = QHBoxLayout()
        self.btn_play_gen = QPushButton("▶ ស្ដាប់សម្លេង Clone")
        self.btn_play_gen.setObjectName("InfoBtn")
        self.btn_play_gen.setEnabled(False)
        self.btn_play_gen.clicked.connect(lambda: self._play_wav(self._generated_wav_path))

        self.btn_stop_audio = QPushButton("⏹")
        self.btn_stop_audio.setObjectName("PresetBtn")
        self.btn_stop_audio.setFixedWidth(38)
        self.btn_stop_audio.clicked.connect(self._player.stop)

        self.btn_save_wav = QPushButton("រក្សាទុក .WAV")
        self.btn_save_wav.setObjectName("WarningBtn")
        self.btn_save_wav.setEnabled(False)
        self.btn_save_wav.clicked.connect(self._save_generated_wav)
        play_row.addWidget(self.btn_play_gen, 1)
        play_row.addWidget(self.btn_stop_audio)
        play_row.addWidget(self.btn_save_wav)
        olay.addLayout(play_row)

        vo_form = QFormLayout()
        vo_form.setContentsMargins(0, 0, 0, 0)
        self.spin_vo_vol = QSpinBox()
        self.spin_vo_vol.setRange(20, 200)
        self.spin_vo_vol.setValue(120)
        self.spin_vo_vol.setSuffix("%")
        vo_form.addRow("កម្រិតសំឡេង Voiceover:", self.spin_vo_vol)
        olay.addLayout(vo_form)

        self.btn_attach_video = QPushButton("ដាក់សម្លេងនេះចូលវីដេអូ (Set as Voiceover)")
        self.btn_attach_video.setObjectName("SuccessBtn")
        self.btn_attach_video.setMinimumHeight(40)
        self.btn_attach_video.setEnabled(False)
        self.btn_attach_video.clicked.connect(
            lambda: self.voiceover_selected.emit(self._generated_wav_path, self.spin_vo_vol.value())
        )
        olay.addWidget(self.btn_attach_video)
        lay.addWidget(card_out)

        lay.addStretch()
        sc.setWidget(content)
        outer.addWidget(sc)

    # ------------------------------------------------------------------ Engine Status & Install
    def refresh_engine_status(self) -> None:
        if is_voxcpm_installed():
            self.lbl_engine_status.setStyleSheet("color: #34d399;")
            self.lbl_engine_status.setText("VoxCPM2 AI Engine រួចរាល់ (អាច Clone សម្លេងខ្មែរបាន!) — កំពុងពិនិត្យ GPU...")
            self.btn_install_ai.setEnabled(False)
            self.btn_generate.setEnabled(True)
            self.btn_batch_clone.setEnabled(True)
            self._start_gpu_probe()
        else:
            self.lbl_engine_status.setStyleSheet("color: #fbbf24;")
            self.lbl_engine_status.setText("មិនទាន់បានដំឡើង VoxCPM2 AI Engine ទេ — សូមចុច 'ដំឡើង VoxCPM2 AI'")
            self.btn_install_ai.setEnabled(True)
            self.btn_generate.setEnabled(False)
            self.btn_batch_clone.setEnabled(False)

    def _start_gpu_probe(self) -> None:
        if self._gpu_probe and self._gpu_probe.isRunning():
            return
        self._gpu_probe = GpuProbeWorker(self)
        self._gpu_probe.probed.connect(self._on_gpu_probed)
        self._gpu_probe.start()

    def _on_gpu_probed(self, probe: dict, gpus: list) -> None:
        if self._install_worker and self._install_worker.isRunning():
            return
        if probe.get("ok"):
            self.lbl_engine_status.setStyleSheet("color: #34d399;")
            self.lbl_engine_status.setText(
                f"VoxCPM2 AI Engine រួចរាល់ — ដំណើរការលើ GPU: {probe.get('gpu', 'NVIDIA')} ✓"
            )
            self.btn_repair_gpu.setVisible(False)
        elif gpu_needs_repair(probe, gpus):
            gpu = probe.get("gpu") or (gpus[0].name if gpus else "NVIDIA GPU")
            cap = f" (sm_{probe['cap'].replace('.', '')})" if probe.get("cap") else ""
            self.lbl_engine_status.setStyleSheet("color: #fbbf24;")
            self.lbl_engine_status.setText(
                f"⚠ GPU {gpu}{cap} មិនត្រូវនឹង PyTorch ដែលបានដំឡើង (CUDA {probe.get('cuda') or 'CPU'}) "
                "ដូច្នេះ AI កំពុងប្រើ CPU (យឺតខ្លាំង)។ ចុច '🛠 ជួសជុល GPU' ដើម្បីដំឡើង PyTorch ដែលត្រូវនឹង GPU នេះ "
                "(ទាញយកប្រហែល 2-3 GB)។"
            )
            self.btn_repair_gpu.setVisible(True)
        else:
            self.lbl_engine_status.setStyleSheet("color: #34d399;")
            self.lbl_engine_status.setText("VoxCPM2 AI Engine រួចរាល់ — ដំណើរការលើ CPU (គ្មាន GPU NVIDIA)")
            self.btn_repair_gpu.setVisible(False)

    def _repair_gpu(self) -> None:
        if self._install_worker and self._install_worker.isRunning():
            return
        self._install_voxcpm(repair=True)

    def _install_voxcpm(self, repair: bool = False) -> None:
        if self._install_worker and self._install_worker.isRunning():
            return
        self.btn_install_ai.setEnabled(False)
        self.btn_repair_gpu.setEnabled(False)
        self.lbl_engine_status.setStyleSheet("color: #38bdf8;")
        self.lbl_engine_status.setText(
            "កំពុងដំឡើង PyTorch ដែលត្រូវនឹង GPU នេះ..." if repair else "កំពុងដំឡើង PyTorch CUDA និង VoxCPM2..."
        )
        self._install_worker = VoxCpmInstallWorker(self, repair=repair)
        self._install_worker.log_line.connect(lambda msg: self.lbl_engine_status.setText(msg[-110:]))
        self._install_worker.finished_install.connect(self._on_install_done)
        self._install_worker.start()

    def _on_install_done(self, ok: bool, msg: str) -> None:
        self.btn_repair_gpu.setEnabled(True)
        self.refresh_engine_status()
        if ok:
            QMessageBox.information(self, "VoxCPM2 AI", msg)
        else:
            QMessageBox.warning(self, "VoxCPM2 Install Error", msg)

    # ------------------------------------------------------------------ Mic Recording & Profiles
    def _refresh_mics(self) -> None:
        self.cmb_mics.clear()
        for dev in QMediaDevices.audioInputs():
            self.cmb_mics.addItem(dev.description(), dev)
        if self.cmb_mics.count() == 0:
            self.cmb_mics.addItem("(No microphone detected)", None)

    def _refresh_profiles(self) -> None:
        self._profiles = list_voice_profiles()
        self.cmb_profiles.blockSignals(True)
        self.cmb_profiles.clear()
        self.cmb_profiles.addItem("-- រើសសម្លេងដែលបានរក្សាទុក --", None)
        for p in self._profiles:
            self.cmb_profiles.addItem(p.name, p)
        self.cmb_profiles.blockSignals(False)

    def _on_profile_selected(self, idx: int) -> None:
        prof = self.cmb_profiles.itemData(idx)
        if isinstance(prof, VoiceProfile):
            self._ref_wav_path = prof.wav_path
            self.txt_prompt_text.setText(prof.transcript)
            self.lbl_ref_file.setText(f"សម្លេងគំរូ: {prof.name} ({Path(prof.wav_path).name})")

    def _delete_selected_profile(self) -> None:
        prof = self.cmb_profiles.currentData()
        if isinstance(prof, VoiceProfile):
            delete_voice_profile(prof)
            self._refresh_profiles()
            self._ref_wav_path = ""
            self.lbl_ref_file.setText("បានលុបសម្លេងគំរូ។")

    def _toggle_record_mic(self) -> None:
        if self._is_recording:
            self._recorder.stop()
            return

        dev = self.cmb_mics.currentData()
        if dev is None:
            QMessageBox.warning(self, "Microphone", "រកមិនឃើញ Microphone លើកុំព្យូទ័រទេ។")
            return

        self._mic_input = QAudioInput(dev, self)
        self._capture.setAudioInput(self._mic_input)

        fmt = QMediaFormat()
        fmt.setFileFormat(QMediaFormat.FileFormat.Wave)
        fmt.setAudioCodec(QMediaFormat.AudioCodec.Wave)
        self._recorder.setMediaFormat(fmt)

        tmp_rec = Path(tempfile.gettempdir()) / f"onc_mic_{uuid.uuid4().hex[:6]}.wav"
        self._pending_rec_path = str(tmp_rec)
        self._recorder.setOutputLocation(QUrl.fromLocalFile(self._pending_rec_path))
        self._recorder.record()

    def _on_recorder_state(self, state: QMediaRecorder.RecorderState) -> None:
        if state == QMediaRecorder.RecorderState.RecordingState:
            self._is_recording = True
            self._rec_seconds = 0
            self.lbl_rec_time.setText("00:00")
            self._rec_timer.start()
            self.btn_record.setText("⏹ ឈប់ថត")
        else:
            if self._is_recording:
                self._is_recording = False
                self._rec_timer.stop()
                self.btn_record.setText("ថតសម្លេង")
                rec_file = Path(getattr(self, "_pending_rec_path", ""))
                if rec_file.is_file() and rec_file.stat().st_size > 1000:
                    clean_wav = rec_file.with_name(f"clean_{rec_file.name}")
                    try:
                        convert_to_clean_wav(rec_file, clean_wav)
                        self._ref_wav_path = str(clean_wav)
                    except Exception:
                        self._ref_wav_path = str(rec_file)
                    self.lbl_ref_file.setText(f"ថតរួចរាល់ ({self._rec_seconds}s): {Path(self._ref_wav_path).name}")

    def _on_rec_tick(self) -> None:
        self._rec_seconds += 1
        m, s = divmod(self._rec_seconds, 60)
        self.lbl_rec_time.setText(f"{m:02d}:{s:02d}")

    def _browse_ref_audio(self) -> None:
        p, _ = QFileDialog.getOpenFileName(
            self,
            "Select Reference Voice / Video",
            "",
            "Audio/Video (*.wav *.mp3 *.m4a *.ogg *.mp4 *.mov);;All Files (*)",
        )
        if not p:
            return
        try:
            clean_wav = Path(tempfile.gettempdir()) / f"onc_ref_{uuid.uuid4().hex[:6]}.wav"
            convert_to_clean_wav(p, clean_wav)
            self._ref_wav_path = str(clean_wav)
            self.lbl_ref_file.setText(f"សម្លេងគំរូ: {Path(p).name}")
        except Exception as exc:
            QMessageBox.critical(self, "Audio Import Error", str(exc))

    def _save_current_profile(self) -> None:
        if not self._ref_wav_path or not Path(self._ref_wav_path).is_file():
            QMessageBox.information(self, "Voice Profile", "សូមថតសម្លេង ឬរើស File សម្លេងគំរូជាមុនសិន។")
            return
        name, ok = QInputDialog.getText(self, "Save Voice Profile", "ឈ្មោះសម្លេង (ឧ. សម្លេងបង Sokkong):")
        if not ok or not name.strip():
            return
        prof = save_voice_profile(name.strip(), self._ref_wav_path, self.txt_prompt_text.text().strip())
        self._refresh_profiles()
        idx = self.cmb_profiles.findText(prof.name)
        if idx >= 0:
            self.cmb_profiles.setCurrentIndex(idx)

    def _play_wav(self, wav_path: str) -> None:
        if not wav_path or not Path(wav_path).is_file():
            return
        self._playing_sample = False
        self._player.stop()
        self._player.setSource(QUrl.fromLocalFile(wav_path))
        self._player.play()

    def _on_player_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        if hasattr(self, "btn_preview_style"):
            if playing and self._playing_sample:
                self.btn_preview_style.setText("⏹ ឈប់ស្ដាប់")
                self.style_carousel.set_boost(True)
            else:
                self.btn_preview_style.setText("▶ ស្ដាប់គំរូ Style" if self._lang == "km" else "▶ Preview Sample")
                if not playing:
                    self._playing_sample = False
                    if not (self._clone_worker and self._clone_worker.isRunning()):
                        self.style_carousel.set_boost(False)

    def _toggle_play_style_sample(self) -> None:
        if self._playing_sample and self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.stop()
            return
        preset = self.cmb_voice_style.currentData()
        if not isinstance(preset, dict):
            return
        sample = get_voice_sample_path(str(preset.get("id", "default")), self._gender)
        if sample is None:
            QMessageBox.information(
                self,
                "Voice Preview",
                "រកមិនឃើញឯកសារសម្លេងគំរូសម្រាប់ Style នេះទេ។",
            )
            return
        self._player.stop()
        self._playing_sample = True
        self._player.setSource(QUrl.fromLocalFile(str(sample)))
        self._player.play()

    def _refresh_gender_buttons(self) -> None:
        is_m = self._gender == "male"
        self.btn_gender_male.setChecked(is_m)
        self.btn_gender_female.setChecked(not is_m)
        self.btn_gender_male.setStyleSheet(
            "QPushButton { background-color: rgba(56, 189, 248, 68); border: 1.5px solid #38bdf8; "
            "border-radius: 7px; color: #ffffff; font-size: 12px; padding: 5px 10px; }"
            if is_m
            else "QPushButton { background-color: #1b2234; border: 1px solid #313d5a; "
            "border-radius: 7px; color: #cbd5e1; font-size: 12px; padding: 5px 10px; }"
        )
        self.btn_gender_female.setStyleSheet(
            "QPushButton { background-color: rgba(236, 72, 153, 68); border: 1.5px solid #ec4899; "
            "border-radius: 7px; color: #ffffff; font-size: 12px; padding: 5px 10px; }"
            if not is_m
            else "QPushButton { background-color: #1b2234; border: 1px solid #313d5a; "
            "border-radius: 7px; color: #cbd5e1; font-size: 12px; padding: 5px 10px; }"
        )

    def _set_gender(self, gender: str) -> None:
        self._gender = "female" if gender == "female" else "male"
        self._refresh_gender_buttons()
        self._on_voice_style_changed(from_preset=False)
        if self._playing_sample and self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.stop()
            self._toggle_play_style_sample()

    # ------------------------------------------------------------------ Generation
    def _on_voice_style_changed(self, from_preset: bool = False) -> None:
        idx = self.cmb_voice_style.currentIndex()
        if hasattr(self, "style_carousel"):
            self.style_carousel.set_index(idx, animate=True, emit=False)
        preset = self.cmb_voice_style.currentData()
        if not isinstance(preset, dict):
            return
        if from_preset:
            pid = str(preset.get("id", ""))
            if pid == "male_host":
                self._gender = "male"
                self._refresh_gender_buttons()
            elif pid == "female_host":
                self._gender = "female"
                self._refresh_gender_buttons()
        is_clone = self.radio_clone.isChecked()
        prompt = resolve_voice_style_prompt(preset, is_clone=is_clone, gender=self._gender)
        self.txt_style_prompt.setText(prompt)
        self.spin_cfg.setValue(float(preset.get("cfg", 2.0)))
        self.spin_steps.setValue(int(preset.get("steps", 10)))

    def current_voice_config(self) -> dict:
        use_clone = self.radio_clone.isChecked()
        ref = self._ref_wav_path if (use_clone and self._ref_wav_path) else ""
        ptxt = self.txt_prompt_text.text().strip() if use_clone else ""
        style_p = self.txt_style_prompt.text().strip()
        if style_p:
            # Controllable cloning / voice design steers delivery via style_prompt
            prompt_wav = ""
            ptxt = ""
        else:
            prompt_wav = ref if (ref and ptxt) else ""
        return {
            "reference_wav_path": ref,
            "prompt_wav_path": prompt_wav,
            "prompt_text": ptxt,
            "style_prompt": style_p,
            "cfg_value": self.spin_cfg.value(),
            "inference_timesteps": self.spin_steps.value(),
            "vo_volume_pct": self.spin_vo_vol.value(),
            # Voice Design only: a cloned voice keeps the gender of the recording
            "expected_gender": "" if use_clone else self._gender,
        }

    def _generate_single_voice(self) -> None:
        if self._clone_worker and self._clone_worker.isRunning():
            return
        text = self.txt_tts.toPlainText().strip()
        if not text:
            QMessageBox.information(self, "VoxCPM2", "សូមសរសេរអត្ថបទដែលចង់ Clone ជាមុនសិន។")
            return
        cfg = self.current_voice_config()
        if self.radio_clone.isChecked() and not cfg["reference_wav_path"]:
            QMessageBox.information(self, "VoxCPM2", "សូមថតសម្លេង ឬរើសសម្លេងគំរូរបស់បងជាមុនសិន!")
            return

        out_wav = str(Path(tempfile.gettempdir()) / f"onc_cloned_{uuid.uuid4().hex[:8]}.wav")
        job = VoiceJobItem(
            text=text,
            output_wav=out_wav,
            reference_wav_path=cfg["reference_wav_path"],
            prompt_wav_path=cfg["prompt_wav_path"],
            prompt_text=cfg["prompt_text"],
            style_prompt=cfg["style_prompt"],
            cfg_value=cfg["cfg_value"],
            inference_timesteps=cfg["inference_timesteps"],
            expected_gender=cfg.get("expected_gender", ""),
        )

        self.btn_generate.setEnabled(False)
        self.btn_batch_clone.setEnabled(False)
        self.style_carousel.set_boost(True)
        self.lbl_gen_status.setStyleSheet("color: #38bdf8;")
        self.lbl_gen_status.setText("កំពុងដំណើរការ VoxCPM2 (លើកដំបូងអាចចំណាយពេល Download Model)...")

        self._clone_worker = VoiceCloneWorker([job], parent=self)
        self._clone_worker.status_update.connect(self.lbl_gen_status.setText)
        self._clone_worker.finished_clone.connect(self._on_single_clone_done)
        self._clone_worker.start()

    def _on_single_clone_done(self, ok: bool, payload: object) -> None:
        self.btn_generate.setEnabled(True)
        self.btn_batch_clone.setEnabled(True)
        self.style_carousel.set_boost(False)
        if not ok:
            self.lbl_gen_status.setStyleSheet("color: #f87171;")
            self.lbl_gen_status.setText(f"បរាជ័យ: {payload}")
            return

        results = payload if isinstance(payload, list) else []
        if results:
            self._generated_wav_path = results[0].get("output_wav", "")
            self.btn_play_gen.setEnabled(True)
            self.btn_save_wav.setEnabled(True)
            self.btn_attach_video.setEnabled(True)
            self.lbl_gen_status.setStyleSheet("color: #34d399;")
            self.lbl_gen_status.setText("Clone សម្លេងខ្មែររួចរាល់! ចុច 'ស្ដាប់' ឬ 'ដាក់សម្លេងនេះចូលវីដេអូ'។")

    def _emit_batch_clone(self) -> None:
        cfg = self.current_voice_config()
        if self.radio_clone.isChecked() and not cfg["reference_wav_path"]:
            QMessageBox.information(self, "VoxCPM2", "សូមថតសម្លេង ឬរើសសម្លេងគំរូរបស់បងជាមុនសិន!")
            return
        self.request_batch_clone.emit(cfg)

    def _save_generated_wav(self) -> None:
        if not self._generated_wav_path or not Path(self._generated_wav_path).is_file():
            return
        p, _ = QFileDialog.getSaveFileName(self, "Save Cloned Voice", "cloned_khmer.wav", "WAV Audio (*.wav)")
        if p:
            shutil.copy2(self._generated_wav_path, p)

    def shutdown(self) -> None:
        self._player.stop()
        if self._is_recording:
            self._recorder.stop()
        if self._install_worker and self._install_worker.isRunning():
            self._install_worker.wait(2000)
        if self._clone_worker and self._clone_worker.isRunning():
            self._clone_worker.request_cancel()
            self._clone_worker.wait(2000)
