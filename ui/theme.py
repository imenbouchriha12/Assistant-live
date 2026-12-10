"""Premium dark theme: palette plus Qt stylesheet."""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

COLORS = {
    "BG": "#0B0E14",
    "SIDEBAR": "#0E121A",
    "SURFACE": "#131822",
    "SURFACE_ALT": "#171D2A",
    "CARD_HOVER": "#1C2433",
    "INPUT": "#0D1118",
    "BORDER": "#242C3C",
    "BORDER_STRONG": "#313B50",
    "TEXT": "#E9EDF5",
    "TEXT_SOFT": "#C6CEDD",
    "MUTED": "#8892A6",
    "FAINT": "#5A6478",
    "ACCENT": "#6D5EF8",
    "ACCENT_HOVER": "#8375FF",
    "ACCENT_PRESSED": "#5A4CE0",
    "ACCENT_SOFT": "#262149",
    "ACCENT_TEXT": "#C9C2FF",
    "CYAN": "#22D3EE",
    "SUCCESS": "#34D399",
    "WARNING": "#FBBF24",
    "DANGER": "#F87171",
}

_QSS_TEMPLATE = """
* {
    outline: none;
}
QWidget {
    color: $TEXT;
    font-family: "Segoe UI";
    font-size: 13px;
}
QMainWindow, QWidget#RootBg, QDialog {
    background-color: $BG;
}
QWidget#Transparent, QWidget#ChatContainer, QWidget#SegmentContainer {
    background: transparent;
}
QScrollArea {
    background: transparent;
    border: none;
}
QScrollArea > QWidget > QWidget {
    background: transparent;
}

/* ---------- Sidebar ---------- */
QFrame#Sidebar {
    background-color: $SIDEBAR;
    border-right: 1px solid $BORDER;
}
QLabel#LogoTitle {
    font-size: 15px;
    font-weight: 700;
    color: $TEXT;
}
QLabel#LogoSubtitle {
    font-size: 11px;
    color: $MUTED;
}
QToolButton#NavButton {
    text-align: left;
    padding: 9px 12px;
    border-radius: 10px;
    border: none;
    background: transparent;
    color: $MUTED;
    font-size: 13px;
    font-weight: 500;
}
QToolButton#NavButton:hover {
    background-color: $SURFACE_ALT;
    color: $TEXT;
}
QToolButton#NavButton:checked {
    background-color: $ACCENT_SOFT;
    color: $ACCENT_TEXT;
    font-weight: 600;
}
QToolButton#NavButton[compact="true"] {
    padding: 10px;
}
QComboBox#LangCombo {
    background-color: $SURFACE_ALT;
    border: 1px solid $BORDER;
    border-radius: 8px;
    padding: 4px 8px;
    font-size: 11px;
    color: $TEXT_SOFT;
}
QComboBox#LangCombo::drop-down { border: none; width: 16px; }
QLabel#VersionLabel { color: $FAINT; font-size: 11px; }

/* ---------- Typography ---------- */
QLabel#PageTitle {
    font-size: 23px;
    font-weight: 700;
    color: $TEXT;
}
QLabel#PageSubtitle {
    font-size: 12px;
    color: $MUTED;
}
QLabel#SectionTitle {
    font-size: 14px;
    font-weight: 600;
    color: $TEXT;
}
QLabel#FormLabel {
    font-size: 12px;
    font-weight: 600;
    color: $TEXT_SOFT;
}
QLabel#Hint {
    font-size: 11px;
    color: $FAINT;
}
QLabel#Muted {
    color: $MUTED;
    font-size: 12px;
}
QLabel#EmptyTitle {
    font-size: 18px;
    font-weight: 600;
    color: $TEXT;
}
QLabel#EmptyBody {
    font-size: 12px;
    color: $MUTED;
}

/* ---------- Compact overlay ---------- */
QFrame#OverlayCard {
    background-color: $SURFACE;
    border: 1px solid $BORDER_STRONG;
    border-radius: 16px;
}
QLabel#OverlayTitle {
    font-size: 13px;
    font-weight: 600;
    color: $TEXT;
}
QLabel#OverlayStatus {
    font-size: 11px;
    color: $MUTED;
}
QLabel#OverlayStatus[live="true"] {
    color: $SUCCESS;
}
QLabel#OverlayStatus[busy="true"] {
    color: $ACCENT_TEXT;
}
QLabel#OverlayCaption {
    font-size: 10px;
    font-weight: 600;
    color: $FAINT;
}
QLabel#OverlayQuestion {
    font-size: 13px;
    font-weight: 600;
    color: $TEXT;
}
QLabel#OverlayQuestion[empty="true"] {
    color: $MUTED;
    font-weight: 400;
}
QPlainTextEdit#OverlayAnswer,
QPlainTextEdit#OverlayAnswer:focus {
    background-color: transparent;
    border: none;
    padding: 0;
    color: $TEXT_SOFT;
    selection-background-color: $ACCENT;
}
QToolButton#OverlayButton {
    background: transparent;
    border: none;
    border-radius: 8px;
    padding: 4px;
}
QToolButton#OverlayButton:hover {
    background-color: $CARD_HOVER;
}

/* ---------- Cards / containers ---------- */
QFrame#Card {
    background-color: $SURFACE;
    border: 1px solid $BORDER;
    border-radius: 14px;
}
QFrame#SidebarCard {
    background-color: $SURFACE;
    border: 1px solid $BORDER;
    border-radius: 12px;
}
QFrame#Divider {
    background-color: $BORDER;
    max-height: 1px;
    min-height: 1px;
    border: none;
}
QFrame#SetupBar {
    background-color: #2A2410;
    border: 1px solid #5C4A16;
    border-radius: 10px;
}
QLabel#SetupTitle { color: $WARNING; font-weight: 600; font-size: 12px; }
QLabel#SetupBody { color: #C9B77C; font-size: 11px; }

QFrame#Composer {
    background-color: $INPUT;
    border: 1px solid $BORDER;
    border-radius: 14px;
}
QPlainTextEdit#ComposerEdit {
    background: transparent;
    border: none;
    padding: 4px;
    color: $TEXT;
    selection-background-color: $ACCENT;
}
QLabel#ComposerHint {
    color: $FAINT;
    font-size: 10px;
    padding: 0 4px;
}

/* ---------- Buttons ---------- */
QPushButton {
    background-color: $SURFACE_ALT;
    border: 1px solid $BORDER;
    border-radius: 9px;
    padding: 7px 14px;
    color: $TEXT;
    font-size: 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: $CARD_HOVER;
    border-color: $BORDER_STRONG;
}
QPushButton:pressed {
    background-color: $INPUT;
}
QPushButton:disabled {
    color: $FAINT;
    background-color: #121722;
    border-color: #1E2532;
}
QPushButton#Primary {
    background-color: $ACCENT;
    border: 1px solid $ACCENT;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton#Primary:hover { background-color: $ACCENT_HOVER; border-color: $ACCENT_HOVER; }
QPushButton#Primary:pressed { background-color: $ACCENT_PRESSED; }
QPushButton#Primary:disabled { background-color: $ACCENT_SOFT; border-color: $ACCENT_SOFT; color: $FAINT; }
QPushButton#Danger {
    background-color: transparent;
    border: 1px solid #55303A;
    color: $DANGER;
}
QPushButton#Danger:hover { background-color: #2A171D; border-color: $DANGER; }
QPushButton#Ghost {
    background: transparent;
    border: none;
    color: $MUTED;
    padding: 5px 8px;
}
QPushButton#Ghost:hover { background-color: $SURFACE_ALT; color: $TEXT; }
QPushButton#Chip {
    background-color: $SURFACE_ALT;
    border: 1px solid $BORDER;
    border-radius: 15px;
    padding: 5px 12px;
    color: $TEXT_SOFT;
    font-size: 12px;
}
QPushButton#Chip:hover {
    border-color: $ACCENT;
    background-color: $ACCENT_SOFT;
    color: $ACCENT_TEXT;
}
QPushButton#Chip:disabled { color: $FAINT; border-color: $BORDER; background: transparent; }
QPushButton#SendButton {
    background-color: $ACCENT;
    border: none;
    border-radius: 18px;
}
QPushButton#SendButton:hover { background-color: $ACCENT_HOVER; }
QPushButton#SendButton:disabled { background-color: $ACCENT_SOFT; }
QPushButton#RecordButton {
    background-color: $ACCENT;
    border: 3px solid #332C6E;
    border-radius: 34px;
}
QPushButton#RecordButton:hover { background-color: $ACCENT_HOVER; }
QPushButton#RecordButton[recording="true"] {
    background-color: #3A1B22;
    border: 3px solid $DANGER;
}
QToolButton#IconButton {
    background: transparent;
    border: none;
    border-radius: 8px;
    padding: 4px;
}
QToolButton#IconButton:hover { background-color: $SURFACE_ALT; }
QToolButton#IconButton:pressed { background-color: $INPUT; }

/* ---------- Inputs ---------- */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: $INPUT;
    border: 1px solid $BORDER;
    border-radius: 9px;
    padding: 7px 10px;
    color: $TEXT;
    selection-background-color: $ACCENT;
    min-height: 18px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: $ACCENT;
}
QLineEdit:disabled, QComboBox:disabled { color: $FAINT; }
QComboBox::drop-down { border: none; width: 24px; }
QPlainTextEdit {
    background-color: $INPUT;
    border: 1px solid $BORDER;
    border-radius: 9px;
    padding: 8px 10px;
    color: $TEXT;
    selection-background-color: $ACCENT;
}
QPlainTextEdit:focus { border-color: $ACCENT; }
QLabel#FormError {
    color: $DANGER;
    font-size: 11px;
    background-color: #2C161B;
    border: 1px solid #5B2B35;
    border-radius: 7px;
    padding: 6px 9px;
}
QTextBrowser#PreviewBody {
    background-color: $INPUT;
    border: 1px solid $BORDER;
    border-radius: 10px;
    padding: 10px 12px;
    color: $TEXT;
    selection-background-color: $ACCENT;
}
QComboBox QAbstractItemView {
    background-color: $SURFACE_ALT;
    border: 1px solid $BORDER;
    border-radius: 8px;
    padding: 4px;
    selection-background-color: $ACCENT_SOFT;
    color: $TEXT;
    outline: 0;
}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {
    background: transparent;
    border: none;
    width: 16px;
}

/* ---------- Chat ---------- */
QFrame#BubbleUser {
    background-color: #241F45;
    border: 1px solid #3B3368;
    border-radius: 13px;
}
QFrame#BubbleAssistant {
    background-color: $SURFACE_ALT;
    border: 1px solid $BORDER;
    border-radius: 13px;
}
QFrame#BubbleTyping {
    background-color: $SURFACE_ALT;
    border: 1px solid $BORDER;
    border-radius: 13px;
}
QLabel#BubbleRole {
    color: $ACCENT_TEXT;
    font-size: 11px;
    font-weight: 700;
}
QLabel#BubbleRole[role="assistant"] { color: $SUCCESS; }
QLabel#BubbleTime { color: $FAINT; font-size: 10px; }
QLabel#BubbleSources { color: $FAINT; font-size: 10px; }
QLabel#BubbleMatch {
    font-size: 10px;
    font-weight: 600;
    border-radius: 7px;
    padding: 4px 8px;
}
QLabel#BubbleMatch[kind="saved"] {
    color: $SUCCESS;
    background-color: #10241D;
    border: 1px solid #1F4A3B;
}
QLabel#BubbleMatch[kind="grounded"] {
    color: $ACCENT_TEXT;
    background-color: $ACCENT_SOFT;
    border: 1px solid #3B3368;
}
QLabel#BubbleMatch[kind="ai"] {
    color: $WARNING;
    background-color: #2A2410;
    border: 1px solid #5C4A16;
}
QLabel#BubbleWarning {
    color: $WARNING;
    background-color: #2A2410;
    border: 1px solid #5C4A16;
    border-radius: 7px;
    padding: 5px 8px;
    font-size: 10px;
}
QTextBrowser#MarkdownView {
    background: transparent;
    border: none;
    color: $TEXT;
    selection-background-color: $ACCENT;
}

/* ---------- Transcript ---------- */
QFrame#Segment {
    background-color: $INPUT;
    border: 1px solid $BORDER;
    border-radius: 10px;
}
QLabel#SegmentTime { color: $FAINT; font-size: 10px; }
QLabel#SegmentText { color: $TEXT_SOFT; font-size: 12px; }
QFrame#PartialSegment {
    background-color: $ACCENT_SOFT;
    border: 1px dashed #4A3E86;
    border-radius: 10px;
}
QLabel#PartialTag { color: $ACCENT_TEXT; font-size: 9px; font-weight: 700; }
QLabel#SpeakerTag { font-size: 10px; font-weight: 600; }
QLabel#ConsentHint { color: $FAINT; font-size: 10px; }
QProgressBar#LevelMeter {
    background-color: $INPUT;
    border: none;
    border-radius: 3px;
    max-height: 6px;
    min-height: 6px;
}
QProgressBar#LevelMeter::chunk {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 $ACCENT, stop:1 $CYAN);
    border-radius: 3px;
}
QProgressBar#Busy {
    background-color: $SURFACE_ALT;
    border: none;
    border-radius: 2px;
    max-height: 4px;
    min-height: 4px;
}
QProgressBar#Busy::chunk {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 $ACCENT, stop:1 $CYAN);
    border-radius: 2px;
}

/* ---------- Pills ---------- */
QLabel#Pill {
    background-color: $SURFACE_ALT;
    border: 1px solid $BORDER;
    border-radius: 10px;
    padding: 3px 9px;
    color: $MUTED;
    font-size: 10px;
    font-weight: 600;
}
QLabel#Pill[kind="accent"] { color: $ACCENT_TEXT; background-color: $ACCENT_SOFT; border-color: #3B3368; }
QLabel#Pill[kind="ok"] { color: $SUCCESS; background-color: #10241D; border-color: #1F4A3B; }
QLabel#Pill[kind="warn"] { color: $WARNING; background-color: #2A2410; border-color: #5C4A16; }
QLabel#Pill[kind="danger"] { color: $DANGER; background-color: #2C161B; border-color: #5B2B35; }

/* ---------- Status bar ---------- */
QFrame#StatusBar {
    background-color: $SIDEBAR;
    border-top: 1px solid $BORDER;
}
QLabel#StatusDot {
    background-color: $FAINT;
    border-radius: 4px;
    min-width: 8px;
    max-width: 8px;
    min-height: 8px;
    max-height: 8px;
}
QLabel#StatusDot[state="ok"] { background-color: $SUCCESS; }
QLabel#StatusDot[state="warn"] { background-color: $WARNING; }
QLabel#StatusDot[state="busy"] { background-color: $ACCENT; }
QLabel#StatusText { color: $MUTED; font-size: 11px; }
QLabel#StatusMeta { color: $FAINT; font-size: 11px; }

/* ---------- Drop zone ---------- */
QFrame#DropZone {
    background-color: $SURFACE_ALT;
    border: 2px dashed $BORDER_STRONG;
    border-radius: 14px;
}
QFrame#DropZone[dragActive="true"] {
    border-color: $ACCENT;
    background-color: $ACCENT_SOFT;
}
QLabel#DropTitle { font-size: 14px; font-weight: 600; color: $TEXT; }
QLabel#DropHint { font-size: 11px; color: $MUTED; }

/* ---------- Tables ---------- */
QTableWidget {
    background-color: transparent;
    border: none;
    gridline-color: transparent;
    selection-background-color: $ACCENT_SOFT;
    alternate-background-color: transparent;
    color: $TEXT_SOFT;
}
QTableWidget::item {
    padding: 6px;
    border-bottom: 1px solid #1C2330;
}
QTableWidget::item:selected { background-color: $ACCENT_SOFT; color: $TEXT; }
QHeaderView::section {
    background-color: transparent;
    border: none;
    border-bottom: 1px solid $BORDER;
    color: $FAINT;
    font-size: 10px;
    font-weight: 700;
    padding: 9px 6px;
}
QTableCornerButton::section { background: transparent; border: none; }

/* ---------- Scrollbars ---------- */
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background-color: #2A3346;
    border-radius: 4px;
    min-height: 30px;
}
QScrollBar::handle:vertical:hover { background-color: #3A4560; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background-color: #2A3346;
    border-radius: 4px;
    min-width: 30px;
}
QScrollBar::handle:horizontal:hover { background-color: #3A4560; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }

/* ---------- Navigation sections ---------- */
QLabel#NavSection {
    color: $FAINT;
    font-size: 10px;
    font-weight: 700;
    padding: 6px 12px 2px 12px;
}
QToolButton#NavButton:checked {
    border-left: 3px solid $ACCENT_HOVER;
    padding-left: 9px;
}

/* ---------- Dashboard ---------- */
QFrame#HeroCard {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #1B1740, stop:0.55 #151B2C, stop:1 #10222B);
    border: 1px solid #3B3368;
    border-radius: 18px;
}
QLabel#HeroEyebrow {
    color: $ACCENT_TEXT;
    font-size: 10px;
    font-weight: 700;
}
QLabel#HeroTitle {
    color: $TEXT;
    font-size: 24px;
    font-weight: 700;
}
QLabel#HeroBody {
    color: $TEXT_SOFT;
    font-size: 12px;
}
QLabel#HeroPercent {
    color: $TEXT;
    font-size: 34px;
    font-weight: 700;
}
QLabel#HeroMeterLabel {
    color: $MUTED;
    font-size: 11px;
}
QFrame#StatCard {
    background-color: $SURFACE;
    border: 1px solid $BORDER;
    border-radius: 14px;
}
QFrame#StatCard:hover {
    background-color: $SURFACE_ALT;
    border-color: $BORDER_STRONG;
}
QLabel#StatValue {
    color: $TEXT;
    font-size: 27px;
    font-weight: 700;
}
QLabel#StatLabel {
    color: $MUTED;
    font-size: 11px;
    font-weight: 500;
}
QLabel#StatHint {
    color: $FAINT;
    font-size: 10px;
    font-weight: 600;
}
QFrame#ChecklistRow {
    border-radius: 9px;
}
QFrame#ChecklistRow:hover {
    background-color: $SURFACE_ALT;
}
QLabel#ChecklistTitle {
    color: $TEXT_SOFT;
    font-size: 12px;
    font-weight: 600;
}
QFrame#SessionRow {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
}
QFrame#SessionRow:hover {
    background-color: $SURFACE_ALT;
    border-color: $BORDER;
}
QLabel#SessionTitle {
    color: $TEXT;
    font-size: 12px;
    font-weight: 600;
}

/* ---------- Profile ---------- */
QFrame#SoftPanel {
    background-color: $INPUT;
    border: 1px solid $BORDER;
    border-radius: 11px;
}
QLabel#CardTitle {
    color: $TEXT;
    font-size: 12px;
    font-weight: 600;
}
QLabel#StrengthPercent {
    color: $TEXT;
    font-size: 30px;
    font-weight: 700;
}
QLabel#DocRow {
    color: $MUTED;
    font-size: 11px;
    padding: 3px 2px;
}
QLabel#PracticeQuestion {
    color: $TEXT;
    font-size: 17px;
    font-weight: 600;
}
QLabel#PrivacyNote {
    color: $MUTED;
    background-color: $INPUT;
    border: 1px solid $BORDER;
    border-radius: 9px;
    padding: 9px 11px;
    font-size: 11px;
}
QPlainTextEdit {
    font-size: 12px;
}

/* ---------- Segmented controls ---------- */
QFrame#Segmented {
    background-color: $INPUT;
    border: 1px solid $BORDER;
    border-radius: 11px;
}
QPushButton#Segment {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 13px;
    color: $MUTED;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#Segment:hover {
    color: $TEXT;
    background-color: $SURFACE_ALT;
}
QPushButton#Segment:checked {
    color: $ACCENT_TEXT;
    background-color: $ACCENT_SOFT;
    border-color: #3B3368;
}
QPushButton#QuickAction {
    background-color: $SURFACE_ALT;
    border: 1px solid $BORDER;
    border-radius: 9px;
    padding: 6px 12px;
    color: $TEXT_SOFT;
    font-size: 12px;
    font-weight: 500;
    text-align: left;
}
QPushButton#QuickAction:hover {
    background-color: $CARD_HOVER;
    border-color: $ACCENT;
    color: $TEXT;
}

/* ---------- Interview simulation ---------- */
QPushButton#ModeTile {
    background-color: $INPUT;
    border: 1px solid $BORDER;
    border-radius: 10px;
    color: $TEXT_SOFT;
    font-size: 12px;
    font-weight: 600;
    padding: 8px 10px;
    text-align: center;
}
QPushButton#ModeTile:hover {
    background-color: $CARD_HOVER;
    border-color: $BORDER_STRONG;
    color: $TEXT;
}
QPushButton#ModeTile:checked {
    background-color: $ACCENT_SOFT;
    border-color: $ACCENT;
    color: $ACCENT_TEXT;
}
QLabel#InterviewerName {
    color: $TEXT;
    font-size: 13px;
    font-weight: 600;
}
QLabel#SimulationQuestion {
    color: $TEXT;
    font-size: 19px;
    font-weight: 600;
    padding: 6px 0 2px 0;
}
QPlainTextEdit#AnswerEdit {
    background-color: $INPUT;
    border: 1px solid $BORDER;
    border-radius: 11px;
    padding: 11px 13px;
    font-size: 13px;
}
QPlainTextEdit#AnswerEdit:focus { border-color: $ACCENT; }
QLabel#SimulationBody {
    color: $TEXT_SOFT;
    font-size: 12px;
}
QLabel#SimulationWarningTitle {
    color: $WARNING;
    font-size: 12px;
    font-weight: 600;
}
QLabel#SimulationScoreLabel {
    color: $MUTED;
    font-size: 11px;
    font-weight: 600;
}
QLabel#SimulationScoreValue {
    color: $TEXT;
    font-size: 13px;
    font-weight: 700;
}
QLabel#SimulationOverall {
    color: $ACCENT_TEXT;
    background-color: $ACCENT_SOFT;
    border: 1px solid #3B3368;
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 700;
}
QPushButton#MicButton[recording="true"] {
    background-color: #2C161B;
    border-color: $DANGER;
    color: $DANGER;
}
QLabel#RecordTimer {
    color: $DANGER;
    font-size: 11px;
    font-weight: 700;
}
QTextBrowser#ImprovedAnswer {
    background-color: $INPUT;
    border: 1px solid $BORDER;
    border-radius: 10px;
    padding: 9px 11px;
    color: $TEXT;
    selection-background-color: $ACCENT;
}
QCheckBox {
    color: $TEXT_SOFT;
    font-size: 12px;
    spacing: 8px;
}
QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid $BORDER_STRONG;
    background-color: $INPUT;
}
QCheckBox::indicator:hover { border-color: $ACCENT; }
QCheckBox::indicator:checked {
    background-color: $ACCENT;
    border-color: $ACCENT;
}
QLabel#ReportOverall {
    color: $TEXT;
    font-size: 52px;
    font-weight: 700;
}
QFrame#ReportScore {
    background-color: $SURFACE;
    border: 1px solid $BORDER;
    border-radius: 12px;
}
QLabel#ReportScoreValue {
    color: $TEXT;
    font-size: 26px;
    font-weight: 700;
}

/* ---------- Shortcut dialog ---------- */
QLabel#DialogTitle {
    color: $TEXT;
    font-size: 18px;
    font-weight: 700;
}
QLabel#KeyCap {
    color: $ACCENT_TEXT;
    background-color: $INPUT;
    border: 1px solid $BORDER_STRONG;
    border-radius: 6px;
    padding: 4px 9px;
    font-size: 11px;
    font-weight: 700;
    min-width: 58px;
}
QLabel#ShortcutLabel {
    color: $TEXT_SOFT;
    font-size: 12px;
}
QPushButton:focus, QToolButton:focus {
    border: 1px solid $ACCENT;
}

/* ---------- Splitters, misc ---------- */
QSplitter::handle { background: transparent; }
QSplitter::handle:horizontal { width: 14px; }
QToolTip {
    background-color: $SURFACE_ALT;
    color: $TEXT;
    border: 1px solid $BORDER_STRONG;
    border-radius: 6px;
    padding: 5px 8px;
    font-size: 11px;
}
QMenu {
    background-color: $SURFACE_ALT;
    border: 1px solid $BORDER_STRONG;
    border-radius: 10px;
    padding: 6px;
    color: $TEXT;
}
QMenu::item {
    background: transparent;
    padding: 7px 26px 7px 12px;
    border-radius: 6px;
    font-size: 12px;
}
QMenu::item:selected { background-color: $ACCENT_SOFT; color: $TEXT; }
QMenu::item:disabled { color: $FAINT; }
QMenu::separator {
    height: 1px;
    background-color: $BORDER;
    margin: 5px 8px;
}
QMenu::icon { padding-left: 8px; }
QMessageBox { background-color: $SURFACE; }
QFrame#Toast {
    background-color: $SURFACE_ALT;
    border: 1px solid $BORDER_STRONG;
    border-radius: 10px;
}
QFrame#Toast[kind="success"] { border-color: #1F4A3B; }
QFrame#Toast[kind="warning"] { border-color: #5C4A16; }
QFrame#Toast[kind="error"] { border-color: #5B2B35; }
QLabel#ToastText { color: $TEXT; font-size: 12px; }
"""


