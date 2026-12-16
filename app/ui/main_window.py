"""Main Desktop Window for ONC Caption Studio."""

from __future__ import annotations

import copy
import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, QThread, QUrl, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFontDatabase,
    QIcon,
    QImage,
    QKeySequence,
    QPixmap,
    QShortcut,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoFrame, QVideoSink
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QProgressBar,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app import __version__, __author__, __version_label__
from app.batch_worker import BatchExportWorker
from app.ffmpeg_utils import detect_available_encoders, extract_frame_png, probe_video
from app.i18n import tr
from app.models import (
    COLOR_PRESETS,
    STYLE_PRESETS,
    VIDEO_EXTENSIONS,
    CaptionSegment,
    CaptionStyle,
    ExportSettings,
    ProjectTemplate,
    VideoEditSettings,
    VideoItem,
    compute_cropped_dimensions,
    compute_output_dimensions,
    format_time_mmss,
    next_caption_y,
    parse_srt_file,
    resolve_segment_style,
)
from app.settings_manager import AppSettings, load_app_settings, save_app_settings
from app.ui.preview_widget import VideoPreviewWidget
from app.ui.settings_dialog import SettingsDialog
from app.ui.theme import DARK_STYLESHEET, build_dark_palette
from app.ui.voice_tab import VoiceCloneTab
from app.updater import UpdateCheckWorker, UpdateInfo
from app.voice_cloner import VoiceCloneWorker, VoiceJobItem


class SectionCard(QFrame):
    """Clean dark card with a colored left accent bar and non-clipping header."""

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

    def setTitle(self, text: str) -> None:
        self.title_label.setText(text)


class FrameLoaderThread(QThread):
    """Loads a single preview frame in the background to keep UI responsive."""

    frame_ready = Signal(int, bytes, float)

    def __init__(self, request_id: int, video_path: str, time_sec: float, parent=None) -> None:
        super().__init__(parent)
        self.request_id = request_id
        self.video_path = video_path
        self.time_sec = time_sec

    def run(self) -> None:
        try:
            png_bytes = extract_frame_png(self.video_path, self.time_sec, max_dim=840)
            self.frame_ready.emit(self.request_id, png_bytes, self.time_sec)
        except Exception:
            self.frame_ready.emit(self.request_id, b"", self.time_sec)


class EncoderDetectThread(QThread):
    """Probes usable hardware encoders asynchronously on startup."""

    encoders_ready = Signal(list)

    def run(self) -> None:
        self.encoders_ready.emit(detect_available_encoders())


class ColorButton(QPushButton):
    """Clickable color swatch button opening a QColorDialog."""

    color_changed = Signal(str)

    def __init__(self, hex_color: str = "#FFFFFF", parent=None) -> None:
        super().__init__(parent)
        self._color = hex_color
        self.setFixedHeight(28)
        self.setMinimumWidth(68)
        self._update_style()
        self.clicked.connect(self._pick_color)

    def color(self) -> str:
        return self._color

    def set_color(self, hex_color: str) -> None:
        self._color = hex_color
        self._update_style()

    def _update_style(self) -> None:
        c = QColor(self._color)
        lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
        txt = "#111111" if lum > 145 else "#FFFFFF"
        self.setText(self._color.upper())
        self.setStyleSheet(
            f"background-color: {self._color}; color: {txt}; "
            f"border: 1px solid #4b5573; border-radius: 6px; font-weight: bold;"
        )

    def _pick_color(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._color), self)
        if chosen.isValid():
            self._color = chosen.name().upper()
            self._update_style()
            self.color_changed.emit(self._color)


