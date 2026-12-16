"""Color-coded modern studio stylesheet using AKbalthom Freedom Plus across the entire UI."""

from PySide6.QtGui import QColor, QPalette


def build_dark_palette() -> QPalette:
    """Return a dark QPalette so Fusion popups (ComboBox lists, menus) never flash white."""
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#0d1017"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#eef2f9"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#131926"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#182032"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#171c28"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#f8fafc"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#f8fafc"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#1e2536"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#f1f5f9"))
    pal.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#6366f1"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#64748b"))
    return pal


DARK_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #0d1017;
    color: #eef2f9;
    font-family: "AKbalthom Freedom Plus", "Khmer OS Siemreap", "Segoe UI", sans-serif;
    font-size: 13px;
}

QWidget {
    color: #eef2f9;
    font-family: "AKbalthom Freedom Plus", "Khmer OS Siemreap", "Segoe UI", sans-serif;
}

/* Fix QScrollArea & Viewport white background */
QScrollArea {
    background-color: #131722;
    border: none;
}
QWidget#ScrollViewport, QWidget#ScrollContent {
    background-color: #131722;
}

/* Main Panel Cards */
QFrame#Card {
    background-color: #151924;
    border: 1px solid #262e40;
    border-radius: 12px;
}

QFrame#TopBarCard {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #171c2b, stop:0.5 #1b2136, stop:1 #161d2e);
    border: 1px solid #2b3550;
    border-radius: 12px;
}

QFrame#QueueCard {
    background-color: #141923;
    border: 1px solid #24324a;
    border-top: 3px solid #0ea5e9;
    border-radius: 12px;
}

QFrame#PreviewCard {
    background-color: #141824;
    border: 1px solid #2c2d4d;
    border-top: 3px solid #6366f1;
    border-radius: 12px;
}

/* Modern Color-Coded Section Cards (replaces clipped QGroupBox titles) */
QFrame#SectionBlue, QFrame#SectionPurple, QFrame#SectionPink,
QFrame#SectionAmber, QFrame#SectionTeal, QFrame#SectionRose, QFrame#SectionGreen {
    background-color: #181e2c;
    border: 1px solid #28324a;
    border-radius: 10px;
}
QFrame#SectionBlue   { border-left: 4px solid #38bdf8; }
QFrame#SectionPurple { border-left: 4px solid #a855f7; }
QFrame#SectionPink   { border-left: 4px solid #ec4899; }
QFrame#SectionAmber  { border-left: 4px solid #f59e0b; }
QFrame#SectionTeal   { border-left: 4px solid #14b8a6; }
QFrame#SectionRose   { border-left: 4px solid #f43f5e; }
QFrame#SectionGreen  { border-left: 4px solid #10b981; }

QLabel#SectionTitle {
    font-size: 14px;
    font-weight: normal;
    color: #ffffff;
}

QLabel#QueueTitle {
    font-size: 14px;
    color: #38bdf8;
}

QLabel#PreviewTitle {
    font-size: 14px;
    color: #a5b4fc;
}

QLabel#MutedLabel {
    color: #94a3b8;
    font-size: 12px;
}

/* Color-Coded Action Buttons */
QPushButton {
    background-color: #22293a;
    border: 1px solid #333d54;
    border-radius: 8px;
    padding: 6px 12px;
    color: #f1f5f9;
}

QPushButton:hover {
    background-color: #2b344a;
    border-color: #4b5978;
}

QPushButton:pressed {
    background-color: #1a1f2d;
}

QPushButton:disabled {
    background-color: #181c26;
    color: #556075;
    border-color: #232938;
}

QPushButton#PrimaryBtn {
    background-color: #6366f1;
    border: 1px solid #818cf8;
    color: #ffffff;
    padding: 8px 14px;
    font-size: 13px;
}
QPushButton#PrimaryBtn:hover { background-color: #7275f5; }

QPushButton#InfoBtn {
    background-color: #0284c7;
    border: 1px solid #38bdf8;
    color: #ffffff;
    padding: 7px 12px;
}
QPushButton#InfoBtn:hover { background-color: #0ea5e9; }

QPushButton#SuccessBtn {
    background-color: #059669;
    border: 1px solid #34d399;
    color: #ffffff;
    padding: 7px 12px;
}
QPushButton#SuccessBtn:hover { background-color: #10b981; }

QPushButton#PurpleBtn {
    background-color: #7c3aed;
    border: 1px solid #a78bfa;
    color: #ffffff;
    padding: 6px 11px;
}
QPushButton#PurpleBtn:hover { background-color: #8b5cf6; }

QPushButton#WarningBtn {
    background-color: #b45309;
    border: 1px solid #f59e0b;
    color: #ffffff;
    padding: 6px 11px;
}
QPushButton#WarningBtn:hover { background-color: #d97706; }

QPushButton#DangerBtn {
    background-color: #b91c1c;
    border: 1px solid #f87171;
    color: #ffffff;
    padding: 7px 12px;
}
QPushButton#DangerBtn:hover { background-color: #dc2626; }