def stylesheet() -> str:
    qss = _QSS_TEMPLATE
    # Longest names first: "$SURFACE" must not corrupt "$SURFACE_ALT".
    for name in sorted(COLORS, key=len, reverse=True):
        qss = qss.replace(f"${name}", COLORS[name])
    return qss


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(COLORS["BG"]))
    palette.setColor(QPalette.WindowText, QColor(COLORS["TEXT"]))
    palette.setColor(QPalette.Base, QColor(COLORS["INPUT"]))
    palette.setColor(QPalette.AlternateBase, QColor(COLORS["SURFACE"]))
    palette.setColor(QPalette.Text, QColor(COLORS["TEXT"]))
    palette.setColor(QPalette.Button, QColor(COLORS["SURFACE_ALT"]))
    palette.setColor(QPalette.ButtonText, QColor(COLORS["TEXT"]))
    palette.setColor(QPalette.Highlight, QColor(COLORS["ACCENT"]))
    palette.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    palette.setColor(QPalette.ToolTipBase, QColor(COLORS["SURFACE_ALT"]))
    palette.setColor(QPalette.ToolTipText, QColor(COLORS["TEXT"]))
    palette.setColor(QPalette.PlaceholderText, QColor(COLORS["FAINT"]))
    palette.setColor(QPalette.Disabled, QPalette.Text, QColor(COLORS["FAINT"]))
    palette.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(COLORS["FAINT"]))
    app.setPalette(palette)
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(stylesheet())
