"""Settings, One-Click Update Checker, and About Dialog for ONC Caption Studio."""

from __future__ import annotations

import os
import subprocess
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app import __author__, __version__, __version_label__
from app.settings_manager import AppSettings, save_app_settings
from app.updater import UpdateCheckWorker, UpdateDownloadWorker, UpdateInfo


class SettingsDialog(QDialog):
    """Tabbed Settings dialog covering General preferences, Updates, and About."""

    settings_saved = Signal(AppSettings)

    def __init__(
        self,
        settings: AppSettings,
        available_fonts: list[str],
        available_encoders: list[str],
        icon_path: Path | None = None,
        initial_tab: int = 0,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.available_fonts = available_fonts
        self.available_encoders = available_encoders
        self.icon_path = icon_path

        self._check_worker: UpdateCheckWorker | None = None
        self._dl_worker: UpdateDownloadWorker | None = None
        self._pending_update: UpdateInfo | None = None

        self.setWindowTitle(
            "ការកំណត់ និងពិនិត្យ Update — ONC Caption Studio"
            if settings.language == "km"
            else "Settings & Updates — ONC Caption Studio"
        )
        self.resize(560, 460)
        self._build_ui(initial_tab)

    def _build_ui(self, initial_tab: int) -> None:
        km = self.settings.language == "km"
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_general_tab(km), "ការកំណត់ (Settings)" if km else "General Settings")
        self.tabs.addTab(self._build_update_tab(km), "ពិនិត្យ Update" if km else "Check Updates")
        self.tabs.addTab(self._build_about_tab(km), "អំពីកម្មវិធី (About)" if km else "About")
        self.tabs.setCurrentIndex(max(0, min(2, initial_tab)))
        root.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        footer.addStretch()
        self.btn_close = QPushButton("បិទ" if km else "Close")
        self.btn_close.clicked.connect(self.reject)
        self.btn_save = QPushButton("រក្សាទុកការកំណត់" if km else "Save Settings")
        self.btn_save.setObjectName("PrimaryBtn")
        self.btn_save.clicked.connect(self._save_and_close)
        footer.addWidget(self.btn_close)
        footer.addWidget(self.btn_save)
        root.addLayout(footer)

    def _build_general_tab(self, km: bool) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setContentsMargins(16, 18, 16, 16)
        form.setSpacing(12)

        self.cmb_lang = QComboBox()
        self.cmb_lang.addItem("ភាសាខ្មែរ (Khmer)", "km")
        self.cmb_lang.addItem("English", "en")
        idx_l = self.cmb_lang.findData(self.settings.language)
        if idx_l >= 0:
            self.cmb_lang.setCurrentIndex(idx_l)
        form.addRow("ភាសា (Language):" if km else "Language:", self.cmb_lang)

        self.cmb_def_font = QComboBox()
        self.cmb_def_font.addItems(self.available_fonts or ["AKbalthom Freedom Plus"])
        if self.cmb_def_font.findText(self.settings.default_font) >= 0:
            self.cmb_def_font.setCurrentText(self.settings.default_font)
        form.addRow("Font លំនាំដើម:" if km else "Default Font:", self.cmb_def_font)

        out_row = QHBoxLayout()
        self.txt_def_out = QLineEdit(self.settings.default_output_dir)
        self.txt_def_out.setPlaceholderText("(Auto: source/output_captioned)")
        btn_browse_out = QPushButton("...")
        btn_browse_out.setFixedWidth(36)
        btn_browse_out.clicked.connect(self._browse_default_out)
        out_row.addWidget(self.txt_def_out, 1)
        out_row.addWidget(btn_browse_out)
        form.addRow("Folder រក្សាទុកលំនាំដើម:" if km else "Default Output Folder:", out_row)

        self.cmb_def_enc = QComboBox()
        encs = ["auto"] + [e for e in self.available_encoders if e != "auto"]
        self.cmb_def_enc.addItems(encs)
        if self.cmb_def_enc.findText(self.settings.default_encoder) >= 0:
            self.cmb_def_enc.setCurrentText(self.settings.default_encoder)
        form.addRow("Encoder លំនាំដើម:" if km else "Default Encoder:", self.cmb_def_enc)

        self.chk_auto_update = QCheckBox(
            "ពិនិត្យ Update ដោយស្វ័យប្រវត្តិពេលបើកកម្មវិធី"
            if km
            else "Automatically check for updates on startup"
        )
        self.chk_auto_update.setChecked(self.settings.auto_check_updates)
        form.addRow("", self.chk_auto_update)

        return w

    def _build_update_tab(self, km: bool) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 18, 16, 16)
        lay.setSpacing(12)

        ver_card = QFrame()
        ver_card.setObjectName("Card")
        ver_card.setStyleSheet(
            "QFrame#Card { background-color: #162033; border: 1.5px solid #0ea5e9; border-radius: 10px; }"
        )
        vlay = QHBoxLayout(ver_card)
        vlay.setContentsMargins(14, 12, 14, 12)
        lbl_cur = QLabel(__version_label__)
        lbl_cur.setStyleSheet("font-size: 14px; color: #38bdf8;")
        self.lbl_last_checked = QLabel(
            f"ពិនិត្យចុងក្រោយ: {self.settings.last_checked_at or '-'}"
            if km
            else f"Last checked: {self.settings.last_checked_at or '-'}"
        )
        self.lbl_last_checked.setObjectName("MutedLabel")
        vlay.addWidget(lbl_cur)
        vlay.addStretch()
        vlay.addWidget(self.lbl_last_checked)
        lay.addWidget(ver_card)

        btn_row = QHBoxLayout()
        self.btn_check_update = QPushButton("ពិនិត្យ Update ឥឡូវនេះ" if km else "Check for Updates")
        self.btn_check_update.setObjectName("InfoBtn")
        self.btn_check_update.setMinimumHeight(40)
        self.btn_check_update.clicked.connect(self._start_check_update)

        self.btn_install_update = QPushButton("ទាញយក និងតម្លើងជំនាន់ថ្មី" if km else "Install New Version")
        self.btn_install_update.setObjectName("SuccessBtn")
        self.btn_install_update.setMinimumHeight(40)
        self.btn_install_update.setEnabled(False)
        self.btn_install_update.clicked.connect(self._start_download_update)
        btn_row.addWidget(self.btn_check_update)
        btn_row.addWidget(self.btn_install_update)
        lay.addLayout(btn_row)

        self.lbl_update_status = QLabel(
            "ចុច 'ពិនិត្យ Update ឥឡូវនេះ' ដើម្បីស្វែងរកជំនាន់ថ្មីដោយស្វ័យប្រវត្តិ។"
            if km
            else "Click 'Check for Updates' to check automatically for a newer version."
        )
        self.lbl_update_status.setWordWrap(True)
        self.lbl_update_status.setStyleSheet("font-size: 13px; padding: 4px 2px;")
        lay.addWidget(self.lbl_update_status)

        self.progress_update = QProgressBar()
        self.progress_update.setValue(0)
        self.progress_update.setVisible(False)
        lay.addWidget(self.progress_update)

        self.txt_release_notes = QPlainTextEdit()
        self.txt_release_notes.setReadOnly(True)
        self.txt_release_notes.setPlaceholderText(
            "ព័ត៌មានអំពីជំនាន់ថ្មី (Release Notes) នឹងបង្ហាញនៅទីនេះ..."
            if km
            else "Release notes will appear here when an update is found..."
        )
        lay.addWidget(self.txt_release_notes, 1)
        return w

    def _build_about_tab(self, km: bool) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(20, 20, 20, 16)
        lay.setSpacing(10)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)

        if self.icon_path and self.icon_path.is_file():
            pix = QPixmap(str(self.icon_path)).scaled(
                76, 76, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            lbl_icon = QLabel()
            lbl_icon.setPixmap(pix)
            lbl_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(lbl_icon)

        lbl_name = QLabel("ONC Caption Studio")
        lbl_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_name.setStyleSheet("font-size: 20px; font-weight: bold; color: #a5b4fc;")
        lay.addWidget(lbl_name)

        lbl_ver = QLabel(__version_label__)
        lbl_ver.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_ver.setStyleSheet("font-size: 14px; font-weight: bold; color: #f8fafc;")
        lay.addWidget(lbl_ver)

        lbl_creator = QLabel(
            f"អ្នកបង្កើតកម្មវិធី (Developer): {__author__}"
            if km
            else f"Developer / Publisher: {__author__}"
        )
        lbl_creator.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_creator.setStyleSheet("color: #34d399; font-weight: bold;")
        lay.addWidget(lbl_creator)

        desc = QLabel(
            "កម្មវិធីកាត់តវីដេអូ និងសរសេរ Caption អក្សរខ្មែរលើវីដេអូម្ដងបានច្រើនវីដេអូ (Batch)\n"
            "• គាំទ្រពុម្ពអក្សរខ្មែរគ្រប់ប្រភេទ (AKbalthom Freedom Plus V1.10 រួមបញ្ចូលស្រាប់)\n"
            "• កាត់ក្បាល-កន្ទុយ, Crop តាមសមាមាត្រ, កែពណ៌វីដេអូ, ទំហំ 720p/1080p/2K/4K/Custom\n"
            "• អាចជ្រើសរើស Export ម្ដង ១ ឬ ទាំងអស់បាន\n"
            "• ដំណើរការដោយ PySide6 (Qt6 HarfBuzz) & FFmpeg"
            if km
            else "Batch Video Editor & Khmer Captioner for Windows\n"
            "• Full Khmer Unicode HarfBuzz shaping + AKbalthom Freedom Plus V1.10 bundled\n"
            "• Batch Captions, Trim, Crop, Color Grading, Watermark, BGM & 720p–4K Export\n"
            "• Powered by PySide6 & FFmpeg"
        )
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #cbd5e1; line-height: 1.5;")
        lay.addWidget(desc)

        btn_go_update = QPushButton("ពិនិត្យ Update ជំនាន់ថ្មី" if km else "Check for Updates")
        btn_go_update.setObjectName("InfoBtn")
        btn_go_update.clicked.connect(lambda: self.tabs.setCurrentIndex(1))
        lay.addSpacing(8)
        lay.addWidget(btn_go_update, 0, Qt.AlignmentFlag.AlignCenter)
        lay.addStretch()
        return w

    # ------------------------------------------------------------------ Actions
    def _browse_default_out(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Select Default Output Folder")
        if d:
            self.txt_def_out.setText(d)

    def _collect_settings(self) -> AppSettings:
        return AppSettings(
            language=self.cmb_lang.currentData() or "km",
            default_font=self.cmb_def_font.currentText() or "AKbalthom Freedom Plus",
            default_output_dir=self.txt_def_out.text().strip(),
            default_encoder=self.cmb_def_enc.currentText() or "auto",
            auto_check_updates=self.chk_auto_update.isChecked(),
            last_checked_at=self.settings.last_checked_at,
        )

    def _save_and_close(self) -> None:
        self.settings = self._collect_settings()
        save_app_settings(self.settings)
        self.settings_saved.emit(self.settings)
        self.accept()

    def _start_check_update(self) -> None:
        self.btn_check_update.setEnabled(False)
        self.btn_install_update.setEnabled(False)
        self._pending_update = None
        self.lbl_update_status.setStyleSheet("color: #38bdf8;")
        self.lbl_update_status.setText(
            "កំពុងពិនិត្យជំនាន់ថ្មី..." if self.settings.language == "km" else "Checking for updates..."
        )

        self._check_worker = UpdateCheckWorker(__version__, parent=self)
        self._check_worker.check_finished.connect(self._on_check_finished)
        self._check_worker.start()

    def _on_check_finished(self, ok: bool, has_update: bool, payload: object) -> None:
        self.btn_check_update.setEnabled(True)
        km = self.settings.language == "km"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.settings.last_checked_at = now_str
        self.lbl_last_checked.setText(
            f"ពិនិត្យចុងក្រោយ: {now_str}" if km else f"Last checked: {now_str}"
        )
        save_app_settings(self.settings)

        if not ok:
            self.lbl_update_status.setStyleSheet("color: #fbbf24;")
            if str(payload) == "NO_INTERNET":
                self.lbl_update_status.setText(
                    "មិនអាចភ្ជាប់អ៊ីនធឺណិតបានទេ — សូមពិនិត្យការតភ្ជាប់អ៊ីនធឺណិតរបស់បង។"
                    if km
                    else "Unable to connect to the internet to check for updates."
                )
            else:
                self.lbl_update_status.setText(f"Error: {payload}")
            return

        if has_update and isinstance(payload, UpdateInfo):
            self._pending_update = payload
            self.btn_install_update.setEnabled(True)
            self.lbl_update_status.setStyleSheet("color: #34d399; font-weight: bold;")
            self.lbl_update_status.setText(
                f"មានជំនាន់ថ្មី! v{payload.version} (ជំនាន់បច្ចុប្បន្ន v{__version__}) — ចុច 'ទាញយក និងតម្លើងជំនាន់ថ្មី' ខាងលើ!"
                if km
                else f"New update available: v{payload.version} (current: v{__version__})"
            )
            self.txt_release_notes.setPlainText(payload.notes or f"Version {payload.version}")
        else:
            self.lbl_update_status.setStyleSheet("color: #a5b4fc;")
            self.lbl_update_status.setText(
                f"អ្នកកំពុងប្រើជំនាន់ចុងក្រោយបំផុត (ជំនាន់ទី{__version__}) រួចហើយ!"
                if km
                else f"You are up to date (v{__version__})."
            )
            self.txt_release_notes.setPlainText(payload.notes if isinstance(payload, UpdateInfo) else "")

    def _start_download_update(self) -> None:
        if self._pending_update is None:
            return
        km = self.settings.language == "km"
        self.btn_check_update.setEnabled(False)
        self.btn_install_update.setEnabled(False)
        self.progress_update.setVisible(True)
        self.progress_update.setValue(0)
        self.lbl_update_status.setStyleSheet("color: #38bdf8;")
        self.lbl_update_status.setText("កំពុងទាញយកជំនាន់ថ្មី..." if km else "Downloading update installer...")

        self._dl_worker = UpdateDownloadWorker(self._pending_update, self)
        self._dl_worker.progress.connect(self.progress_update.setValue)
        self._dl_worker.download_finished.connect(self._on_download_finished)
        self._dl_worker.start()

    def _on_download_finished(self, ok: bool, result: str) -> None:
        self.btn_check_update.setEnabled(True)
        km = self.settings.language == "km"
        if not ok:
            self.btn_install_update.setEnabled(True)
            self.lbl_update_status.setStyleSheet("color: #f87171;")
            self.lbl_update_status.setText(f"Download failed: {result}")
            return

        self.lbl_update_status.setStyleSheet("color: #34d399; font-weight: bold;")
        self.lbl_update_status.setText(
            "ទាញយករួចរាល់! កំពុងបើកការតម្លើងជំនាន់ថ្មី..." if km else "Download complete! Launching installer..."
        )
        ans = QMessageBox.question(
            self,
            "ONC Caption Studio Update",
            (
                "ទាញយកជំនាន់ថ្មីរួចរាល់! តើបងចង់បិទកម្មវិធី ហើយតម្លើងជំនាន់ថ្មីឥឡូវនេះទេ?"
                if km
                else "Update downloaded! Close the app and install the new version now?"
            ),
        )
        if ans == QMessageBox.StandardButton.Yes:
            if os.name == "nt":
                subprocess.Popen([result], shell=False)
            else:
                subprocess.Popen(["xdg-open", result])
            QApplication.quit()
        else:
            self.btn_install_update.setEnabled(True)

    def closeEvent(self, event) -> None:
        if self._check_worker and self._check_worker.isRunning():
            self._check_worker.wait(2000)
        if self._dl_worker and self._dl_worker.isRunning():
            self._dl_worker.request_cancel()
            self._dl_worker.wait(2000)
        super().closeEvent(event)