class BatchPasteDialog(QDialog):
    """Dialog allowing user to paste multiple captions (1 line per video)."""

    def __init__(self, video_count: int, lang: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("បិទភ្ជាប់ Caption ច្រើន (1 ជួរ = 1 វីដេអូ)" if lang == "km" else "Paste Batch Captions (1 line = 1 video)")
        self.resize(520, 380)
        layout = QVBoxLayout(self)

        hint = QLabel(
            f"សរសេរ ឬ Paste Caption មួយជួរសម្រាប់វីដេអូនីមួយៗ (មានវីដេអូចំនួន {video_count}):"
            if lang == "km"
            else f"Enter or paste one line per video ({video_count} videos in queue):"
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("Caption វីដេអូទី ១\nCaption វីដេអូទី ២\nCaption វីដេអូទី ៣")
        layout.addWidget(self.editor)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def lines(self) -> list[str]:
        return [ln.strip() for ln in self.editor.toPlainText().splitlines() if ln.strip()]


class MainWindow(QMainWindow):
    """Primary desktop application window."""

    def __init__(self) -> None:
        super().__init__()
        self.app_settings: AppSettings = load_app_settings()
        self.lang = self.app_settings.language or "km"
        self.setAcceptDrops(True)
        self.resize(1380, 860)
        self.setMinimumSize(1120, 720)
        app_inst = QApplication.instance()
        if app_inst is not None:
            app_inst.setPalette(build_dark_palette())
        self.setStyleSheet(DARK_STYLESHEET)
        self._icon_path = self._app_root() / "assets" / "app_icon.ico"
        if self._icon_path.is_file():
            self.setWindowIcon(QIcon(str(self._icon_path)))

        # Core state
        self.videos: list[VideoItem] = []
        self.caption_mode: str = "shared"  # "shared" or "per_video"
        self.shared_segments: list[CaptionSegment] = [CaptionSegment()]
        self.style: CaptionStyle = CaptionStyle(font_family=self.app_settings.default_font or "AKbalthom Freedom Plus")
        self.edit: VideoEditSettings = VideoEditSettings()
        self.export: ExportSettings = ExportSettings(
            output_dir=self.app_settings.default_output_dir,
            encoder=self.app_settings.default_encoder or "auto",
        )

        self._selected_video_row: int = -1
        self._selected_segment_idx: int = 0
        self._updating_ui: bool = False
        self._frame_req_counter: int = 0
        self._frame_thread: FrameLoaderThread | None = None
        self._worker: BatchExportWorker | None = None
        self._batch_voice_worker: VoiceCloneWorker | None = None
        self._batch_total_count: int = 0
        self._batch_done_count: int = 0
        self._startup_update_worker: UpdateCheckWorker | None = None
        self._detected_encoders: list[str] = ["libx264"]

        self._scrub_timer = QTimer(self)
        self._scrub_timer.setSingleShot(True)
        self._scrub_timer.setInterval(120)
        self._scrub_timer.timeout.connect(self._load_frame_for_current_time)

        self._is_muted: bool = False
        self.media_player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.video_sink = QVideoSink(self)
        self.media_player.setAudioOutput(self.audio_output)
        self.media_player.setVideoSink(self.video_sink)
        self.video_sink.videoFrameChanged.connect(self._on_video_frame_arrived)
        self.media_player.positionChanged.connect(self._on_media_position_changed)
        self.media_player.playbackStateChanged.connect(self._on_playback_state_changed)
        self.media_player.mediaStatusChanged.connect(self._on_media_status_changed)

        self._build_ui()
        self._shortcut_space = QShortcut(QKeySequence(Qt.Key.Key_Space), self)
        self._shortcut_space.activated.connect(self._on_space_shortcut)
        self._load_local_fonts()
        self._populate_fonts(khmer_only=True)
        self._sync_ui_from_state()
        self._apply_translations()

        # Detect hardware encoders asynchronously
        self._enc_thread = EncoderDetectThread(self)
        self._enc_thread.encoders_ready.connect(self._on_encoders_detected)
        self._enc_thread.start()

        # Optional startup update check
        if self.app_settings.auto_check_updates:
            self._startup_update_worker = UpdateCheckWorker(__version__, parent=self)
            self._startup_update_worker.check_finished.connect(self._on_startup_update_checked)
            self._startup_update_worker.start()

    # ------------------------------------------------------------------ UI Setup
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(10)

        # Top Bar
        top_bar = QFrame()
        top_bar.setObjectName("TopBarCard")
        top_lay = QHBoxLayout(top_bar)
        top_lay.setContentsMargins(14, 9, 14, 9)
        top_lay.setSpacing(8)

        self.lbl_brand = QLabel("ONC Caption Studio")
        self.lbl_brand.setStyleSheet("font-size: 17px; font-weight: bold; color: #38bdf8;")
        top_lay.addWidget(self.lbl_brand)

        self.lbl_subbrand = QLabel(f"Batch Video Caption & Editor • {__version_label__}")
        self.lbl_subbrand.setStyleSheet(
            "color: #e2e8f0; background-color: #20283d; border: 1px solid #33415c; "
            "border-radius: 6px; font-size: 12px; padding: 3px 9px;"
        )
        top_lay.addWidget(self.lbl_subbrand)
        top_lay.addStretch()

        self.btn_settings = QPushButton()
        self.btn_settings.setObjectName("InfoBtn")
        self.btn_about = QPushButton()
        self.btn_about.setObjectName("PresetBtn")
        self.btn_save_tpl = QPushButton()
        self.btn_save_tpl.setObjectName("SuccessBtn")
        self.btn_load_tpl = QPushButton()
        self.btn_load_tpl.setObjectName("WarningBtn")
        self.btn_lang = QPushButton()
        self.btn_lang.setObjectName("PurpleBtn")
        self.btn_settings.clicked.connect(lambda: self._open_settings_dialog(0))
        self.btn_about.clicked.connect(lambda: self._open_settings_dialog(2))
        self.btn_save_tpl.clicked.connect(self._save_template)
        self.btn_load_tpl.clicked.connect(self._load_template)
        self.btn_lang.clicked.connect(self._toggle_language)
        top_lay.addWidget(self.btn_settings)
        top_lay.addWidget(self.btn_about)
        top_lay.addWidget(self.btn_save_tpl)
        top_lay.addWidget(self.btn_load_tpl)
        top_lay.addWidget(self.btn_lang)
        root.addWidget(top_bar)

        # Main 3-Column Splitter
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(6)
        root.addWidget(splitter, 1)

        # === LEFT PANEL: BATCH QUEUE ===
        left_card = QFrame()
        left_card.setObjectName("QueueCard")
        left_lay = QVBoxLayout(left_card)
        left_lay.setContentsMargins(10, 10, 10, 10)
        left_lay.setSpacing(8)

        self.lbl_queue_header = QLabel()
        self.lbl_queue_header.setObjectName("QueueTitle")
        left_lay.addWidget(self.lbl_queue_header)

        btn_row1 = QHBoxLayout()
        self.btn_add_videos = QPushButton()
        self.btn_add_videos.setObjectName("InfoBtn")
        self.btn_add_folder = QPushButton()
        self.btn_add_folder.setObjectName("PresetBtn")
        self.btn_add_videos.clicked.connect(self._add_videos_dialog)
        self.btn_add_folder.clicked.connect(self._add_folder_dialog)
        btn_row1.addWidget(self.btn_add_videos)
        btn_row1.addWidget(self.btn_add_folder)
        left_lay.addLayout(btn_row1)

        btn_row2 = QHBoxLayout()
        self.btn_remove_sel = QPushButton()
        self.btn_remove_sel.setObjectName("DangerSoftBtn")
        self.btn_clear_all = QPushButton()
        self.btn_clear_all.setObjectName("DangerSoftBtn")
        self.btn_remove_sel.clicked.connect(self._remove_selected_video)
        self.btn_clear_all.clicked.connect(self._clear_all_videos)
        btn_row2.addWidget(self.btn_remove_sel)
        btn_row2.addWidget(self.btn_clear_all)
        left_lay.addLayout(btn_row2)

        btn_row_sel = QHBoxLayout()
        self.btn_select_all = QPushButton()
        self.btn_select_all.setObjectName("TealSoftBtn")
        self.btn_unselect_all = QPushButton()
        self.btn_unselect_all.setObjectName("TealSoftBtn")
        self.btn_select_all.clicked.connect(lambda: self._set_all_selected(True))
        self.btn_unselect_all.clicked.connect(lambda: self._set_all_selected(False))
        btn_row_sel.addWidget(self.btn_select_all)
        btn_row_sel.addWidget(self.btn_unselect_all)
        left_lay.addLayout(btn_row_sel)

        self.tbl_queue = QTableWidget(0, 3)
        self.tbl_queue.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_queue.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tbl_queue.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_queue.verticalHeader().setVisible(False)
        self.tbl_queue.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_queue.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl_queue.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_queue.currentCellChanged.connect(self._on_queue_row_changed)
        self.tbl_queue.itemChanged.connect(self._on_queue_item_changed)
        left_lay.addWidget(self.tbl_queue, 1)

        self.lbl_queue_hint = QLabel()
        self.lbl_queue_hint.setObjectName("MutedLabel")
        self.lbl_queue_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_queue_hint.setWordWrap(True)
        left_lay.addWidget(self.lbl_queue_hint)

        batch_cap_row = QHBoxLayout()
        self.btn_paste_batch = QPushButton()
        self.btn_paste_batch.setObjectName("PurpleBtn")
        self.btn_import_srt = QPushButton()
        self.btn_import_srt.setObjectName("PurpleBtn")
        self.btn_paste_batch.clicked.connect(self._open_batch_paste_dialog)
        self.btn_import_srt.clicked.connect(self._import_srt_dialog)
        batch_cap_row.addWidget(self.btn_paste_batch)
        batch_cap_row.addWidget(self.btn_import_srt)
        left_lay.addLayout(batch_cap_row)

        splitter.addWidget(left_card)

        # === CENTER PANEL: LIVE PREVIEW ===
        center_card = QFrame()
        center_card.setObjectName("PreviewCard")
        center_lay = QVBoxLayout(center_card)
        center_lay.setContentsMargins(10, 10, 10, 10)
        center_lay.setSpacing(8)

        prev_top = QHBoxLayout()
        self.lbl_preview_header = QLabel()
        self.lbl_preview_header.setObjectName("PreviewTitle")
        self.lbl_video_info = QLabel("1080 × 1920")
        self.lbl_video_info.setStyleSheet(
            "color: #a5b4fc; background-color: #1f2440; border: 1px solid #3f4775; "
            "border-radius: 6px; padding: 2px 8px; font-size: 12px; font-weight: bold;"
        )
        prev_top.addWidget(self.lbl_preview_header)
        prev_top.addStretch()
        prev_top.addWidget(self.lbl_video_info)
        center_lay.addLayout(prev_top)

        self.preview_widget = VideoPreviewWidget()
        self.preview_widget.position_changed.connect(self._on_preview_dragged)
        self.preview_widget.layer_selected.connect(self._on_preview_layer_selected)
        self.preview_widget.edit_requested.connect(self._focus_caption_editor)
        center_lay.addWidget(self.preview_widget, 1)

        # Timeline Scrub & Playback Transport
        scrub_row = QHBoxLayout()
        scrub_row.setSpacing(6)
        self.btn_play_pause = QPushButton("▶")
        self.btn_play_pause.setObjectName("InfoBtn")
        self.btn_play_pause.setMinimumWidth(92)
        self.btn_play_pause.clicked.connect(self._toggle_play_pause)

        self.btn_stop_prev = QPushButton("⏹")
        self.btn_stop_prev.setObjectName("PresetBtn")
        self.btn_stop_prev.setFixedWidth(36)
        self.btn_stop_prev.clicked.connect(self._stop_preview_playback)

        self.btn_mute_prev = QPushButton("🔊")
        self.btn_mute_prev.setObjectName("PresetBtn")
        self.btn_mute_prev.setFixedWidth(38)
        self.btn_mute_prev.clicked.connect(self._toggle_preview_mute)

        self.lbl_time_cur = QLabel("00:00.0")
        self.slider_time = QSlider(Qt.Orientation.Horizontal)
        self.slider_time.setRange(0, 1000)
        self.slider_time.valueChanged.connect(self._on_scrub_changed)
        self.lbl_time_max = QLabel("00:00.0")

        scrub_row.addWidget(self.btn_play_pause)
        scrub_row.addWidget(self.btn_stop_prev)
        scrub_row.addWidget(self.btn_mute_prev)
        scrub_row.addWidget(self.lbl_time_cur)
        scrub_row.addWidget(self.slider_time, 1)
        scrub_row.addWidget(self.lbl_time_max)
        center_lay.addLayout(scrub_row)

        # Quick Position Snaps & Multi-Caption Quick Add
        snap_row = QHBoxLayout()
        for label, xp, yp in [
            ("Top", None, 15.0),
            ("Upper", None, 28.0),
            ("Center", 50.0, 50.0),
            ("Lower", None, 78.0),
            ("Bottom", None, 88.0),
            ("Center X", 50.0, None),
        ]:
            b = QPushButton(label)
            b.setObjectName("PresetBtn")
            b.clicked.connect(lambda _=False, x=xp, y=yp: self._quick_snap_pos(x, y))
            snap_row.addWidget(b)
        self.btn_preview_add_cap = QPushButton("+ ថែម Caption (2+)")
        self.btn_preview_add_cap.setObjectName("InfoBtn")
        self.btn_preview_add_cap.clicked.connect(self._quick_add_caption_from_preview)
        snap_row.addWidget(self.btn_preview_add_cap)
        center_lay.addLayout(snap_row)

        splitter.addWidget(center_card)

        # === RIGHT PANEL: TABS ===
        self.tabs = QTabWidget()
        self.tabs.setMinimumWidth(500)
        self.caption_scroll = self._build_caption_tab()
        self.voice_tab = VoiceCloneTab(self)
        self.voice_tab.request_caption_text.connect(self._send_caption_to_voice_tab)
        self.voice_tab.voiceover_selected.connect(self._on_voiceover_selected)
        self.voice_tab.request_batch_clone.connect(self._start_batch_voice_clone)
        self.tabs.addTab(self.caption_scroll, "Caption")
        self.tabs.addTab(self._build_video_tab(), "Video")
        self.tabs.addTab(self.voice_tab, "Voice")
        self.tabs.addTab(self._build_export_tab(), "Export")
        splitter.addWidget(self.tabs)

        splitter.setSizes([295, 555, 530])

        # Bottom Status Bar
        status_bar = QHBoxLayout()
        self.lbl_status = QLabel()
        self.lbl_status.setObjectName("MutedLabel")
        self.lbl_status.setStyleSheet("padding-left: 6px;")
        self.progress_batch = QProgressBar()
        self.progress_batch.setFixedWidth(260)
        self.progress_batch.setValue(0)
        status_bar.addWidget(self.lbl_status, 1)
        status_bar.addWidget(self.progress_batch)
        root.addLayout(status_bar)

    def _wrap_scroll(self, inner: QWidget) -> QScrollArea:
        inner.setObjectName("ScrollContent")
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.viewport().setObjectName("ScrollViewport")
        sc.setWidget(inner)
        return sc

    def _build_caption_tab(self) -> QWidget:
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(12)

        # Mode Group
        grp_mode = SectionCard("របៀបប្រើ Caption (Caption Mode)", "SectionPurple", "#c084fc")
        self.grp_mode = grp_mode
        mlay = QVBoxLayout(grp_mode.body)
        mlay.setContentsMargins(0, 0, 0, 0)
        mlay.setSpacing(6)
        self.lbl_cap_mode = QLabel()
        self.radio_shared = QRadioButton()
        self.radio_per_video = QRadioButton()
        self.radio_shared.setChecked(True)
        self.radio_shared.toggled.connect(self._on_caption_mode_toggled)
        mlay.addWidget(self.lbl_cap_mode)
        mlay.addWidget(self.radio_shared)
        mlay.addWidget(self.radio_per_video)

        helper_row = QHBoxLayout()
        self.btn_copy_shared_all = QPushButton()
        self.btn_copy_shared_all.setObjectName("TealSoftBtn")
        self.btn_fill_filename = QPushButton()
        self.btn_fill_filename.setObjectName("TealSoftBtn")
        self.btn_copy_shared_all.clicked.connect(self._copy_shared_to_all_videos)
        self.btn_fill_filename.clicked.connect(self._fill_captions_from_filenames)
        helper_row.addWidget(self.btn_copy_shared_all)
        helper_row.addWidget(self.btn_fill_filename)
        mlay.addLayout(helper_row)
        lay.addWidget(grp_mode)

        # Segments & Text Group
        grp_text = SectionCard("សរសេរអក្សរ Caption (Text & Timing)", "SectionPink", "#f472b6")
        self.grp_text = grp_text
        tlay = QVBoxLayout(grp_text.body)
        tlay.setContentsMargins(0, 0, 0, 0)
        tlay.setSpacing(6)

        seg_hdr = QHBoxLayout()
        self.lbl_segments = QLabel()
        self.btn_add_seg = QPushButton()
        self.btn_add_seg.setObjectName("InfoBtn")
        self.btn_del_seg = QPushButton()
        self.btn_del_seg.setObjectName("DangerSoftBtn")
        self.btn_add_seg.clicked.connect(self._add_segment)
        self.btn_del_seg.clicked.connect(self._delete_segment)
        seg_hdr.addWidget(self.lbl_segments, 1)
        seg_hdr.addWidget(self.btn_add_seg)
        seg_hdr.addWidget(self.btn_del_seg)
        tlay.addLayout(seg_hdr)

        self.list_segments = QListWidget()
        self.list_segments.setMaximumHeight(92)
        self.list_segments.currentRowChanged.connect(self._on_segment_selected)
        tlay.addWidget(self.list_segments)

        time_row = QHBoxLayout()
        self.lbl_start_sec = QLabel()
        self.spin_seg_start = QDoubleSpinBox()
        self.spin_seg_start.setRange(0.0, 36000.0)
        self.spin_seg_start.setDecimals(1)
        self.spin_seg_start.setSingleStep(0.5)
        self.spin_seg_start.valueChanged.connect(self._on_segment_edited)

        self.lbl_end_sec = QLabel()
        self.spin_seg_end = QDoubleSpinBox()
        self.spin_seg_end.setRange(0.0, 36000.0)
        self.spin_seg_end.setDecimals(1)
        self.spin_seg_end.setSingleStep(0.5)
        self.spin_seg_end.valueChanged.connect(self._on_segment_edited)

        time_row.addWidget(self.lbl_start_sec)
        time_row.addWidget(self.spin_seg_start)
        time_row.addWidget(self.lbl_end_sec)
        time_row.addWidget(self.spin_seg_end)
        tlay.addLayout(time_row)

        self.lbl_cap_text = QLabel()
        tlay.addWidget(self.lbl_cap_text)

        self.txt_caption = QPlainTextEdit()
        self.txt_caption.setMinimumHeight(92)
        self.txt_caption.setMaximumHeight(130)
        self.txt_caption.setPlaceholderText("សូមវាយបញ្ចូល Caption នៅទីនេះ...")
        self.txt_caption.setStyleSheet("border: 1.5px solid #4f5975; font-size: 14px;")
        self.txt_caption.textChanged.connect(self._on_segment_edited)
        tlay.addWidget(self.txt_caption)
        lay.addWidget(grp_text)

        # Quick Style Presets
        grp_presets = SectionCard("ម៉ូដអក្សររហ័ស (Style Presets)", "SectionAmber", "#fbbf24")
        self.grp_presets = grp_presets
        play = QGridLayout(grp_presets.body)
        play.setContentsMargins(0, 0, 0, 0)
        play.setSpacing(6)
        self.lbl_presets = QLabel()
        play.addWidget(self.lbl_presets, 0, 0, 1, 2)
        for idx, pname in enumerate(STYLE_PRESETS.keys()):
            btn = QPushButton(pname)
            btn.setObjectName("PresetBtn")
            btn.clicked.connect(lambda _=False, name=pname: self._apply_style_preset(name))
            play.addWidget(btn, 1 + (idx // 2), idx % 2)
        lay.addWidget(grp_presets)

        # Typography & Colors
        grp_style = SectionCard("ពុម្ពអក្សរ ពណ៌ និងទីតាំង (Font & Colors)", "SectionTeal", "#2dd4bf")
        self.grp_style = grp_style
        slay = QFormLayout(grp_style.body)
        slay.setContentsMargins(0, 0, 0, 0)
        slay.setSpacing(8)
        slay.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)

        font_box = QVBoxLayout()
        font_top = QHBoxLayout()
        self.cmb_font = QComboBox()
        self.cmb_font.setMaxVisibleItems(18)
        self.cmb_font.currentTextChanged.connect(self._on_style_changed)
        self.btn_add_font = QPushButton("+.ttf")
        self.btn_add_font.setFixedWidth(54)
        self.btn_add_font.setToolTip("Load custom .ttf / .otf font file")
        self.btn_add_font.clicked.connect(self._browse_custom_font)
        font_top.addWidget(self.cmb_font, 1)
        font_top.addWidget(self.btn_add_font)

        self.chk_khmer_only = QCheckBox()
        self.chk_khmer_only.setChecked(True)
        self.chk_khmer_only.toggled.connect(lambda checked: self._populate_fonts(khmer_only=checked))
        font_box.addLayout(font_top)
        font_box.addWidget(self.chk_khmer_only)
        self.lbl_font = QLabel()
        slay.addRow(self.lbl_font, font_box)

        size_row = QHBoxLayout()
        self.spin_font_size = QSpinBox()
        self.spin_font_size.setRange(14, 180)
        self.spin_font_size.valueChanged.connect(self._on_style_changed)
        self.chk_bold = QCheckBox()
        self.chk_italic = QCheckBox()
        self.chk_bold.toggled.connect(self._on_style_changed)
        self.chk_italic.toggled.connect(self._on_style_changed)
        size_row.addWidget(self.spin_font_size)
        size_row.addWidget(self.chk_bold)
        size_row.addWidget(self.chk_italic)
        self.lbl_font_size = QLabel()
        slay.addRow(self.lbl_font_size, size_row)

        self.btn_text_color = ColorButton("#FFFFFF")
        self.btn_text_color.color_changed.connect(self._on_style_changed)
        self.lbl_text_color = QLabel()
        slay.addRow(self.lbl_text_color, self.btn_text_color)

        # Outline
        out_row = QHBoxLayout()
        self.chk_outline = QCheckBox()
        self.chk_outline.toggled.connect(self._on_style_changed)
        self.btn_outline_color = ColorButton("#000000")
        self.btn_outline_color.color_changed.connect(self._on_style_changed)
        self.spin_outline_w = QSpinBox()
        self.spin_outline_w.setRange(1, 24)
        self.spin_outline_w.valueChanged.connect(self._on_style_changed)
        out_row.addWidget(self.chk_outline)
        out_row.addWidget(self.btn_outline_color)
        out_row.addWidget(self.spin_outline_w)
        self.lbl_outline = QLabel()
        slay.addRow(self.lbl_outline, out_row)

        # Shadow
        sh_row = QHBoxLayout()
        self.chk_shadow = QCheckBox()
        self.chk_shadow.toggled.connect(self._on_style_changed)
        self.btn_shadow_color = ColorButton("#000000")
        self.btn_shadow_color.color_changed.connect(self._on_style_changed)
        self.spin_shadow_op = QSpinBox()
        self.spin_shadow_op.setRange(20, 255)
        self.spin_shadow_op.valueChanged.connect(self._on_style_changed)
        sh_row.addWidget(self.chk_shadow)
        sh_row.addWidget(self.btn_shadow_color)
        sh_row.addWidget(self.spin_shadow_op)
        self.lbl_shadow = QLabel()
        slay.addRow(self.lbl_shadow, sh_row)

        # Background Box
        bg_row = QHBoxLayout()
        self.chk_bg = QCheckBox()
        self.chk_bg.toggled.connect(self._on_style_changed)
        self.btn_bg_color = ColorButton("#000000")
        self.btn_bg_color.color_changed.connect(self._on_style_changed)
        bg_row.addWidget(self.chk_bg)
        bg_row.addWidget(self.btn_bg_color)
        self.lbl_bg_box = QLabel()
        slay.addRow(self.lbl_bg_box, bg_row)

        bg_row2 = QHBoxLayout()
        self.spin_bg_op = QSpinBox()
        self.spin_bg_op.setRange(20, 255)
        self.spin_bg_op.valueChanged.connect(self._on_style_changed)
        self.spin_bg_radius = QSpinBox()
        self.spin_bg_radius.setRange(0, 60)
        self.spin_bg_radius.valueChanged.connect(self._on_style_changed)
        self.lbl_bg_op = QLabel()
        self.lbl_bg_radius = QLabel()
        bg_row2.addWidget(self.lbl_bg_op)
        bg_row2.addWidget(self.spin_bg_op)
        bg_row2.addWidget(self.lbl_bg_radius)
        bg_row2.addWidget(self.spin_bg_radius)
        slay.addRow("", bg_row2)

        # Align & Position
        self.cmb_align = QComboBox()
        self.cmb_align.addItems(["center", "left", "right"])
        self.cmb_align.currentTextChanged.connect(self._on_style_changed)
        self.lbl_align = QLabel()
        slay.addRow(self.lbl_align, self.cmb_align)

        self.spin_x_pct = QDoubleSpinBox()
        self.spin_x_pct.setRange(5.0, 95.0)
        self.spin_x_pct.setSingleStep(1.0)
        self.spin_x_pct.valueChanged.connect(self._on_style_changed)
        self.lbl_pos_x = QLabel()
        slay.addRow(self.lbl_pos_x, self.spin_x_pct)

        self.spin_y_pct = QDoubleSpinBox()
        self.spin_y_pct.setRange(5.0, 95.0)
        self.spin_y_pct.setSingleStep(1.0)
        self.spin_y_pct.valueChanged.connect(self._on_style_changed)
        self.lbl_pos_y = QLabel()
        slay.addRow(self.lbl_pos_y, self.spin_y_pct)

        self.spin_max_w = QDoubleSpinBox()
        self.spin_max_w.setRange(30.0, 96.0)
        self.spin_max_w.setSingleStep(2.0)
        self.spin_max_w.valueChanged.connect(self._on_style_changed)
        self.lbl_max_w = QLabel()
        slay.addRow(self.lbl_max_w, self.spin_max_w)

        self.btn_apply_style_all = QPushButton()
        self.btn_apply_style_all.setObjectName("TealSoftBtn")
        self.btn_apply_style_all.clicked.connect(self._apply_current_style_to_all_segments)
        slay.addRow("", self.btn_apply_style_all)

        lay.addWidget(grp_style)
        lay.addStretch()
        return self._wrap_scroll(content)

    def _build_video_tab(self) -> QWidget:
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(12)

        grp_size = SectionCard("ទំហំ និងសមាមាត្រវីដេអូ (Aspect & Size)", "SectionBlue", "#38bdf8")
        form1 = QFormLayout(grp_size.body)
        form1.setContentsMargins(0, 0, 0, 0)
        form1.setSpacing(8)

        self.cmb_aspect = QComboBox()
        for lbl, val in [
            ("Original (ទំហំដើម)", "original"),
            ("9:16 (TikTok / Reels / Shorts)", "9:16"),
            ("16:9 (YouTube / ផ្ដេក)", "16:9"),
            ("1:1 (Square / ការ៉េ)", "1:1"),
            ("4:5 (Facebook / Instagram)", "4:5"),
        ]:
            self.cmb_aspect.addItem(lbl, val)
        self.cmb_aspect.currentIndexChanged.connect(self._on_edit_changed)
        self.lbl_aspect = QLabel()
        form1.addRow(self.lbl_aspect, self.cmb_aspect)

        self.cmb_vid_resolution = QComboBox()
        for lbl, val in [
            ("Auto (តាមទំហំដើម / 1080p)", "auto"),
            ("720p HD", "720p"),
            ("1080p Full HD", "1080p"),
            ("2K QHD (1440p)", "2k"),
            ("4K UHD (2160p)", "4k"),
            ("Custom (កំណត់ W × H)", "custom"),
        ]:
            self.cmb_vid_resolution.addItem(lbl, val)
        self.cmb_vid_resolution.currentIndexChanged.connect(self._on_vid_resolution_changed)
        self.lbl_vid_resolution = QLabel()
        form1.addRow(self.lbl_vid_resolution, self.cmb_vid_resolution)

        self.cmb_fit = QComboBox()
        self.cmb_fit.addItems(["blur_pad", "solid_pad", "crop_fill"])
        self.cmb_fit.currentTextChanged.connect(self._on_edit_changed)
        self.lbl_fit = QLabel()
        form1.addRow(self.lbl_fit, self.cmb_fit)

        self.btn_pad_color = ColorButton("#000000")
        self.btn_pad_color.color_changed.connect(self._on_edit_changed)
        form1.addRow("Pad Color:", self.btn_pad_color)
        lay.addWidget(grp_size)

        # Crop Group
        self.grp_crop = SectionCard("កាត់គែមវីដេអូ (Crop %)", "SectionTeal", "#2dd4bf")
        crop_lay = QVBoxLayout(self.grp_crop.body)
        crop_lay.setContentsMargins(0, 0, 0, 0)
        crop_lay.setSpacing(6)

        self.lbl_crop_ratio = QLabel()
        crop_lay.addWidget(self.lbl_crop_ratio)
        ratio_row = QHBoxLayout()
        for r_lbl, rw, rh in [("9:16", 9, 16), ("16:9", 16, 9), ("1:1", 1, 1), ("4:5", 4, 5)]:
            rb = QPushButton(r_lbl)
            rb.setObjectName("PresetBtn")
            rb.clicked.connect(lambda _=False, w=rw, h=rh: self._apply_crop_ratio(w, h))
            ratio_row.addWidget(rb)
        crop_lay.addLayout(ratio_row)

        crop_grid = QGridLayout()

        def _make_crop_spin() -> QDoubleSpinBox:
            sp = QDoubleSpinBox()
            sp.setRange(0.0, 45.0)
            sp.setDecimals(1)
            sp.setSingleStep(1.0)
            sp.setSuffix("%")
            sp.valueChanged.connect(self._on_edit_changed)
            return sp

        self.lbl_crop_top = QLabel()
        self.spin_crop_top = _make_crop_spin()
        self.lbl_crop_bottom = QLabel()
        self.spin_crop_bottom = _make_crop_spin()
        self.lbl_crop_left = QLabel()
        self.spin_crop_left = _make_crop_spin()
        self.lbl_crop_right = QLabel()
        self.spin_crop_right = _make_crop_spin()

        crop_grid.addWidget(self.lbl_crop_top, 0, 0)
        crop_grid.addWidget(self.spin_crop_top, 0, 1)
        crop_grid.addWidget(self.lbl_crop_bottom, 0, 2)
        crop_grid.addWidget(self.spin_crop_bottom, 0, 3)
        crop_grid.addWidget(self.lbl_crop_left, 1, 0)
        crop_grid.addWidget(self.spin_crop_left, 1, 1)
        crop_grid.addWidget(self.lbl_crop_right, 1, 2)
        crop_grid.addWidget(self.spin_crop_right, 1, 3)
        crop_lay.addLayout(crop_grid)

        crop_btns = QHBoxLayout()
        btn_crop_tb = QPushButton("Top/Bot 12%")
        btn_crop_tb.setObjectName("PresetBtn")
        btn_crop_tb.clicked.connect(lambda: self._apply_quick_crop(12.0, 12.0, 0.0, 0.0))
        btn_crop_zoom = QPushButton("Zoom 10%")
        btn_crop_zoom.setObjectName("PresetBtn")
        btn_crop_zoom.clicked.connect(lambda: self._apply_quick_crop(10.0, 10.0, 10.0, 10.0))
        self.btn_reset_crop = QPushButton()
        self.btn_reset_crop.setObjectName("PresetBtn")
        self.btn_reset_crop.clicked.connect(lambda: self._apply_quick_crop(0.0, 0.0, 0.0, 0.0))
        crop_btns.addWidget(btn_crop_tb)
        crop_btns.addWidget(btn_crop_zoom)
        crop_btns.addWidget(self.btn_reset_crop)
        crop_lay.addLayout(crop_btns)

        self.lbl_crop_dims = QLabel("1080 × 1920 px")
        self.lbl_crop_dims.setObjectName("MutedLabel")
        crop_lay.addWidget(self.lbl_crop_dims)
        lay.addWidget(self.grp_crop)

        # Color Grading Group
        self.grp_color = SectionCard("កែពណ៌វីដេអូ (Color Grading)", "SectionAmber", "#fbbf24")
        col_lay = QVBoxLayout(self.grp_color.body)
        col_lay.setContentsMargins(0, 0, 0, 0)
        col_lay.setSpacing(6)
        self.lbl_color_preset = QLabel()
        col_lay.addWidget(self.lbl_color_preset)

        c_preset_grid = QGridLayout()
        for idx, cname in enumerate(COLOR_PRESETS.keys()):
            cb = QPushButton(cname)
            cb.setObjectName("PresetBtn")
            cb.clicked.connect(lambda _=False, name=cname: self._apply_color_preset(name))
            c_preset_grid.addWidget(cb, idx // 3, idx % 3)
        col_lay.addLayout(c_preset_grid)

        c_form = QFormLayout()

        def _make_color_slider(smin: int, smax: int, val: int) -> tuple[QSlider, QLabel, QWidget]:
            row_w = QWidget()
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(0, 0, 0, 0)
            sl = QSlider(Qt.Orientation.Horizontal)
            sl.setRange(smin, smax)
            sl.setValue(val)
            lbl_v = QLabel("0")
            lbl_v.setFixedWidth(44)
            lbl_v.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            sl.valueChanged.connect(self._on_edit_changed)
            rl.addWidget(sl, 1)
            rl.addWidget(lbl_v)
            return sl, lbl_v, row_w

        self.lbl_brightness = QLabel()
        self.sld_brightness, self.lbl_brightness_val, w_br = _make_color_slider(-50, 50, 0)
        c_form.addRow(self.lbl_brightness, w_br)

        self.lbl_contrast = QLabel()
        self.sld_contrast, self.lbl_contrast_val, w_co = _make_color_slider(50, 200, 100)
        c_form.addRow(self.lbl_contrast, w_co)

        self.lbl_saturation = QLabel()
        self.sld_saturation, self.lbl_saturation_val, w_sa = _make_color_slider(0, 200, 100)
        c_form.addRow(self.lbl_saturation, w_sa)

        self.lbl_gamma = QLabel()
        self.sld_gamma, self.lbl_gamma_val, w_ga = _make_color_slider(50, 200, 100)
        c_form.addRow(self.lbl_gamma, w_ga)

        self.lbl_warmth = QLabel()
        self.sld_warmth, self.lbl_warmth_val, w_wa = _make_color_slider(-50, 50, 0)
        c_form.addRow(self.lbl_warmth, w_wa)

        col_lay.addLayout(c_form)
        self.btn_reset_color = QPushButton()
        self.btn_reset_color.setObjectName("PresetBtn")
        self.btn_reset_color.clicked.connect(lambda: self._apply_color_preset("Default"))
        col_lay.addWidget(self.btn_reset_color)
        lay.addWidget(self.grp_color)

        grp_trim = SectionCard("កាត់វីដេអូ ល្បឿន និងសំឡេង (Trim, Speed & Audio)", "SectionRose", "#fb7185")
        form2 = QFormLayout(grp_trim.body)
        form2.setContentsMargins(0, 0, 0, 0)
        form2.setSpacing(8)

        self.spin_trim_start = QDoubleSpinBox()
        self.spin_trim_start.setRange(0.0, 3600.0)
        self.spin_trim_start.setDecimals(1)
        self.spin_trim_start.setSingleStep(0.5)
        self.spin_trim_start.valueChanged.connect(self._on_edit_changed)
        self.lbl_trim_start = QLabel()
        form2.addRow(self.lbl_trim_start, self.spin_trim_start)

        self.spin_trim_end = QDoubleSpinBox()
        self.spin_trim_end.setRange(0.0, 3600.0)
        self.spin_trim_end.setDecimals(1)
        self.spin_trim_end.setSingleStep(0.5)
        self.spin_trim_end.valueChanged.connect(self._on_edit_changed)
        self.lbl_trim_end = QLabel()
        form2.addRow(self.lbl_trim_end, self.spin_trim_end)

        self.spin_speed = QDoubleSpinBox()
        self.spin_speed.setRange(0.5, 2.0)
        self.spin_speed.setDecimals(2)
        self.spin_speed.setSingleStep(0.1)
        self.spin_speed.valueChanged.connect(self._on_edit_changed)
        self.lbl_speed = QLabel()
        form2.addRow(self.lbl_speed, self.spin_speed)

        self.spin_volume = QSpinBox()
        self.spin_volume.setRange(0, 200)
        self.spin_volume.setSingleStep(10)
        self.spin_volume.valueChanged.connect(self._on_edit_changed)
        self.lbl_volume = QLabel()
        form2.addRow(self.lbl_volume, self.spin_volume)
        lay.addWidget(grp_trim)

        # Watermark & BGM
        grp_media = SectionCard("រូបសញ្ញា និងភ្លេងខាងក្រោយ (Logo & BGM)", "SectionPurple", "#c084fc")
        form3 = QFormLayout(grp_media.body)
        form3.setContentsMargins(0, 0, 0, 0)
        form3.setSpacing(8)

        wm_row = QHBoxLayout()
        self.txt_wm_path = QLineEdit()
        self.txt_wm_path.setReadOnly(True)
        btn_wm_browse = QPushButton("...")
        btn_wm_browse.setFixedWidth(36)
        btn_wm_clear = QPushButton("X")
        btn_wm_clear.setFixedWidth(32)
        btn_wm_browse.clicked.connect(self._browse_watermark)
        btn_wm_clear.clicked.connect(lambda: (self.txt_wm_path.clear(), self._on_edit_changed()))
        wm_row.addWidget(self.txt_wm_path, 1)
        wm_row.addWidget(btn_wm_browse)
        wm_row.addWidget(btn_wm_clear)
        self.lbl_watermark = QLabel()
        form3.addRow(self.lbl_watermark, wm_row)

        wm_opts = QHBoxLayout()
        self.cmb_wm_pos = QComboBox()
        self.cmb_wm_pos.addItems(["top_right", "top_left", "bottom_right", "bottom_left"])
        self.cmb_wm_pos.currentTextChanged.connect(self._on_edit_changed)
        self.spin_wm_size = QSpinBox()
        self.spin_wm_size.setRange(5, 50)
        self.spin_wm_size.setSuffix("%")
        self.spin_wm_size.valueChanged.connect(self._on_edit_changed)
        self.spin_wm_op = QSpinBox()
        self.spin_wm_op.setRange(10, 100)
        self.spin_wm_op.setSuffix("%")
        self.spin_wm_op.valueChanged.connect(self._on_edit_changed)
        wm_opts.addWidget(self.cmb_wm_pos)
        wm_opts.addWidget(self.spin_wm_size)
        wm_opts.addWidget(self.spin_wm_op)
        form3.addRow("", wm_opts)

        bgm_row = QHBoxLayout()
        self.txt_bgm_path = QLineEdit()
        self.txt_bgm_path.setReadOnly(True)
        btn_bgm_browse = QPushButton("...")
        btn_bgm_browse.setFixedWidth(36)
        btn_bgm_clear = QPushButton("X")
        btn_bgm_clear.setFixedWidth(32)
        btn_bgm_browse.clicked.connect(self._browse_bgm)
        btn_bgm_clear.clicked.connect(lambda: (self.txt_bgm_path.clear(), self._on_edit_changed()))
        bgm_row.addWidget(self.txt_bgm_path, 1)
        bgm_row.addWidget(btn_bgm_browse)
        bgm_row.addWidget(btn_bgm_clear)
        self.lbl_bgm = QLabel()
        form3.addRow(self.lbl_bgm, bgm_row)

        self.spin_bgm_vol = QSpinBox()
        self.spin_bgm_vol.setRange(0, 150)
        self.spin_bgm_vol.setSuffix("%")
        self.spin_bgm_vol.valueChanged.connect(self._on_edit_changed)
        self.lbl_bgm_vol = QLabel()
        form3.addRow(self.lbl_bgm_vol, self.spin_bgm_vol)

        vo_row = QHBoxLayout()
        self.txt_vo_path = QLineEdit()
        self.txt_vo_path.setReadOnly(True)
        self.txt_vo_path.setPlaceholderText("(Voiceover from Voice Clone or .wav/.mp3)")
        btn_vo_browse = QPushButton("...")
        btn_vo_browse.setFixedWidth(36)
        btn_vo_clear = QPushButton("X")
        btn_vo_clear.setFixedWidth(32)
        btn_vo_browse.clicked.connect(self._browse_voiceover)
        btn_vo_clear.clicked.connect(lambda: (self.txt_vo_path.clear(), self._on_edit_changed()))
        vo_row.addWidget(self.txt_vo_path, 1)
        vo_row.addWidget(btn_vo_browse)
        vo_row.addWidget(btn_vo_clear)
        form3.addRow("សំឡេងនិយាយ (Voiceover):", vo_row)

        self.spin_vo_vol = QSpinBox()
        self.spin_vo_vol.setRange(0, 200)
        self.spin_vo_vol.setSuffix("%")
        self.spin_vo_vol.valueChanged.connect(self._on_edit_changed)
        form3.addRow("សំឡេង Voiceover:", self.spin_vo_vol)
        lay.addWidget(grp_media)

        lay.addStretch()
        return self._wrap_scroll(content)

    def _build_export_tab(self) -> QWidget:
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(12)

        grp_exp = SectionCard("ការកំណត់នាំចេញវីដេអូ (Batch Export Settings)", "SectionGreen", "#34d399")
        form = QFormLayout(grp_exp.body)
        self.export_form = form
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(8)

        out_row = QHBoxLayout()
        self.txt_out_dir = QLineEdit()
        self.txt_out_dir.setPlaceholderText("(Auto: source/output_captioned)")
        self.txt_out_dir.textChanged.connect(self._on_export_changed)
        btn_out = QPushButton("...")
        btn_out.setFixedWidth(38)
        btn_out.clicked.connect(self._browse_out_dir)
        out_row.addWidget(self.txt_out_dir, 1)
        out_row.addWidget(btn_out)
        self.lbl_out_dir = QLabel()
        form.addRow(self.lbl_out_dir, out_row)

        self.txt_suffix = QLineEdit()
        self.txt_suffix.textChanged.connect(self._on_export_changed)
        self.lbl_suffix = QLabel()
        form.addRow(self.lbl_suffix, self.txt_suffix)

        self.cmb_exp_aspect = QComboBox()
        for lbl, val in [
            ("Original (ទំហំដើម)", "original"),
            ("9:16 (TikTok / Reels / Shorts)", "9:16"),
            ("16:9 (YouTube / ផ្ដេក)", "16:9"),
            ("1:1 (Square / ការ៉េ)", "1:1"),
            ("4:5 (Facebook / Instagram)", "4:5"),
        ]:
            self.cmb_exp_aspect.addItem(lbl, val)
        self.cmb_exp_aspect.currentIndexChanged.connect(self._on_export_aspect_changed)
        self.lbl_exp_aspect = QLabel()
        form.addRow(self.lbl_exp_aspect, self.cmb_exp_aspect)

        self.cmb_resolution = QComboBox()
        for lbl, val in [
            ("Auto (តាមទំហំដើម / 1080p)", "auto"),
            ("720p HD", "720p"),
            ("1080p Full HD", "1080p"),
            ("2K QHD (1440p)", "2k"),
            ("4K UHD (2160p)", "4k"),
            ("Custom (កំណត់ W × H)", "custom"),
        ]:
            self.cmb_resolution.addItem(lbl, val)
        self.cmb_resolution.currentIndexChanged.connect(self._on_export_changed)
        self.lbl_resolution = QLabel()
        form.addRow(self.lbl_resolution, self.cmb_resolution)

        self.custom_size_row_widget = QWidget()
        cs_lay = QHBoxLayout(self.custom_size_row_widget)
        cs_lay.setContentsMargins(0, 0, 0, 0)
        self.spin_custom_w = QSpinBox()
        self.spin_custom_w.setRange(64, 7680)
        self.spin_custom_w.setSingleStep(16)
        self.spin_custom_w.valueChanged.connect(self._on_export_changed)
        self.spin_custom_h = QSpinBox()
        self.spin_custom_h.setRange(64, 7680)
        self.spin_custom_h.setSingleStep(16)
        self.spin_custom_h.valueChanged.connect(self._on_export_changed)
        cs_lay.addWidget(self.spin_custom_w)
        cs_lay.addWidget(QLabel("×"))
        cs_lay.addWidget(self.spin_custom_h)
        self.lbl_custom_size = QLabel()
        form.addRow(self.lbl_custom_size, self.custom_size_row_widget)

        self.lbl_export_dims = QLabel("1080 × 1920 px")
        self.lbl_export_dims.setStyleSheet("color: #38bdf8; font-size: 13px;")
        form.addRow("", self.lbl_export_dims)

        self.cmb_encoder = QComboBox()
        self.cmb_encoder.addItems(["auto", "libx264"])
        self.cmb_encoder.currentTextChanged.connect(self._on_export_changed)
        self.lbl_encoder = QLabel()
        form.addRow(self.lbl_encoder, self.cmb_encoder)

        self.cmb_quality = QComboBox()
        self.cmb_quality.addItems(["balanced", "fast", "high"])
        self.cmb_quality.currentTextChanged.connect(self._on_export_changed)
        self.lbl_quality = QLabel()
        form.addRow(self.lbl_quality, self.cmb_quality)

        self.cmb_fps = QComboBox()
        self.cmb_fps.addItems(["original", "30", "60"])
        self.cmb_fps.currentTextChanged.connect(self._on_export_changed)
        self.lbl_fps = QLabel()
        form.addRow(self.lbl_fps, self.cmb_fps)

        self.chk_overwrite = QCheckBox()
        self.chk_overwrite.toggled.connect(self._on_export_changed)
        form.addRow("", self.chk_overwrite)
        lay.addWidget(grp_exp)

        # Action Buttons
        row_single_sel = QHBoxLayout()
        self.btn_start_selected = QPushButton()
        self.btn_start_selected.setObjectName("SuccessBtn")
        self.btn_start_selected.setMinimumHeight(40)
        self.btn_start_selected.clicked.connect(lambda: self._start_batch_export("checked"))

        self.btn_start_current = QPushButton()
        self.btn_start_current.setObjectName("InfoBtn")
        self.btn_start_current.setMinimumHeight(40)
        self.btn_start_current.clicked.connect(lambda: self._start_batch_export("current"))
        row_single_sel.addWidget(self.btn_start_selected)
        row_single_sel.addWidget(self.btn_start_current)
        lay.addLayout(row_single_sel)

        self.btn_start_batch = QPushButton()
        self.btn_start_batch.setObjectName("PrimaryBtn")
        self.btn_start_batch.setMinimumHeight(46)
        self.btn_start_batch.clicked.connect(lambda: self._start_batch_export("all"))
        lay.addWidget(self.btn_start_batch)

        row_actions = QHBoxLayout()
        self.btn_cancel_batch = QPushButton()
        self.btn_cancel_batch.setObjectName("DangerBtn")
        self.btn_cancel_batch.setEnabled(False)
        self.btn_cancel_batch.clicked.connect(self._cancel_batch_export)

        self.btn_open_out = QPushButton()
        self.btn_open_out.setObjectName("WarningBtn")
        self.btn_open_out.clicked.connect(self._open_output_folder)
        row_actions.addWidget(self.btn_cancel_batch)
        row_actions.addWidget(self.btn_open_out)
        lay.addLayout(row_actions)

        lay.addStretch()
        return self._wrap_scroll(content)

    # ------------------------------------------------------------------ Helpers
    @staticmethod
    def _app_root() -> Path:
        if getattr(sys, "frozen", False):
            return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        return Path(__file__).resolve().parent.parent.parent

    def _load_local_fonts(self) -> None:
        for base in (self._app_root(), Path(sys.executable).resolve().parent):
            fonts_dir = base / "fonts"
            if fonts_dir.is_dir():
                for fp in sorted(fonts_dir.iterdir()):
                    if fp.suffix.lower() in {".ttf", ".otf"}:
                        QFontDatabase.addApplicationFont(str(fp))
        # Ensure global application UI uses AKbalthom Freedom Plus across all widgets
        if "AKbalthom Freedom Plus" in QFontDatabase.families():
            from PySide6.QtGui import QFont
            QApplication.setFont(QFont("AKbalthom Freedom Plus", 10))

    def _browse_custom_font(self) -> None:
        p, _ = QFileDialog.getOpenFileName(
            self, "Load Font File", "", "Font Files (*.ttf *.otf);;All Files (*)"
        )
        if not p:
            return
        fid = QFontDatabase.addApplicationFont(p)
        if fid < 0:
            QMessageBox.warning(self, "Font Error", "Could not load the selected font file.")
            return
        loaded_families = QFontDatabase.applicationFontFamilies(fid)
        if loaded_families:
            self.style.font_family = loaded_families[0]
        self._populate_fonts(khmer_only=self.chk_khmer_only.isChecked())
        if loaded_families and self.cmb_font.findText(loaded_families[0]) < 0:
            self.chk_khmer_only.setChecked(False)
            self._populate_fonts(khmer_only=False)
        if loaded_families:
            self.cmb_font.setCurrentText(loaded_families[0])
        self._refresh_preview()

    def _populate_fonts(self, khmer_only: bool) -> None:
        current = self.style.font_family
        self._updating_ui = True
        self.cmb_font.clear()
        if khmer_only:
            families = QFontDatabase.families(QFontDatabase.WritingSystem.Khmer)
            if not families:
                families = QFontDatabase.families()
        else:
            families = QFontDatabase.families()

        # Put favorite crisp Khmer fonts at the top if present
        preferred = [
            "AKbalthom Freedom Plus",
            "AKbalthom KhmerNew",
            "AKbalthom KhmerHand",
            "Khmer OS Siemreap",
            "!Khmer OS Siemreap",
            "Noto Sans Khmer",
            "Noto Serif Khmer",
            "Khmer Busra",
            "Khmer OS Content",
        ]
        if not families:
            families = ["AKbalthom Freedom Plus", "Khmer OS Siemreap", "Noto Sans Khmer", "Segoe UI"]
        ordered = [f for f in preferred if f in families] + [f for f in families if f not in preferred]
        self.cmb_font.addItems(ordered)
        if current in ordered:
            self.cmb_font.setCurrentText(current)
        elif ordered:
            self.style.font_family = ordered[0]
            self.cmb_font.setCurrentIndex(0)
        self._updating_ui = False
        self._sync_player_audio_speed()
        self._refresh_preview()

    def _on_encoders_detected(self, encoders: list[str]) -> None:
        self._detected_encoders = encoders
        cur = self.cmb_encoder.currentText()
        self._updating_ui = True
        self.cmb_encoder.clear()
        self.cmb_encoder.addItem("auto")
        for enc in encoders:
            self.cmb_encoder.addItem(enc)
        if cur in ["auto"] + encoders:
            self.cmb_encoder.setCurrentText(cur)
        self._updating_ui = False

    def _apply_translations(self) -> None:
        L = self.lang
        self.setWindowTitle(tr(L, "app_title"))
        self.btn_settings.setText(tr(L, "btn_settings"))
        self.btn_about.setText(tr(L, "btn_about"))
        self.btn_save_tpl.setText(tr(L, "btn_save_preset"))
        self.btn_load_tpl.setText(tr(L, "btn_load_preset"))
        self.btn_lang.setText(tr(L, "btn_lang"))

        self.lbl_queue_header.setText(tr(L, "queue_header"))
        self.btn_add_videos.setText(tr(L, "btn_add_videos"))
        self.btn_add_folder.setText(tr(L, "btn_add_folder"))
        self.btn_remove_sel.setText(tr(L, "btn_remove_selected"))
        self.btn_clear_all.setText(tr(L, "btn_clear_list"))
        self.btn_select_all.setText(tr(L, "btn_select_all"))
        self.btn_unselect_all.setText(tr(L, "btn_unselect_all"))
        self.lbl_queue_hint.setText(tr(L, "queue_hint"))
        self.btn_paste_batch.setText(tr(L, "btn_paste_batch"))
        self.btn_import_srt.setText(tr(L, "btn_import_srt"))
        self.tbl_queue.setHorizontalHeaderLabels(["#", "Video", "Status"])

        self.lbl_preview_header.setText(tr(L, "preview_header"))
        self._update_play_button_label()
        self.btn_stop_prev.setText(tr(L, "btn_stop_prev"))
        self.tabs.setTabText(0, tr(L, "tab_caption"))
        self.tabs.setTabText(1, tr(L, "tab_video"))
        self.tabs.setTabText(2, tr(L, "tab_voice"))
        self.tabs.setTabText(3, tr(L, "tab_export"))
        self.voice_tab.set_language(L)

        self.lbl_cap_mode.setText(tr(L, "caption_mode_label"))
        self.radio_shared.setText(tr(L, "mode_shared"))
        self.radio_per_video.setText(tr(L, "mode_per_video"))
        self.btn_copy_shared_all.setText(tr(L, "btn_copy_shared_all"))
        self.btn_fill_filename.setText(tr(L, "btn_fill_from_filename"))
        self.lbl_segments.setText(tr(L, "segments_label"))
        self.btn_add_seg.setText(tr(L, "btn_add_seg"))
        self.btn_preview_add_cap.setText(tr(L, "btn_add_seg"))
        self.btn_del_seg.setText(tr(L, "btn_del_seg"))
        self.btn_apply_style_all.setText(tr(L, "btn_apply_style_all"))
        self.lbl_start_sec.setText(tr(L, "start_sec"))
        self.lbl_end_sec.setText(tr(L, "end_sec"))
        self.lbl_cap_text.setText(tr(L, "caption_text_label"))
        self.lbl_presets.setText(tr(L, "presets_label"))

        self.lbl_font.setText(tr(L, "font_label"))
        self.chk_khmer_only.setText(tr(L, "khmer_only"))
        self.lbl_font_size.setText(tr(L, "font_size"))
        self.chk_bold.setText(tr(L, "bold"))
        self.chk_italic.setText(tr(L, "italic"))
        self.lbl_text_color.setText(tr(L, "text_color"))
        self.lbl_outline.setText(tr(L, "outline"))
        self.lbl_shadow.setText(tr(L, "shadow"))
        self.lbl_bg_box.setText(tr(L, "bg_box"))
        self.lbl_bg_op.setText(tr(L, "bg_opacity"))
        self.lbl_bg_radius.setText(tr(L, "bg_radius"))
        self.lbl_align.setText(tr(L, "align_label"))
        self.lbl_pos_x.setText(tr(L, "pos_x"))
        self.lbl_pos_y.setText(tr(L, "pos_y"))
        self.lbl_max_w.setText(tr(L, "max_width"))

        self.lbl_aspect.setText(tr(L, "aspect_label"))
        self.lbl_vid_resolution.setText(tr(L, "resolution_label"))
        self.lbl_fit.setText(tr(L, "fit_label"))
        self.grp_crop.setTitle(tr(L, "crop_group"))
        self.lbl_crop_ratio.setText(tr(L, "crop_ratio_label"))
        self.lbl_crop_top.setText(tr(L, "crop_top"))
        self.lbl_crop_bottom.setText(tr(L, "crop_bottom"))
        self.lbl_crop_left.setText(tr(L, "crop_left"))
        self.lbl_crop_right.setText(tr(L, "crop_right"))
        self.btn_reset_crop.setText(tr(L, "btn_reset_crop"))
        self.grp_color.setTitle(tr(L, "color_group"))
        self.lbl_color_preset.setText(tr(L, "color_preset"))
        self.lbl_brightness.setText(tr(L, "brightness"))
        self.lbl_contrast.setText(tr(L, "contrast"))
        self.lbl_saturation.setText(tr(L, "saturation"))
        self.lbl_gamma.setText(tr(L, "gamma"))
        self.lbl_warmth.setText(tr(L, "warmth"))
        self.btn_reset_color.setText(tr(L, "btn_reset_color"))
        self.lbl_trim_start.setText(tr(L, "trim_start"))
        self.lbl_trim_end.setText(tr(L, "trim_end"))
        self.lbl_speed.setText(tr(L, "speed_label"))
        self.lbl_volume.setText(tr(L, "volume_label"))
        self.lbl_watermark.setText(tr(L, "watermark_label"))
        self.lbl_bgm.setText(tr(L, "bgm_label"))
        self.lbl_bgm_vol.setText(tr(L, "bgm_vol"))

        self.lbl_out_dir.setText(tr(L, "out_dir"))
        self.lbl_suffix.setText(tr(L, "suffix_label"))
        self.lbl_exp_aspect.setText(tr(L, "aspect_label"))
        self.lbl_resolution.setText(tr(L, "resolution_label"))
        self.lbl_custom_size.setText(tr(L, "custom_size_label"))
        self.lbl_encoder.setText(tr(L, "encoder_label"))
        self.lbl_quality.setText(tr(L, "quality_label"))
        self.lbl_fps.setText(tr(L, "fps_label"))
        self.chk_overwrite.setText(tr(L, "overwrite"))
        self._refresh_export_button_labels()
        self.btn_cancel_batch.setText(tr(L, "btn_cancel"))
        self.btn_open_out.setText(tr(L, "btn_open_out"))

        if not self.videos:
            self.lbl_status.setText(tr(L, "status_ready"))

    def _toggle_language(self) -> None:
        self.lang = "en" if self.lang == "km" else "km"
        self.app_settings.language = self.lang
        save_app_settings(self.app_settings)
        self._apply_translations()

    def _open_settings_dialog(self, initial_tab: int = 0) -> None:
        fonts = [self.cmb_font.itemText(i) for i in range(self.cmb_font.count())]
        dlg = SettingsDialog(
            settings=self.app_settings,
            available_fonts=fonts,
            available_encoders=self._detected_encoders,
            icon_path=self._icon_path,
            initial_tab=initial_tab,
            parent=self,
        )
        dlg.settings_saved.connect(self._on_app_settings_saved)
        dlg.exec()

    def _on_app_settings_saved(self, new_settings: AppSettings) -> None:
        self.app_settings = new_settings
        self.lang = new_settings.language
        if new_settings.default_font:
            self.style.font_family = new_settings.default_font
        self.export.output_dir = new_settings.default_output_dir
        self.export.encoder = new_settings.default_encoder
        self._sync_ui_from_state()
        self._apply_translations()

    def _on_startup_update_checked(self, ok: bool, has_update: bool, payload: object) -> None:
        if ok and has_update and isinstance(payload, UpdateInfo):
            self.lbl_status.setText(
                f"មានជំនាន់ថ្មី v{payload.version} — ចុច 'ការកំណត់ / Update' ដើម្បីតម្លើង!"
                if self.lang == "km"
                else f"New version v{payload.version} available — open Settings / Update!"
            )

    # ------------------------------------------------------------------ Drag & Drop / Queue
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths: list[Path] = []
        for url in event.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.is_dir():
                paths.extend(
                    sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in VIDEO_EXTENSIONS)
                )
            elif p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS:
                paths.append(p)
        self._add_video_paths(paths)

    def _add_videos_dialog(self) -> None:
        exts = " ".join(f"*{e}" for e in sorted(VIDEO_EXTENSIONS))
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Videos",
            "",
            f"Video Files ({exts});;All Files (*)",
        )
        self._add_video_paths([Path(f) for f in files])

    def _add_folder_dialog(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Video Folder")
        if not folder:
            return
        files = sorted(
            f for f in Path(folder).iterdir() if f.is_file() and f.suffix.lower() in VIDEO_EXTENSIONS
        )
        self._add_video_paths(files)

    def _add_video_paths(self, paths: list[Path]) -> None:
        if not paths:
            return
        existing = {str(Path(v.path).resolve()) for v in self.videos}
        added = 0
        for p in paths:
            resolved = str(p.resolve())
            if resolved in existing:
                continue
            try:
                meta = probe_video(resolved)
                item = VideoItem(
                    path=resolved,
                    filename=p.name,
                    width=meta["width"],
                    height=meta["height"],
                    duration=meta["duration"],
                    fps=meta["fps"],
                    has_audio=meta["has_audio"],
                    custom_segments=[copy.deepcopy(s) for s in self.shared_segments],
                )
                self.videos.append(item)
                existing.add(resolved)
                added += 1
            except Exception as exc:
                self.lbl_status.setText(f"Skipped {p.name}: {exc}")

        if added > 0:
            self._refresh_queue_table()
            if self._selected_video_row < 0:
                self.tbl_queue.selectRow(0)
            self.lbl_status.setText(f"Added {added} video(s). Total: {len(self.videos)}")

    def _remove_selected_video(self) -> None:
        row = self.tbl_queue.currentRow()
        if 0 <= row < len(self.videos):
            self.media_player.stop()
            self.media_player.setSource(QUrl())
            self.videos.pop(row)
            self._selected_video_row = min(row, len(self.videos) - 1)
            self._refresh_queue_table()
            if self._selected_video_row >= 0:
                self.tbl_queue.selectRow(self._selected_video_row)
            else:
                self.preview_widget.set_video_frame(None, 1080, 1920)

    def _clear_all_videos(self) -> None:
        self.media_player.stop()
        self.media_player.setSource(QUrl())
        self.videos.clear()
        self._selected_video_row = -1
        self._refresh_queue_table()
        self.preview_widget.set_video_frame(None, 1080, 1920)

    def _format_queue_info(self, item: VideoItem) -> str:
        dur_str = format_time_mmss(item.duration)
        info_txt = f"{item.filename}\n{item.width}x{item.height} • {dur_str}"
        if self.caption_mode == "per_video" and item.custom_segments:
            lines = item.custom_segments[0].text.splitlines()
            preview_line = lines[0][:26] if lines else ""
            if preview_line:
                info_txt += f"\n\"{preview_line}\""
        return info_txt

    def _update_queue_row_label(self, row_idx: int) -> None:
        if not (0 <= row_idx < len(self.videos)):
            return
        name_it = self.tbl_queue.item(row_idx, 1)
        if name_it is not None:
            name_it.setText(self._format_queue_info(self.videos[row_idx]))

    def _refresh_export_button_labels(self) -> None:
        L = self.lang
        total = len(self.videos)
        checked = sum(1 for v in self.videos if v.selected)
        self.btn_start_batch.setText(f"{tr(L, 'btn_start_batch')} ({total})")
        self.btn_start_selected.setText(f"{tr(L, 'btn_start_selected')} ({checked})")
        self.btn_start_current.setText(tr(L, "btn_start_current"))

    def _set_all_selected(self, selected: bool) -> None:
        for v in self.videos:
            v.selected = selected
        self._refresh_queue_table()

    def _on_queue_item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() != 0:
            return
        row = item.row()
        if 0 <= row < len(self.videos):
            self.videos[row].selected = item.checkState() == Qt.CheckState.Checked
            self._refresh_export_button_labels()

    def _refresh_queue_table(self) -> None:
        prev_row = self._selected_video_row
        self.tbl_queue.blockSignals(True)
        self.tbl_queue.setRowCount(len(self.videos))
        for r, item in enumerate(self.videos):
            num_it = QTableWidgetItem(str(r + 1))
            num_it.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            num_it.setCheckState(Qt.CheckState.Checked if item.selected else Qt.CheckState.Unchecked)
            num_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            name_it = QTableWidgetItem(self._format_queue_info(item))

            status_txt = self._format_item_status(item)
            stat_it = QTableWidgetItem(status_txt)
            stat_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if item.status == "done":
                stat_it.setForeground(QColor("#34d399"))
            elif item.status == "error":
                stat_it.setForeground(QColor("#f87171"))
            elif item.status == "processing":
                stat_it.setForeground(QColor("#818cf8"))

            self.tbl_queue.setItem(r, 0, num_it)
            self.tbl_queue.setItem(r, 1, name_it)
            self.tbl_queue.setItem(r, 2, stat_it)
            self.tbl_queue.setRowHeight(r, 56)
        if 0 <= prev_row < len(self.videos):
            self.tbl_queue.selectRow(prev_row)
        self.tbl_queue.blockSignals(False)
        self._refresh_export_button_labels()

    def _format_item_status(self, item: VideoItem) -> str:
        if item.status == "processing":
            return f"{item.progress}%"
        if item.status == "done":
            return tr(self.lang, "status_done")
        if item.status == "error":
            return tr(self.lang, "status_error")
        if item.status == "cancelled":
            return tr(self.lang, "status_cancelled")
        return tr(self.lang, "status_pending")

    def _on_queue_row_changed(self, row: int, _col: int, _prev_r: int, _prev_c: int) -> None:
        if not (0 <= row < len(self.videos)):
            return
        self._selected_video_row = row
        item = self.videos[row]
        self._updating_ui = True
        self.slider_time.setValue(0)
        self.lbl_time_cur.setText("00:00.0")
        self.lbl_time_max.setText(format_time_mmss(item.duration))
        self._updating_ui = False

        if self.caption_mode == "per_video":
            self._selected_segment_idx = 0
            self._refresh_segments_list()

        self.media_player.stop()
        if Path(item.path).is_file():
            self.media_player.setSource(QUrl.fromLocalFile(item.path))
            self._sync_player_audio_speed()
        else:
            self.media_player.setSource(QUrl())

        self._load_frame_for_current_time()
        self._refresh_preview()

    # ------------------------------------------------------------------ Playback, Frame Loading & Scrubbing
    def _sync_player_audio_speed(self) -> None:
        self.media_player.setPlaybackRate(max(0.5, min(2.0, self.edit.speed)))
        vol = 0.0 if self._is_muted else max(0.0, min(1.0, self.edit.volume_pct / 100.0))
        self.audio_output.setVolume(vol)

    def _update_play_button_label(self) -> None:
        playing = self.media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        self.btn_play_pause.setText(tr(self.lang, "btn_pause" if playing else "btn_play"))

    def _on_space_shortcut(self) -> None:
        fw = QApplication.focusWidget()
        if isinstance(fw, (QPlainTextEdit, QLineEdit, QSpinBox, QDoubleSpinBox)):
            return
        self._toggle_play_pause()

    def _toggle_play_pause(self) -> None:
        if not (0 <= self._selected_video_row < len(self.videos)):
            return
        if self.media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.media_player.pause()
            return
        item = self.videos[self._selected_video_row]
        if self.media_player.source().toLocalFile() != item.path and Path(item.path).is_file():
            self.media_player.setSource(QUrl.fromLocalFile(item.path))
        self._sync_player_audio_speed()
        dur_ms = self.media_player.duration() or int(item.duration * 1000)
        cur_ms = int(self._current_scrub_seconds() * 1000)
        if dur_ms > 0 and cur_ms >= dur_ms - 120:
            cur_ms = 0
        self.media_player.setPosition(max(0, cur_ms))
        self.media_player.play()

    def _stop_preview_playback(self) -> None:
        self.media_player.stop()
        self._updating_ui = True
        self.slider_time.setValue(0)
        self.lbl_time_cur.setText("00:00.0")
        self._updating_ui = False
        self._load_frame_for_current_time()
        self._refresh_preview()

    def _toggle_preview_mute(self) -> None:
        self._is_muted = not self._is_muted
        self.btn_mute_prev.setText("🔇" if self._is_muted else "🔊")
        self._sync_player_audio_speed()

    def _on_playback_state_changed(self, _state: QMediaPlayer.PlaybackState) -> None:
        self._update_play_button_label()

    def _on_media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._update_play_button_label()

    def _on_video_frame_arrived(self, frame: QVideoFrame) -> None:
        if not frame.isValid():
            return
        if self.media_player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
            return
        if not (0 <= self._selected_video_row < len(self.videos)):
            return
        img = frame.toImage()
        if not img.isNull():
            item = self.videos[self._selected_video_row]
            self.preview_widget.set_video_frame(img, item.width, item.height)

    def _on_media_position_changed(self, pos_ms: int) -> None:
        if self.media_player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
            return
        if not (0 <= self._selected_video_row < len(self.videos)):
            return
        dur_ms = self.media_player.duration() or int(self.videos[self._selected_video_row].duration * 1000)
        t_sec = pos_ms / 1000.0
        self._updating_ui = True
        if dur_ms > 0:
            self.slider_time.setValue(min(1000, max(0, int((pos_ms / dur_ms) * 1000))))
        self.lbl_time_cur.setText(format_time_mmss(t_sec))
        self._updating_ui = False
        self._refresh_preview()

    def _current_scrub_seconds(self) -> float:
        if not (0 <= self._selected_video_row < len(self.videos)):
            return 0.0
        dur = max(0.0, self.videos[self._selected_video_row].duration)
        return (self.slider_time.value() / 1000.0) * dur

    def _on_scrub_changed(self, _val: int) -> None:
        t = self._current_scrub_seconds()
        self.lbl_time_cur.setText(format_time_mmss(t))
        self._refresh_preview()
        if not self._updating_ui:
            if self.media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self.media_player.setPosition(int(t * 1000))
            else:
                self._scrub_timer.start()

    def _load_frame_for_current_time(self) -> None:
        if not (0 <= self._selected_video_row < len(self.videos)):
            return
        item = self.videos[self._selected_video_row]
        t = self._current_scrub_seconds()
        self._frame_req_counter += 1
        req_id = self._frame_req_counter
        self._frame_thread = FrameLoaderThread(req_id, item.path, t, self)
        self._frame_thread.frame_ready.connect(self._on_frame_ready)
        self._frame_thread.start()

    def _on_frame_ready(self, req_id: int, png_bytes: bytes, _t: float) -> None:
        if req_id != self._frame_req_counter:
            return
        if not (0 <= self._selected_video_row < len(self.videos)):
            return
        item = self.videos[self._selected_video_row]
        if png_bytes:
            img = QImage.fromData(png_bytes, "PNG")
            if not img.isNull():
                self.preview_widget.set_video_frame(img, item.width, item.height)

    # ------------------------------------------------------------------ Segments & Caption Editing
    def _active_segments(self) -> list[CaptionSegment]:
        if self.caption_mode == "per_video" and 0 <= self._selected_video_row < len(self.videos):
            segs = self.videos[self._selected_video_row].custom_segments
            if not segs:
                segs.append(CaptionSegment(text=""))
            return segs
        if not self.shared_segments:
            self.shared_segments.append(CaptionSegment())
        return self.shared_segments

    def _current_segment(self) -> tuple[list[CaptionSegment], int, CaptionSegment]:
        segs = self._active_segments()
        idx = max(0, min(self._selected_segment_idx, len(segs) - 1))
        self._selected_segment_idx = idx
        return segs, idx, segs[idx]

    def _format_segment_row(self, idx: int, seg: CaptionSegment) -> str:
        end_lbl = "End" if seg.is_full_duration() else f"{seg.end_sec:.1f}s"
        eff_y = seg.y_pct if seg.y_pct is not None else self.style.y_pct
        first_line = seg.text.replace("\n", " ")[:22] or "(empty)"
        return f"#{idx + 1} [{seg.start_sec:.1f}s->{end_lbl} | Y:{eff_y:.0f}%] {first_line}"

    def _refresh_segments_list(self) -> None:
        segs = self._active_segments()
        self._updating_ui = True
        self.list_segments.clear()
        for i, s in enumerate(segs):
            self.list_segments.addItem(self._format_segment_row(i, s))
        idx = max(0, min(self._selected_segment_idx, len(segs) - 1))
        self._selected_segment_idx = idx
        self.list_segments.setCurrentRow(idx)

        seg = segs[idx]
        self.spin_seg_start.setValue(seg.start_sec)
        self.spin_seg_end.setValue(seg.end_sec)
        self.txt_caption.setPlainText(seg.text)
        self._updating_ui = False
        self._sync_style_ui_from_segment()

    def _sync_style_ui_from_segment(self) -> None:
        _segs, _idx, seg = self._current_segment()
        eff = resolve_segment_style(self.style, seg)
        was_updating = self._updating_ui
        self._updating_ui = True
        if self.cmb_font.findText(eff.font_family) >= 0:
            self.cmb_font.setCurrentText(eff.font_family)
        self.spin_font_size.setValue(eff.font_size)
        self.chk_bold.setChecked(eff.bold)
        self.chk_italic.setChecked(eff.italic)
        self.btn_text_color.set_color(eff.text_color)

        self.chk_outline.setChecked(eff.outline_enabled)
        self.btn_outline_color.set_color(eff.outline_color)
        self.spin_outline_w.setValue(eff.outline_width)

        self.chk_shadow.setChecked(eff.shadow_enabled)
        self.btn_shadow_color.set_color(eff.shadow_color)
        self.spin_shadow_op.setValue(eff.shadow_opacity)

        self.chk_bg.setChecked(eff.bg_enabled)
        self.btn_bg_color.set_color(eff.bg_color)
        self.spin_bg_op.setValue(eff.bg_opacity)
        self.spin_bg_radius.setValue(eff.bg_radius)

        self.cmb_align.setCurrentText(eff.align)
        self.spin_x_pct.setValue(eff.x_pct)
        self.spin_y_pct.setValue(eff.y_pct)
        self.spin_max_w.setValue(eff.max_width_pct)
        self._updating_ui = was_updating

    def _focus_caption_editor(self) -> None:
        self.tabs.setCurrentIndex(0)
        if isinstance(self.caption_scroll, QScrollArea):
            self.caption_scroll.ensureWidgetVisible(self.txt_caption)
        self.txt_caption.setFocus()
        self.txt_caption.selectAll()

    def _on_caption_mode_toggled(self) -> None:
        if self._updating_ui:
            return
        self.caption_mode = "shared" if self.radio_shared.isChecked() else "per_video"
        self._selected_segment_idx = 0
        self._refresh_segments_list()
        self._refresh_queue_table()
        self._refresh_preview()

    def _on_segment_selected(self, row: int) -> None:
        if self._updating_ui or row < 0:
            return
        segs = self._active_segments()
        if row >= len(segs):
            return
        self._selected_segment_idx = row
        seg = segs[row]
        self._updating_ui = True
        self.spin_seg_start.setValue(seg.start_sec)
        self.spin_seg_end.setValue(seg.end_sec)
        self.txt_caption.setPlainText(seg.text)
        self._updating_ui = False
        self._sync_style_ui_from_segment()
        self._sync_player_audio_speed()
        self._refresh_preview()

    def _on_segment_edited(self) -> None:
        if self._updating_ui:
            return
        segs, idx, seg = self._current_segment()
        seg.start_sec = self.spin_seg_start.value()
        seg.end_sec = self.spin_seg_end.value()
        seg.text = self.txt_caption.toPlainText()

        item = self.list_segments.item(idx)
        if item:
            item.setText(self._format_segment_row(idx, seg))
        if self.caption_mode == "per_video" and 0 <= self._selected_video_row < len(self.videos):
            self._update_queue_row_label(self._selected_video_row)
        self._refresh_preview()

    def _add_segment(self) -> None:
        segs = self._active_segments()
        # Preserve existing Caption #1's position before adding Caption #2, #3...
        if segs and segs[0].x_pct is None and segs[0].y_pct is None:
            segs[0].x_pct = self.style.x_pct
            segs[0].y_pct = self.style.y_pct
        ny = next_caption_y(segs, self.style.y_pct)
        new_num = len(segs) + 1
        segs.append(
            CaptionSegment(
                text=f"Caption {new_num}",
                start_sec=0.0,
                end_sec=0.0,
                x_pct=50.0,
                y_pct=ny,
            )
        )
        self._selected_segment_idx = len(segs) - 1
        self._refresh_segments_list()
        self._refresh_preview()

    def _quick_add_caption_from_preview(self) -> None:
        self._add_segment()
        self._focus_caption_editor()

    def _delete_segment(self) -> None:
        segs = self._active_segments()
        if len(segs) <= 1:
            segs[0].text = ""
            segs[0].start_sec = 0.0
            segs[0].end_sec = 0.0
        else:
            segs.pop(self._selected_segment_idx)
            self._selected_segment_idx = max(0, self._selected_segment_idx - 1)
        self._refresh_segments_list()
        self._refresh_preview()

    def _copy_shared_to_all_videos(self) -> None:
        for v in self.videos:
            v.custom_segments = [copy.deepcopy(s) for s in self.shared_segments]
        self._refresh_queue_table()
        self._refresh_segments_list()
        self.lbl_status.setText("Copied shared captions to all videos.")

    def _fill_captions_from_filenames(self) -> None:
        if not self.videos:
            return
        self.radio_per_video.setChecked(True)
        for v in self.videos:
            stem = Path(v.path).stem.replace("_", " ").replace("-", " ")
            v.custom_segments = [CaptionSegment(text=stem, start_sec=0.0, end_sec=0.0)]
        self._refresh_queue_table()
        self._refresh_segments_list()
        self._refresh_preview()

    def _open_batch_paste_dialog(self) -> None:
        if not self.videos:
            QMessageBox.information(self, "ONC Caption Studio", "Please add videos to the queue first.")
            return
        dlg = BatchPasteDialog(len(self.videos), self.lang, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            lines = dlg.lines()
            if not lines:
                return
            self.radio_per_video.setChecked(True)
            for idx, v in enumerate(self.videos):
                if idx < len(lines):
                    v.custom_segments = [CaptionSegment(text=lines[idx], start_sec=0.0, end_sec=0.0)]
            self._refresh_queue_table()
            self._refresh_segments_list()
            self._refresh_preview()
            self.lbl_status.setText(f"Assigned {min(len(lines), len(self.videos))} captions.")

    def _import_srt_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import SRT Subtitle", "", "SRT Files (*.srt);;All Files (*)")
        if not path:
            return
        segs = parse_srt_file(path)
        if not segs:
            QMessageBox.warning(self, "SRT Import", "No valid subtitle entries found in that .srt file.")
            return
        if self.caption_mode == "per_video" and 0 <= self._selected_video_row < len(self.videos):
            self.videos[self._selected_video_row].custom_segments = segs
        else:
            self.shared_segments = segs
        self._selected_segment_idx = 0
        self._refresh_segments_list()
        self._refresh_preview()
        self.lbl_status.setText(f"Imported {len(segs)} subtitle segments.")

    # ------------------------------------------------------------------ Style & Video State Sync
    def _apply_style_preset(self, name: str) -> None:
        preset = STYLE_PRESETS.get(name, {})
        segs, _idx, seg = self._current_segment()
        if len(segs) <= 1 and not seg.style_overrides:
            for k, v in preset.items():
                if hasattr(self.style, k):
                    setattr(self.style, k, v)
        else:
            for k, v in preset.items():
                if hasattr(self.style, k) and k not in ("x_pct", "y_pct"):
                    seg.style_overrides[k] = v
        self._sync_style_ui_from_segment()
        self._refresh_preview()

    def _apply_current_style_to_all_segments(self) -> None:
        segs, _idx, seg = self._current_segment()
        eff = resolve_segment_style(self.style, seg)
        for k, v in asdict(eff).items():
            if k not in ("x_pct", "y_pct") and hasattr(self.style, k):
                setattr(self.style, k, v)
        for s in segs:
            s.style_overrides.clear()
        self._sync_style_ui_from_segment()
        self._refresh_preview()
        self.lbl_status.setText("បានអនុវត្តម៉ូដអក្សរទៅគ្រប់ Caption ទាំងអស់!" if self.lang == "km" else "Applied style to all captions.")

    def _sync_ui_from_state(self) -> None:
        self._updating_ui = True
        self.radio_shared.setChecked(self.caption_mode == "shared")
        self.radio_per_video.setChecked(self.caption_mode == "per_video")
        self._sync_style_ui_from_segment()

        # Video Edit
        idx_asp = self.cmb_aspect.findData(self.edit.aspect_ratio)
        if idx_asp >= 0:
            self.cmb_aspect.setCurrentIndex(idx_asp)
        idx_vr = self.cmb_vid_resolution.findData(self.export.resolution_preset)
        if idx_vr >= 0:
            self.cmb_vid_resolution.setCurrentIndex(idx_vr)
        self.cmb_fit.setCurrentText(self.edit.fit_mode)
        self.btn_pad_color.set_color(self.edit.pad_color)
        self.spin_crop_top.setValue(self.edit.crop_top_pct)
        self.spin_crop_bottom.setValue(self.edit.crop_bottom_pct)
        self.spin_crop_left.setValue(self.edit.crop_left_pct)
        self.spin_crop_right.setValue(self.edit.crop_right_pct)
        self.sld_brightness.setValue(int(round(self.edit.brightness * 100)))
        self.sld_contrast.setValue(int(round(self.edit.contrast * 100)))
        self.sld_saturation.setValue(int(round(self.edit.saturation * 100)))
        self.sld_gamma.setValue(int(round(self.edit.gamma * 100)))
        self.sld_warmth.setValue(int(self.edit.warmth))
        self._update_color_value_labels()
        self.spin_trim_start.setValue(self.edit.trim_start_sec)
        self.spin_trim_end.setValue(self.edit.trim_end_cut_sec)
        self.spin_speed.setValue(self.edit.speed)
        self.spin_volume.setValue(self.edit.volume_pct)
        self.txt_wm_path.setText(self.edit.watermark_path)
        self.cmb_wm_pos.setCurrentText(self.edit.watermark_pos)
        self.spin_wm_size.setValue(self.edit.watermark_size_pct)
        self.spin_wm_op.setValue(self.edit.watermark_opacity)
        self.txt_bgm_path.setText(self.edit.bgm_path)
        self.spin_bgm_vol.setValue(self.edit.bgm_volume_pct)
        self.txt_vo_path.setText(self.edit.voiceover_path)
        self.spin_vo_vol.setValue(self.edit.voiceover_volume_pct)

        # Export
        self.txt_out_dir.setText(self.export.output_dir)
        self.txt_suffix.setText(self.export.filename_suffix)
        idx_ea = self.cmb_exp_aspect.findData(self.edit.aspect_ratio)
        if idx_ea >= 0:
            self.cmb_exp_aspect.setCurrentIndex(idx_ea)
        idx_res = self.cmb_resolution.findData(self.export.resolution_preset)
        if idx_res >= 0:
            self.cmb_resolution.setCurrentIndex(idx_res)
        self.spin_custom_w.setValue(self.export.custom_width)
        self.spin_custom_h.setValue(self.export.custom_height)
        self.export_form.setRowVisible(self.custom_size_row_widget, self.export.resolution_preset == "custom")
        if self.cmb_encoder.findText(self.export.encoder) >= 0:
            self.cmb_encoder.setCurrentText(self.export.encoder)
        self.cmb_quality.setCurrentText(self.export.quality)
        self.cmb_fps.setCurrentText(self.export.fps_mode)
        self.chk_overwrite.setChecked(self.export.overwrite)
        self._updating_ui = False

        self._refresh_segments_list()
        self._refresh_preview()

    def _on_style_changed(self) -> None:
        if self._updating_ui:
            return
        vals = {
            "font_family": self.cmb_font.currentText() or self.style.font_family,
            "font_size": self.spin_font_size.value(),
            "bold": self.chk_bold.isChecked(),
            "italic": self.chk_italic.isChecked(),
            "text_color": self.btn_text_color.color(),
            "outline_enabled": self.chk_outline.isChecked(),
            "outline_color": self.btn_outline_color.color(),
            "outline_width": self.spin_outline_w.value(),
            "shadow_enabled": self.chk_shadow.isChecked(),
            "shadow_color": self.btn_shadow_color.color(),
            "shadow_opacity": self.spin_shadow_op.value(),
            "bg_enabled": self.chk_bg.isChecked(),
            "bg_color": self.btn_bg_color.color(),
            "bg_opacity": self.spin_bg_op.value(),
            "bg_radius": self.spin_bg_radius.value(),
            "align": self.cmb_align.currentText(),
            "max_width_pct": self.spin_max_w.value(),
        }
        xp = self.spin_x_pct.value()
        yp = self.spin_y_pct.value()

        segs, idx, seg = self._current_segment()
        if len(segs) <= 1:
            for k, v in vals.items():
                setattr(self.style, k, v)
            self.style.x_pct = xp
            self.style.y_pct = yp
            seg.x_pct = None
            seg.y_pct = None
            seg.style_overrides.clear()
        else:
            seg.x_pct = xp
            seg.y_pct = yp
            seg.style_overrides = {k: v for k, v in vals.items() if getattr(self.style, k) != v}

        row_item = self.list_segments.item(idx)
        if row_item:
            row_item.setText(self._format_segment_row(idx, seg))
        self._refresh_preview()

    def _update_color_value_labels(self) -> None:
        self.lbl_brightness_val.setText(f"{self.edit.brightness:+.2f}")
        self.lbl_contrast_val.setText(f"{self.edit.contrast:.2f}")
        self.lbl_saturation_val.setText(f"{self.edit.saturation:.2f}")
        self.lbl_gamma_val.setText(f"{self.edit.gamma:.2f}")
        self.lbl_warmth_val.setText(f"{self.edit.warmth:+d}")

    def _apply_quick_crop(self, top: float, bottom: float, left: float, right: float) -> None:
        self.edit.crop_top_pct = top
        self.edit.crop_bottom_pct = bottom
        self.edit.crop_left_pct = left
        self.edit.crop_right_pct = right
        self._sync_ui_from_state()

    def _apply_crop_ratio(self, rw: int, rh: int) -> None:
        src_w, src_h = 1080, 1920
        if 0 <= self._selected_video_row < len(self.videos):
            v = self.videos[self._selected_video_row]
            src_w, src_h = max(2, v.width), max(2, v.height)
        target_ratio = rw / rh
        src_ratio = src_w / src_h
        if abs(src_ratio - target_ratio) < 0.01:
            self._apply_quick_crop(0.0, 0.0, 0.0, 0.0)
        elif src_ratio > target_ratio:
            # Too wide -> crop left & right evenly
            keep_w_frac = target_ratio / src_ratio
            side_pct = round(((1.0 - keep_w_frac) / 2.0) * 100.0, 1)
            side_pct = min(45.0, max(0.0, side_pct))
            self._apply_quick_crop(0.0, 0.0, side_pct, side_pct)
        else:
            # Too tall -> crop top & bottom evenly
            keep_h_frac = src_ratio / target_ratio
            tb_pct = round(((1.0 - keep_h_frac) / 2.0) * 100.0, 1)
            tb_pct = min(45.0, max(0.0, tb_pct))
            self._apply_quick_crop(tb_pct, tb_pct, 0.0, 0.0)

    def _on_vid_resolution_changed(self) -> None:
        if self._updating_ui:
            return
        self.export.resolution_preset = self.cmb_vid_resolution.currentData() or "auto"
        self._sync_ui_from_state()

    def _on_export_aspect_changed(self) -> None:
        if self._updating_ui:
            return
        self.edit.aspect_ratio = self.cmb_exp_aspect.currentData() or "original"
        self._sync_ui_from_state()

    def _apply_color_preset(self, name: str) -> None:
        preset = COLOR_PRESETS.get(name, COLOR_PRESETS["Default"])
        for k, v in preset.items():
            if hasattr(self.edit, k):
                setattr(self.edit, k, v)
        self._sync_ui_from_state()

    def _on_edit_changed(self) -> None:
        if self._updating_ui:
            return
        self.edit.aspect_ratio = self.cmb_aspect.currentData() or "original"
        self.edit.fit_mode = self.cmb_fit.currentText()
        self.edit.pad_color = self.btn_pad_color.color()
        self.edit.crop_top_pct = self.spin_crop_top.value()
        self.edit.crop_bottom_pct = self.spin_crop_bottom.value()
        self.edit.crop_left_pct = self.spin_crop_left.value()
        self.edit.crop_right_pct = self.spin_crop_right.value()
        self.edit.brightness = self.sld_brightness.value() / 100.0
        self.edit.contrast = self.sld_contrast.value() / 100.0
        self.edit.saturation = self.sld_saturation.value() / 100.0
        self.edit.gamma = self.sld_gamma.value() / 100.0
        self.edit.warmth = self.sld_warmth.value()
        self._update_color_value_labels()
        self.edit.trim_start_sec = self.spin_trim_start.value()
        self.edit.trim_end_cut_sec = self.spin_trim_end.value()
        self.edit.speed = self.spin_speed.value()
        self.edit.volume_pct = self.spin_volume.value()
        self.edit.watermark_path = self.txt_wm_path.text().strip()
        self.edit.watermark_pos = self.cmb_wm_pos.currentText()
        self.edit.watermark_size_pct = self.spin_wm_size.value()
        self.edit.watermark_opacity = self.spin_wm_op.value()
        self.edit.bgm_path = self.txt_bgm_path.text().strip()
        self.edit.bgm_volume_pct = self.spin_bgm_vol.value()
        self.edit.voiceover_path = self.txt_vo_path.text().strip()
        self.edit.voiceover_volume_pct = self.spin_vo_vol.value()

        # Keep Export aspect combo synced without recursion
        self._updating_ui = True
        idx_ea = self.cmb_exp_aspect.findData(self.edit.aspect_ratio)
        if idx_ea >= 0:
            self.cmb_exp_aspect.setCurrentIndex(idx_ea)
        self._updating_ui = False
        self._sync_player_audio_speed()
        self._refresh_preview()

    def _on_export_changed(self) -> None:
        if self._updating_ui:
            return
        self.export.output_dir = self.txt_out_dir.text().strip()
        self.export.filename_suffix = self.txt_suffix.text()
        self.export.resolution_preset = self.cmb_resolution.currentData() or "auto"
        self.export.custom_width = self.spin_custom_w.value()
        self.export.custom_height = self.spin_custom_h.value()
        self.export_form.setRowVisible(self.custom_size_row_widget, self.export.resolution_preset == "custom")
        self.export.encoder = self.cmb_encoder.currentText()
        self.export.quality = self.cmb_quality.currentText()
        self.export.fps_mode = self.cmb_fps.currentText()
        self.export.overwrite = self.chk_overwrite.isChecked()

        # Keep Video tab resolution combo synced
        self._updating_ui = True
        idx_vr = self.cmb_vid_resolution.findData(self.export.resolution_preset)
        if idx_vr >= 0:
            self.cmb_vid_resolution.setCurrentIndex(idx_vr)
        self._updating_ui = False
        self._sync_player_audio_speed()
        self._refresh_preview()

    def _on_preview_layer_selected(self, seg_idx: int) -> None:
        segs = self._active_segments()
        if not (0 <= seg_idx < len(segs)):
            return
        self._selected_segment_idx = seg_idx
        self.list_segments.setCurrentRow(seg_idx)

    def _on_preview_dragged(self, seg_idx: int, x_pct: float, y_pct: float) -> None:
        segs = self._active_segments()
        if not (0 <= seg_idx < len(segs)):
            return
        self._selected_segment_idx = seg_idx
        seg = segs[seg_idx]
        if len(segs) <= 1:
            self.style.x_pct = x_pct
            self.style.y_pct = y_pct
        else:
            seg.x_pct = x_pct
            seg.y_pct = y_pct

        self._updating_ui = True
        self.spin_x_pct.setValue(x_pct)
        self.spin_y_pct.setValue(y_pct)
        self.list_segments.setCurrentRow(seg_idx)
        row_item = self.list_segments.item(seg_idx)
        if row_item:
            row_item.setText(self._format_segment_row(seg_idx, seg))
        self._updating_ui = False
        self._refresh_preview()

    def _quick_snap_pos(self, xp: float | None, yp: float | None) -> None:
        segs, idx, seg = self._current_segment()
        if len(segs) <= 1:
            if xp is not None:
                self.style.x_pct = xp
            if yp is not None:
                self.style.y_pct = yp
        else:
            if xp is not None:
                seg.x_pct = xp
            elif seg.x_pct is None:
                seg.x_pct = self.style.x_pct
            if yp is not None:
                seg.y_pct = yp
            elif seg.y_pct is None:
                seg.y_pct = self.style.y_pct
        row_item = self.list_segments.item(idx)
        if row_item:
            row_item.setText(self._format_segment_row(idx, seg))
        self._sync_style_ui_from_segment()
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        segs, active_idx, active_seg = self._current_segment()
        t_cur = self._current_scrub_seconds()
        total_dur = 9999.0
        src_w, src_h = 1080, 1920
        if 0 <= self._selected_video_row < len(self.videos):
            v = self.videos[self._selected_video_row]
            src_w, src_h = v.width, v.height
            total_dur = v.duration if v.duration > 0 else 9999.0

        cropped_w, cropped_h = compute_cropped_dimensions(src_w, src_h, self.edit)
        out_w, out_h = compute_output_dimensions(
            cropped_w,
            cropped_h,
            self.edit.aspect_ratio,
            self.export.resolution_preset,
            self.export.custom_width,
            self.export.custom_height,
        )
        self.lbl_video_info.setText(f"{out_w} × {out_h}  ({self.edit.aspect_ratio} • {self.export.resolution_preset})")
        self.lbl_crop_dims.setText(f"ក្រោយ Crop: {cropped_w} × {cropped_h} px" if self.lang == "km" else f"After Crop: {cropped_w} × {cropped_h} px")
        self.lbl_export_dims.setText(f"ទំហំនាំចេញ: {out_w} × {out_h} px" if self.lang == "km" else f"Export Size: {out_w} × {out_h} px")

        # Show all visible caption layers at scrubbed timestamp; when paused also preview active box
        layers: list[tuple[int, str, CaptionStyle]] = []
        included_active = False
        for i, s in enumerate(segs):
            if s.is_visible_at(t_cur, total_dur):
                layers.append((i, s.text, resolve_segment_style(self.style, s)))
                if i == active_idx:
                    included_active = True

        is_playing = self.media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        if not is_playing and not included_active and active_seg.text.strip():
            layers.append((active_idx, active_seg.text, resolve_segment_style(self.style, active_seg)))

        self.preview_widget.set_state(layers, active_idx, self.edit, self.export)

    # ------------------------------------------------------------------ File Pickers & Templates
    def _browse_watermark(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Select Logo / Watermark", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if p:
            self.txt_wm_path.setText(p)
            self._on_edit_changed()

    def _browse_bgm(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Select Background Music", "", "Audio (*.mp3 *.wav *.aac *.m4a *.ogg)")
        if p:
            self.txt_bgm_path.setText(p)
            self._on_edit_changed()

    def _browse_voiceover(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Select Voiceover Audio", "", "Audio (*.wav *.mp3 *.aac *.m4a *.ogg)")
        if p:
            self.txt_vo_path.setText(p)
            self._on_edit_changed()

    def _send_caption_to_voice_tab(self) -> None:
        segs = self._active_segments()
        txt = "\n".join(s.text.strip() for s in segs if s.text.strip())
        if txt:
            self.voice_tab.set_caption_text(txt)

    def _on_voiceover_selected(self, wav_path: str, vol_pct: int) -> None:
        if not wav_path:
            return
        self.edit.voiceover_path = wav_path
        self.edit.voiceover_volume_pct = vol_pct
        self._sync_ui_from_state()
        self.lbl_status.setText(f"បានដាក់សម្លេង Voiceover: {Path(wav_path).name}")

    def _start_batch_voice_clone(self, cfg: dict) -> None:
        if not self.videos:
            QMessageBox.information(self, "ONC Caption Studio", "សូមបន្ថែមវីដេអូចូលបញ្ជីជាមុនសិន!")
            return
        if self._batch_voice_worker and self._batch_voice_worker.isRunning():
            return

        import tempfile
        import uuid

        out_dir = Path(tempfile.gettempdir()) / f"onc_batch_vo_{uuid.uuid4().hex[:6]}"
        out_dir.mkdir(parents=True, exist_ok=True)
        jobs: list[VoiceJobItem] = []
        for idx, item in enumerate(self.videos):
            segs = item.custom_segments if (self.caption_mode == "per_video" or item.use_custom_caption) else self.shared_segments
            txt = " ".join(s.text.strip() for s in segs if s.text.strip())
            if not txt:
                continue
            jobs.append(
                VoiceJobItem(
                    text=txt,
                    output_wav=str(out_dir / f"vo_{idx}.wav"),
                    reference_wav_path=cfg["reference_wav_path"],
                    prompt_wav_path=cfg["prompt_wav_path"],
                    prompt_text=cfg["prompt_text"],
                    style_prompt=cfg.get("style_prompt", ""),
                    cfg_value=cfg["cfg_value"],
                    inference_timesteps=cfg["inference_timesteps"],
                    tag=str(idx),
                )
            )
        if not jobs:
            QMessageBox.information(self, "VoxCPM2", "មិនមានអត្ថបទ Caption សម្រាប់ Clone ទេ!")
            return

        self.edit.voiceover_volume_pct = cfg.get("vo_volume_pct", 120)
        self.voice_tab.btn_batch_clone.setEnabled(False)
        self.voice_tab.btn_generate.setEnabled(False)
        self.voice_tab.style_carousel.set_boost(True)
        self.lbl_status.setText(f"កំពុង Clone សម្លេងខ្មែរសម្រាប់ {len(jobs)} វីដេអូ...")

        self._batch_voice_worker = VoiceCloneWorker(jobs, parent=self)
        self._batch_voice_worker.status_update.connect(self.voice_tab.lbl_gen_status.setText)
        self._batch_voice_worker.finished_clone.connect(self._on_batch_voice_clone_done)
        self._batch_voice_worker.start()

    def _on_batch_voice_clone_done(self, ok: bool, payload: object) -> None:
        self.voice_tab.btn_batch_clone.setEnabled(True)
        self.voice_tab.btn_generate.setEnabled(True)
        self.voice_tab.style_carousel.set_boost(False)
        if not ok:
            QMessageBox.warning(self, "Batch Voice Clone Error", str(payload))
            return
        results = payload if isinstance(payload, list) else []
        assigned = 0
        for res in results:
            try:
                ridx = int(res.get("tag", -1))
                wpath = str(res.get("output_wav", ""))
                if 0 <= ridx < len(self.videos) and wpath:
                    self.videos[ridx].custom_voiceover_path = wpath
                    assigned += 1
            except Exception:
                continue
        self._refresh_queue_table()
        msg = f"បាន Clone សម្លេងខ្មែរចូល {assigned} វីដេអូរួចរាល់! អាចចុច Export បានភ្លាម។"
        self.voice_tab.lbl_gen_status.setText(msg)
        self.lbl_status.setText(msg)
        QMessageBox.information(self, "VoxCPM2 Batch Clone", msg)

    def _browse_out_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Select Output Folder")
        if d:
            self.txt_out_dir.setText(d)
            self._on_export_changed()

    def _save_template(self) -> None:
        p, _ = QFileDialog.getSaveFileName(self, "Save Template", "template.json", "JSON (*.json)")
        if not p:
            return
        tpl = ProjectTemplate(
            name=Path(p).stem,
            caption_mode=self.caption_mode,
            shared_segments=self.shared_segments,
            style=self.style,
            edit=self.edit,
            export=self.export,
        )
        tpl.save_json(p)
        self.lbl_status.setText(f"Template saved: {Path(p).name}")

    def _load_template(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Load Template", "", "JSON (*.json)")
        if not p:
            return
        try:
            tpl = ProjectTemplate.load_json(p)
            self.caption_mode = tpl.caption_mode
            self.shared_segments = tpl.shared_segments
            self.style = tpl.style
            self.edit = tpl.edit
            self.export = tpl.export
            self._selected_segment_idx = 0
            self._sync_ui_from_state()
            self.lbl_status.setText(f"Loaded template: {Path(p).name}")
        except Exception as exc:
            QMessageBox.critical(self, "Template Error", str(exc))

    def _open_output_folder(self) -> None:
        if self.export.output_dir.strip():
            target = Path(self.export.output_dir)
        elif self.videos:
            target = Path(self.videos[0].path).parent / "output_captioned"
        else:
            target = Path.cwd()
        target.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(target))
        else:
            subprocess.Popen(["xdg-open", str(target)])

    # ------------------------------------------------------------------ Batch Export Execution
    def _set_export_buttons_enabled(self, enabled: bool) -> None:
        self.btn_start_batch.setEnabled(enabled)
        self.btn_start_selected.setEnabled(enabled)
        self.btn_start_current.setEnabled(enabled)

    def _start_batch_export(self, mode: str = "all") -> None:
        if not self.videos:
            QMessageBox.information(self, "ONC Caption Studio", "Please add at least one video first.")
            return
        if self._worker is not None and self._worker.isRunning():
            return

        # Release media player lock before FFmpeg batch export
        self.media_player.stop()
        self.media_player.setSource(QUrl())

        if mode == "current":
            row = self._selected_video_row if 0 <= self._selected_video_row < len(self.videos) else 0
            target_indices = [row]
        elif mode == "checked":
            target_indices = [idx for idx, item in enumerate(self.videos) if item.selected]
            if not target_indices:
                QMessageBox.information(
                    self,
                    "ONC Caption Studio",
                    "សូម Tick ជ្រើសរើសយ៉ាងហោចណាស់វីដេអូ ១ ជាមុនសិន!"
                    if self.lang == "km"
                    else "Please check/select at least one video first.",
                )
                return
        else:
            target_indices = list(range(len(self.videos)))

        for idx in target_indices:
            item = self.videos[idx]
            item.status = "pending"
            item.progress = 0
            item.error_message = ""
        self._refresh_queue_table()

        self._batch_total_count = len(target_indices)
        self._batch_done_count = 0
        self.progress_batch.setValue(0)
        self._set_export_buttons_enabled(False)
        self.btn_cancel_batch.setEnabled(True)

        items_snapshot = [(idx, copy.deepcopy(self.videos[idx])) for idx in target_indices]
        self._worker = BatchExportWorker(
            items=items_snapshot,
            caption_mode=self.caption_mode,
            shared_segments=copy.deepcopy(self.shared_segments),
            style=copy.deepcopy(self.style),
            edit=copy.deepcopy(self.edit),
            export=copy.deepcopy(self.export),
            parent=self,
        )
        self._worker.status_message.connect(self.lbl_status.setText)
        self._worker.item_started.connect(self._on_worker_item_started)
        self._worker.item_progress.connect(self._on_worker_item_progress)
        self._worker.item_finished.connect(self._on_worker_item_finished)
        self._worker.batch_finished.connect(self._on_worker_batch_finished)
        self._worker.start()

    def _cancel_batch_export(self) -> None:
        if self._worker is not None:
            self._worker.request_cancel()
            self.btn_cancel_batch.setEnabled(False)
            self.lbl_status.setText("Cancelling...")

    def _on_worker_item_started(self, row_idx: int) -> None:
        if 0 <= row_idx < len(self.videos):
            self.videos[row_idx].status = "processing"
            self.videos[row_idx].progress = 0
            self._refresh_queue_row_status(row_idx)
            cur_num = self._batch_done_count + 1
            total = max(1, self._batch_total_count)
            self.lbl_status.setText(f"Rendering ({cur_num}/{total}): {self.videos[row_idx].filename}")

    def _on_worker_item_progress(self, row_idx: int, pct: int) -> None:
        if 0 <= row_idx < len(self.videos):
            self.videos[row_idx].progress = pct
            self._refresh_queue_row_status(row_idx)
            total = max(1, self._batch_total_count)
            overall = int(((self._batch_done_count + (pct / 100.0)) / total) * 100)
            self.progress_batch.setValue(min(99, overall))

    def _on_worker_item_finished(self, row_idx: int, success: bool, msg: str) -> None:
        self._batch_done_count += 1
        if 0 <= row_idx < len(self.videos):
            item = self.videos[row_idx]
            if success:
                item.status = "done"
                item.progress = 100
                item.output_path = msg
            elif msg == "Cancelled":
                item.status = "cancelled"
            else:
                item.status = "error"
                item.error_message = msg
            self._refresh_queue_row_status(row_idx)

    def _refresh_queue_row_status(self, row_idx: int) -> None:
        item = self.videos[row_idx]
        stat_it = self.tbl_queue.item(row_idx, 2)
        if not stat_it:
            return
        stat_it.setText(self._format_item_status(item))
        if item.status == "done":
            stat_it.setForeground(QColor("#34d399"))
        elif item.status == "error":
            stat_it.setForeground(QColor("#f87171"))
            stat_it.setToolTip(item.error_message)
        elif item.status == "processing":
            stat_it.setForeground(QColor("#818cf8"))

    def _on_worker_batch_finished(self, ok_count: int, err_count: int, cancelled: bool) -> None:
        self._set_export_buttons_enabled(True)
        self.btn_cancel_batch.setEnabled(False)
        if not cancelled:
            self.progress_batch.setValue(100)
        summary = (
            f"បានបញ្ឈប់ — រួចរាល់ {ok_count}, បញ្ហា {err_count}"
            if cancelled
            else f"រួចរាល់ទាំងអស់! ជោគជ័យ: {ok_count}, បញ្ហា: {err_count}"
        )
        self.lbl_status.setText(summary)
        if ok_count > 0 and not cancelled:
            QMessageBox.information(self, "ONC Caption Studio", summary)
        elif err_count > 0:
            first_err = next((v.error_message for v in self.videos if v.error_message), "")
            QMessageBox.warning(self, "ONC Caption Studio", f"{summary}\n\n{first_err[:500]}")

    def closeEvent(self, event: QCloseEvent) -> None:
        self.media_player.stop()
        self.media_player.setSource(QUrl())
        self.voice_tab.shutdown()
        if self._batch_voice_worker is not None and self._batch_voice_worker.isRunning():
            self._batch_voice_worker.request_cancel()
            self._batch_voice_worker.wait(2000)
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_cancel()
            self._worker.wait(4000)
        if self._enc_thread.isRunning():
            self._enc_thread.wait(3000)
        if self._frame_thread is not None and self._frame_thread.isRunning():
            self._frame_thread.wait(2000)
        if self._startup_update_worker is not None and self._startup_update_worker.isRunning():
            self._startup_update_worker.wait(2000)
        super().closeEvent(event)
