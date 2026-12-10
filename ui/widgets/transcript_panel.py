"""Live transcript panel: microphone control, level meter and segments."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui import icons
from ui.base import divider, icon_button, pill
from ui.theme import COLORS
from ui.utils import format_seconds, format_time
from ui.widgets.controls import ToggleSwitch


_SPEAKER_COLORS = (
    "ACCENT_HOVER",
    "SUCCESS",
    "WARNING",
    "DANGER",
    "ACCENT",
)


class TranscriptPanel(QFrame):
    mic_clicked = Signal()
    clear_requested = Signal()
    device_changed = Signal(str)
    language_changed = Signal(str)
    file_requested = Signal()
    auto_answer_toggled = Signal(bool)
    refresh_devices_requested = Signal()

    def __init__(self, tr, parent=None) -> None:
        super().__init__(parent)
        self._tr = tr
        self._state = "idle"
        self._seconds = 0.0
        self._loading_devices = False
        self._loading_language = False
        self._segment_count = 0
        self._segment_rows: list[QWidget] = []

        self.setObjectName("Card")
        self.setMinimumWidth(330)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 14)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.title = QLabel()
        self.title.setObjectName("SectionTitle")
        header.addWidget(self.title)
        header.addStretch(1)
        self.live_pill = pill("LIVE", "danger")
        self.live_pill.setVisible(False)
        header.addWidget(self.live_pill, 0, Qt.AlignVCenter)
        self.count_pill = pill("", "accent")
        header.addWidget(self.count_pill, 0, Qt.AlignVCenter)
        layout.addLayout(header)

        device_row = QHBoxLayout()
        device_row.setSpacing(8)
        mic_icon = QLabel()
        mic_icon.setPixmap(icons.pixmap("mic", COLORS["MUTED"], 15))
        device_row.addWidget(mic_icon, 0, Qt.AlignVCenter)
        self.device_combo = QComboBox()
        self.device_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.device_combo.currentIndexChanged.connect(self._on_device_changed)
        device_row.addWidget(self.device_combo, 1)
        self.refresh_button = icon_button("refresh", "", COLORS["MUTED"], 15)
        self.refresh_button.clicked.connect(self.refresh_devices_requested.emit)
        device_row.addWidget(self.refresh_button, 0)
        layout.addLayout(device_row)

        source_row = QHBoxLayout()
        source_row.setSpacing(8)
        globe_icon = QLabel()
        globe_icon.setPixmap(icons.pixmap("globe", COLORS["MUTED"], 15))
        source_row.addWidget(globe_icon, 0, Qt.AlignVCenter)
        self.language_combo = QComboBox()
        self.language_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        for code in ("", "en", "fr", "ar"):
            self.language_combo.addItem("", code)
        self.language_combo.currentIndexChanged.connect(self._on_language_changed)
        source_row.addWidget(self.language_combo, 1)
        self.file_button = icon_button("folder", "", COLORS["MUTED"], 15)
        self.file_button.clicked.connect(self.file_requested.emit)
        source_row.addWidget(self.file_button, 0)
        layout.addLayout(source_row)

        record_box = QVBoxLayout()
        record_box.setSpacing(8)
        record_box.setAlignment(Qt.AlignHCenter)
        self.record_button = QPushButton()
        self.record_button.setObjectName("RecordButton")
        self.record_button.setFixedSize(68, 68)
        self.record_button.setCursor(Qt.PointingHandCursor)
        self.record_button.setIcon(icons.icon("mic", "#FFFFFF", 28))
        self.record_button.setIconSize(QSize(28, 28))
        self.record_button.setProperty("recording", "false")
        self.record_button.clicked.connect(self.mic_clicked.emit)
        record_box.addWidget(self.record_button, 0, Qt.AlignHCenter)

        self.status_label = QLabel()
        self.status_label.setObjectName("Muted")
        self.status_label.setAlignment(Qt.AlignCenter)
        record_box.addWidget(self.status_label)

        self.level = QProgressBar()
        self.level.setObjectName("LevelMeter")
        self.level.setRange(0, 100)
        self.level.setValue(0)
        self.level.setTextVisible(False)
        self.level.setFixedWidth(160)
        record_box.addWidget(self.level, 0, Qt.AlignHCenter)
        layout.addLayout(record_box)

        self.consent_hint = QLabel()
        self.consent_hint.setObjectName("ConsentHint")
        self.consent_hint.setWordWrap(True)
        self.consent_hint.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.consent_hint)

        self.partial_frame = QFrame()
        self.partial_frame.setObjectName("PartialSegment")
        partial_box = QVBoxLayout(self.partial_frame)
        partial_box.setContentsMargins(11, 8, 11, 9)
        partial_box.setSpacing(3)
        partial_header = QHBoxLayout()
        partial_header.setSpacing(6)
        self.partial_tag = QLabel()
        self.partial_tag.setObjectName("PartialTag")
        partial_header.addWidget(self.partial_tag, 0, Qt.AlignVCenter)
        partial_header.addStretch(1)
        partial_box.addLayout(partial_header)
        self.partial_label = QLabel()
        self.partial_label.setObjectName("SegmentText")
        self.partial_label.setWordWrap(True)
        self.partial_label.setMaximumHeight(96)
        partial_box.addWidget(self.partial_label)
        self.partial_frame.setVisible(False)
        layout.addWidget(self.partial_frame)

        layout.addWidget(divider())

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setMinimumHeight(160)
        self._container = QWidget()
        self._container.setObjectName("SegmentContainer")
        self._vbox = QVBoxLayout(self._container)
        self._vbox.setContentsMargins(0, 0, 6, 0)
        self._vbox.setSpacing(8)
        self.empty_label = QLabel()
        self.empty_label.setObjectName("EmptyBody")
        self.empty_label.setWordWrap(True)
        self.empty_label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.empty_label.setContentsMargins(4, 12, 8, 12)
        self._vbox.addWidget(self.empty_label)
        self._vbox.addStretch(1)
        self.scroll.setWidget(self._container)
        layout.addWidget(self.scroll, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.auto_toggle = ToggleSwitch()
        self.auto_toggle.toggled.connect(self.auto_answer_toggled.emit)
        footer.addWidget(self.auto_toggle, 0, Qt.AlignVCenter)
        footer.addStretch(1)
        self.clear_button = QPushButton()
        self.clear_button.setObjectName("Ghost")
        self.clear_button.setIcon(icons.icon("trash", COLORS["MUTED"], 14))
        self.clear_button.setCursor(Qt.PointingHandCursor)
        self.clear_button.clicked.connect(self.clear_requested.emit)
        footer.addWidget(self.clear_button, 0, Qt.AlignVCenter)
        layout.addLayout(footer)

        self.retranslate()
        self._refresh_status()

    # -- public API --------------------------------------------------------
    def set_devices(
        self, names: list[str], selected: str = "", loopback_label: str = ""
    ) -> None:
        self._loading_devices = True
        try:
            self.device_combo.clear()
            self.device_combo.addItem(self._tr.tr("transcript.default_device"), "")
            if loopback_label:
                from transcription.loopback import LOOPBACK_DEVICE

                self.device_combo.addItem(loopback_label, LOOPBACK_DEVICE)
            for name in names:
                self.device_combo.addItem(name, name)
            index = self.device_combo.findData(selected) if selected else 0
            self.device_combo.setCurrentIndex(max(0, index))
            self.record_button.setEnabled(bool(names) or bool(loopback_label))
            if not names and not loopback_label and self._state not in {
                "transcribing",
                "finalizing",
            }:
                self.set_state("no_device")
        finally:
            self._loading_devices = False

    def selected_device(self) -> str:
        return self.device_combo.currentData() or ""

    def set_language(self, language: str) -> None:
        self._loading_language = True
        try:
            index = self.language_combo.findData((language or "").strip().lower())
            self.language_combo.setCurrentIndex(max(0, index))
        finally:
            self._loading_language = False

    def selected_language(self) -> str:
        return self.language_combo.currentData() or ""

    def set_recording(self, recording: bool) -> None:
        self.record_button.setProperty("recording", "true" if recording else "false")
        self.record_button.style().unpolish(self.record_button)
        self.record_button.style().polish(self.record_button)
        self.record_button.setIcon(
            icons.icon("stop" if recording else "mic", "#FFFFFF", 28)
        )
        self.record_button.setToolTip(
            self._tr.tr("transcript.stop_tooltip" if recording else "transcript.start_tooltip")
        )
        if not recording:
            self.level.setValue(0)
            self.set_partial("")
        self._sync_controls()

    def set_state(self, state: str, seconds: float = 0.0) -> None:
        self._state = state
        self._seconds = seconds
        self._refresh_status()
        self._sync_controls()

    def set_level(self, level: float) -> None:
        self.level.setValue(int(max(0.0, min(1.0, level)) * 100))

    def set_partial(self, text: str, speaker: int | None = None) -> None:
        text = (text or "").strip()
        if not text:
            self.partial_label.clear()
            self.partial_frame.setVisible(False)
            return
        prefix = ""
        if speaker is not None:
            prefix = self._tr.tr("transcript.speaker", n=speaker + 1) + " · "
        self.partial_tag.setText(self._tr.tr("transcript.partial_tag"))
        self.partial_label.setText(prefix + text)
        self.partial_frame.setVisible(True)

    def add_segment(self, text: str, created_at: str = "", speaker: int | None = None) -> None:
        text = (text or "").strip()
        if not text:
            return
        frame = QFrame()
        frame.setObjectName("Segment")
        box = QVBoxLayout(frame)
        box.setContentsMargins(11, 8, 11, 9)
        box.setSpacing(3)
        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(7)
        time_label = QLabel(format_time(created_at))
        time_label.setObjectName("SegmentTime")
        meta_row.addWidget(time_label, 0, Qt.AlignVCenter)
        if speaker is not None:
            color = COLORS[_SPEAKER_COLORS[speaker % len(_SPEAKER_COLORS)]]
            speaker_label = QLabel(self._tr.tr("transcript.speaker", n=speaker + 1))
            speaker_label.setObjectName("SpeakerTag")
            speaker_label.setStyleSheet(f"color: {color};")
            meta_row.addWidget(speaker_label, 0, Qt.AlignVCenter)
        meta_row.addStretch(1)
        body = QLabel(text)
        body.setObjectName("SegmentText")
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box.addLayout(meta_row)
        box.addWidget(body)
        self._vbox.insertWidget(self._vbox.count() - 1, frame)
        self._segment_rows.append(frame)
        self._segment_count += 1
        self.empty_label.setVisible(False)
        self.clear_button.setEnabled(True)
        self._update_count()
        self._scroll_bottom()

    def clear_segments(self) -> None:
        for row in self._segment_rows:
            row.setParent(None)
            row.deleteLater()
        self._segment_rows.clear()
        self._segment_count = 0
        self.set_partial("")
        self.empty_label.setVisible(True)
        self.clear_button.setEnabled(False)
        self._update_count()

    def set_auto_answer(self, enabled: bool) -> None:
        self.auto_toggle.blockSignals(True)
        self.auto_toggle.setChecked(enabled)
        self.auto_toggle.blockSignals(False)

    def set_clear_enabled(self, enabled: bool) -> None:
        self.clear_button.setEnabled(enabled)

    def set_record_enabled(self, enabled: bool) -> None:
        self.record_button.setEnabled(enabled)

    # -- internals ---------------------------------------------------------
    def _on_device_changed(self, _index: int) -> None:
        if not self._loading_devices:
            self.device_changed.emit(self.selected_device())

    def _on_language_changed(self, _index: int) -> None:
        if not self._loading_language:
            self.language_changed.emit(self.selected_language())

    def _sync_controls(self) -> None:
        recording = self.record_button.property("recording") == "true"
        busy = self._state in {"connecting", "finalizing", "transcribing"}
        self.device_combo.setEnabled(not recording)
        self.refresh_button.setEnabled(not recording)
        self.language_combo.setEnabled(not recording and not busy)
        self.file_button.setEnabled(not recording and not busy)

    def _update_count(self) -> None:
        self.count_pill.setText(self._tr.tr("transcript.segments", count=self._segment_count))
        self.count_pill.setVisible(self._segment_count > 0)

    def _refresh_status(self) -> None:
        if self._state in {"live", "listening"}:
            text = self._tr.tr("transcript.listening", time=format_seconds(self._seconds))
        elif self._state == "connecting":
            text = self._tr.tr("transcript.connecting")
        elif self._state == "finalizing":
            text = self._tr.tr("transcript.finalizing")
        elif self._state == "transcribing":
            text = self._tr.tr("transcript.transcribing")
        elif self._state == "no_device":
            text = self._tr.tr("transcript.no_device")
        else:
            text = self._tr.tr("transcript.idle")
        self.status_label.setText(text)
        self.live_pill.setVisible(self._state in {"connecting", "live", "listening"})

    def _scroll_bottom(self) -> None:
        QTimer.singleShot(30, self._do_scroll)

    def _do_scroll(self) -> None:
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def retranslate(self) -> None:
        self.title.setText(self._tr.tr("transcript.title"))
        default_index = self.device_combo.findData("")
        if default_index >= 0:
            self.device_combo.setItemText(default_index, self._tr.tr("transcript.default_device"))
        from transcription.loopback import LOOPBACK_DEVICE

        loopback_index = self.device_combo.findData(LOOPBACK_DEVICE)
        if loopback_index >= 0:
            self.device_combo.setItemText(
                loopback_index, self._tr.tr("transcript.loopback_device")
            )
        self.device_combo.setToolTip(self._tr.tr("transcript.device"))
        self.refresh_button.setToolTip(self._tr.tr("settings.refresh_devices"))
        language_labels = {
            "": self._tr.tr("transcript.language_auto"),
            "en": self._tr.tr("transcript.language_en"),
            "fr": self._tr.tr("transcript.language_fr"),
            "ar": self._tr.tr("transcript.language_ar"),
        }
        for index in range(self.language_combo.count()):
            code = self.language_combo.itemData(index)
            self.language_combo.setItemText(index, language_labels.get(code, str(code)))
        self.language_combo.setToolTip(self._tr.tr("transcript.language"))
        self.file_button.setToolTip(self._tr.tr("transcript.import_tooltip"))
        self.partial_tag.setText(self._tr.tr("transcript.partial_tag"))
        self.live_pill.setToolTip(self._tr.tr("transcript.live_tooltip"))
        self.record_button.setToolTip(
            self._tr.tr("transcript.stop_tooltip" if self.record_button.property("recording") == "true" else "transcript.start_tooltip")
        )
        self.level.setToolTip(self._tr.tr("transcript.level_tooltip"))
        self.empty_label.setText(self._tr.tr("transcript.empty"))
        self.consent_hint.setText(self._tr.tr("transcript.consent_hint"))
        self.clear_button.setText(self._tr.tr("transcript.clear"))
        self.auto_toggle.setText(self._tr.tr("copilot.auto_answer"))
        self.auto_toggle.setToolTip(self._tr.tr("copilot.auto_answer_tooltip"))
        self._update_count()
        self._refresh_status()