QPushButton#DangerSoftBtn {
    background-color: #2a1820;
    border: 1px solid #881337;
    color: #fda4af;
}
QPushButton#DangerSoftBtn:hover {
    background-color: #3f1d2b;
    border-color: #f43f5e;
}

QPushButton#TealSoftBtn {
    background-color: #14282b;
    border: 1px solid #0f766e;
    color: #5eead4;
    font-size: 12px;
    padding: 6px 10px;
}
QPushButton#TealSoftBtn:hover {
    background-color: #1a373b;
    border-color: #14b8a6;
}

QPushButton#PresetBtn {
    background-color: #1e2536;
    border: 1px solid #313b54;
    border-radius: 7px;
    padding: 5px 9px;
    font-size: 12px;
}
QPushButton#PresetBtn:hover {
    border-color: #818cf8;
    background-color: #273047;
}

/* Inputs & SpinBoxes */
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: #10141d;
    border: 1px solid #2d374e;
    border-radius: 7px;
    padding: 5px 8px;
    color: #f8fafc;
    selection-background-color: #6366f1;
}

QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {
    background-color: #1e2638;
    border-left: 1px solid #2d374e;
    width: 18px;
}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {
    background-color: #2c3852;
}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border-color: #38bdf8;
}

QRadioButton, QCheckBox {
    spacing: 8px;
    padding: 2px 0px;
}
QRadioButton::indicator, QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1.5px solid #64748b;
    background-color: #10141d;
}
QRadioButton::indicator {
    border-radius: 9px;
}
QCheckBox::indicator {
    border-radius: 4px;
}
QRadioButton::indicator:checked {
    border: 2px solid #38bdf8;
    background-color: #38bdf8;
}
QCheckBox::indicator:checked {
    border: 2px solid #10b981;
    background-color: #10b981;
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 26px;
    border-left: 1px solid #2d374e;
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
    background-color: #192133;
}
QComboBox::drop-down:hover {
    background-color: #25314d;
}
QComboBox::down-arrow {
    width: 0px;
    height: 0px;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid #38bdf8;
    margin-top: 2px;
}

QComboBox QAbstractItemView {
    background-color: #131926;
    border: 1.5px solid #38bdf8;
    border-radius: 8px;
    padding: 4px;
    outline: 0;
    selection-background-color: #4f46e5;
    selection-color: #ffffff;
    color: #f8fafc;
}
QComboBox QAbstractItemView::item {
    background-color: #131926;
    color: #f8fafc;
    min-height: 28px;
    padding: 4px 10px;
    border-radius: 5px;
}
QComboBox QAbstractItemView::item:hover {
    background-color: #253352;
    color: #ffffff;
}
QComboBox QAbstractItemView::item:selected {
    background-color: #4f46e5;
    color: #ffffff;
}
QComboBoxPrivateContainer {
    background-color: #131926;
    border: 1.5px solid #38bdf8;
    border-radius: 0px;
}

/* Tabs */
QTabWidget::pane {
    border: 1px solid #273045;
    border-radius: 11px;
    background-color: #131722;
    top: -1px;
}

QTabBar::tab {
    background-color: #121620;
    border: 1px solid #252e42;
    border-bottom: none;
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
    padding: 9px 15px;
    margin-right: 4px;
    color: #94a3b8;
}

QTabBar::tab:hover {
    color: #e2e8f0;
    background-color: #181e2c;
}

QTabBar::tab:selected {
    background-color: #131722;
    color: #ffffff;
    border-top: 3px solid #38bdf8;
}

/* Tables & Lists */
QTableWidget, QListWidget {
    background-color: #10141d;
    border: 1px solid #242d40;
    border-radius: 9px;
    gridline-color: #1c2233;
    outline: 0;
}

QTableWidget::item:selected, QListWidget::item:selected {
    background-color: #263152;
    color: #ffffff;
}

QHeaderView::section {
    background-color: #182030;
    color: #93c5fd;
    padding: 6px;
    border: none;
    border-bottom: 1px solid #26314a;
}

QSlider::groove:horizontal {
    height: 6px;
    background: #262f44;
    border-radius: 3px;
}

QSlider::handle:horizontal {
    background: #38bdf8;
    width: 15px;
    height: 15px;
    margin: -5px 0;
    border-radius: 7px;
}

QProgressBar {
    background-color: #10141d;
    border: 1px solid #283248;
    border-radius: 7px;
    text-align: center;
    color: #ffffff;
    height: 20px;
}

QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0ea5e9, stop:0.5 #6366f1, stop:1 #10b981);
    border-radius: 6px;
}

QScrollBar:vertical {
    background: #10141d;
    width: 9px;
    border-radius: 4px;
}

QScrollBar::handle:vertical {
    background: #33415c;
    border-radius: 4px;
    min-height: 24px;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
"""
