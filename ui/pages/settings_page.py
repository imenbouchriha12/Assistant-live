"""Settings page: provider, language, retrieval, privacy."""

from __future__ import annotations

from PySide6.QtCore import QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from config import paths
from config.constants import (
    AI_PROVIDER_ORDER,
    APP_VERSION,
    DEFAULT_MODEL,
    LANGUAGE_LABELS,
    SUPPORTED_LANGUAGES,
    provider_spec,
)
from services.container import ServiceContainer
from transcription.audio_recorder import AudioRecorder
from ui import icons
from ui.base import BasePage, PageHeader, icon_button, primary_button, secondary_button
from ui.dialogs.confirm import ConfirmDialog
from ui.theme import COLORS
from ui.widgets.controls import ToggleSwitch


class SettingsPage(BasePage):
    language_change_requested = Signal(str)

    def __init__(self, services: ServiceContainer, tr, parent=None) -> None:
        super().__init__(parent)
        self.services = services
        self._tr = tr
        self._label_pairs: list[tuple[QLabel, str]] = []
        self._hint_pairs: list[tuple[QLabel, str]] = []
        self._card_titles: list[tuple[QLabel, str]] = []
        self._syncing = False
        self._test_state = "idle"
        self._test_detail = ""
        self._test_task = None
        self._update_state = "idle"
        self._update_detail = ""
        self._update_info = None
        self._update_task = None
        self._update_started = False

        self._build_ui()
        self.refresh_from_settings()
        self.retranslate()

    # -- construction ------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)

        self.header = PageHeader(self._tr, "settings.title", "settings.subtitle")
        layout.addWidget(self.header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        outer = QHBoxLayout(content)
        outer.setContentsMargins(0, 4, 8, 8)
        outer.setSpacing(0)
        outer.addStretch(1)

        self._column = QWidget()
        self._column.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._column.setMaximumWidth(920)
        column = QVBoxLayout(self._column)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(14)

        column.addWidget(self._build_ai_card())
        column.addWidget(self._build_language_card())
        column.addWidget(self._build_kb_card())
        column.addWidget(self._build_privacy_card())
        column.addWidget(self._build_data_card())
        column.addWidget(self._build_updates_card())
        column.addWidget(self._build_about_card())
        column.addStretch(1)
        outer.addWidget(self._column, 9)
        outer.addStretch(1)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        self.save_button = primary_button("", "check")
        self.save_button.clicked.connect(lambda: self._save(show_toast=True))
        footer.addWidget(self.save_button)
        layout.addLayout(footer)

    def _card(self, title_key: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("Card")
        box = QVBoxLayout(card)
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(10)
        title = QLabel()
        title.setObjectName("SectionTitle")
        self._card_titles.append((title, title_key))
        box.addWidget(title)
        return card, box

    def _labeled(
        self, label_key: str, widget: QWidget, hint_key: str | None = None
    ) -> QWidget:
        block = QWidget()
        box = QVBoxLayout(block)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        label = QLabel()
        label.setObjectName("FormLabel")
        self._label_pairs.append((label, label_key))
        box.addWidget(label)
        box.addWidget(widget)
        if hint_key:
            hint = QLabel()
            hint.setObjectName("Hint")
            hint.setWordWrap(True)
            self._hint_pairs.append((hint, hint_key))
            box.addWidget(hint)
        return block

    def _intro(self, box: QVBoxLayout, hint_key: str) -> None:
        hint = QLabel()
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        self._hint_pairs.append((hint, hint_key))
        box.addWidget(hint)

    # -- cards -------------------------------------------------------------
    def _build_ai_card(self) -> QFrame:
        card, box = self._card("settings.ai_title")
        self._intro(box, "settings.ai_hint")

        self.provider_combo = QComboBox()
        for provider in AI_PROVIDER_ORDER:
            self.provider_combo.addItem(provider, provider)
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        box.addWidget(
            self._labeled(
                "settings.provider",
                self.provider_combo,
                "settings.provider_hint",
            )
        )

        key_block = QWidget()
        key_box = QVBoxLayout(key_block)
        key_box.setContentsMargins(0, 0, 0, 0)
        key_box.setSpacing(4)
        key_label = QLabel()
        key_label.setObjectName("FormLabel")
        self._label_pairs.append((key_label, "settings.api_key"))
        key_box.addWidget(key_label)

        key_row = QWidget()
        key_row_layout = QHBoxLayout(key_row)
        key_row_layout.setContentsMargins(0, 0, 0, 0)
        key_row_layout.setSpacing(6)
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.Password)
        self.eye_button = icon_button("eye", "", COLORS["MUTED"], 16)
        self.eye_button.clicked.connect(self._toggle_key_visibility)
        key_row_layout.addWidget(self.key_edit, 1)
        key_row_layout.addWidget(self.eye_button, 0)
        key_box.addWidget(key_row)

        key_hint = QLabel()
        key_hint.setObjectName("Hint")
        key_hint.setWordWrap(True)
        self._hint_pairs.append((key_hint, "settings.api_key_hint"))
        key_box.addWidget(key_hint)

        security_row = QWidget()
        security_layout = QHBoxLayout(security_row)
        security_layout.setContentsMargins(0, 0, 0, 0)
        security_layout.setSpacing(6)
        self.env_hint = QLabel()
        self.env_hint.setObjectName("Hint")
        self.env_hint.setWordWrap(True)
        self._hint_pairs.append((self.env_hint, "settings.api_key_env"))
        security_layout.addWidget(self.env_hint, 1)
        self.get_key_button = QPushButton()
        self.get_key_button.setObjectName("Ghost")
        self.get_key_button.setCursor(Qt.PointingHandCursor)
        self.get_key_button.clicked.connect(self._open_key_page)
        security_layout.addWidget(self.get_key_button, 0, Qt.AlignRight)
        self.clear_key_button = QPushButton()
        self.clear_key_button.setObjectName("Ghost")
        self.clear_key_button.setCursor(Qt.PointingHandCursor)
        self.clear_key_button.clicked.connect(self._clear_key)
        security_layout.addWidget(self.clear_key_button, 0, Qt.AlignRight)
        key_box.addWidget(security_row)
        box.addWidget(key_block)

        self.base_url_edit = QLineEdit()
        box.addWidget(self._labeled("settings.base_url", self.base_url_edit))

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setInsertPolicy(QComboBox.NoInsert)
        for name in (DEFAULT_MODEL, "grok-4", "grok-3"):
            self.model_combo.addItem(name)
        self.model_combo.lineEdit().setPlaceholderText(DEFAULT_MODEL)
        box.addWidget(
            self._labeled("settings.model", self.model_combo, "settings.model_hint")
        )

        response_row = QHBoxLayout()
        response_row.setSpacing(14)
        self.response_language_combo = QComboBox()
        for code in SUPPORTED_LANGUAGES:
            self.response_language_combo.addItem(LANGUAGE_LABELS[code], code)
        response_row.addWidget(
            self._labeled(
                "settings.response_language",
                self.response_language_combo,
                "settings.response_language_hint",
            ),
            1,
        )
        self.response_length_combo = QComboBox()
        for slug, tokens in (("short", 512), ("standard", 1024), ("detailed", 2048)):
            self.response_length_combo.addItem("", tokens)
        self.response_length_combo.addItem("", -1)
        self.response_length_combo.currentIndexChanged.connect(
            self._on_response_length
        )
        response_row.addWidget(
            self._labeled(
                "settings.response_length",
                self.response_length_combo,
                "settings.response_length_hint",
            ),
            1,
        )
        box.addLayout(response_row)

        tune_row = QHBoxLayout()
        tune_row.setSpacing(14)
        self.temperature = QDoubleSpinBox()
        self.temperature.setRange(0.0, 2.0)
        self.temperature.setSingleStep(0.1)
        self.temperature.setDecimals(1)
        tune_row.addWidget(
            self._labeled("settings.temperature", self.temperature, "settings.temperature_hint"), 1
        )
        self.max_tokens = QSpinBox()
        self.max_tokens.setRange(128, 32768)
        self.max_tokens.setSingleStep(128)
        tune_row.addWidget(self._labeled("settings.max_tokens", self.max_tokens), 1)
        box.addLayout(tune_row)

        test_row = QHBoxLayout()
        test_row.setSpacing(10)
        self.test_button = QPushButton()
        self.test_button.setIcon(icons.icon("bolt", COLORS["ACCENT_TEXT"], 14))
        self.test_button.setCursor(Qt.PointingHandCursor)
        self.test_button.clicked.connect(self._test_connection)
        test_row.addWidget(self.test_button, 0)
        self.test_status = QLabel()
        self.test_status.setObjectName("Hint")
        self.test_status.setWordWrap(True)
        test_row.addWidget(self.test_status, 1)
        box.addLayout(test_row)
        return card

    def _build_language_card(self) -> QFrame:
        card, box = self._card("settings.language_title")
        self.language_combo = QComboBox()
        for code in SUPPORTED_LANGUAGES:
            self.language_combo.addItem(LANGUAGE_LABELS[code], code)
        self.language_combo.currentIndexChanged.connect(self._on_language_selected)
        box.addWidget(
            self._labeled("settings.ui_language", self.language_combo, "settings.ui_language_hint")
        )

        self.stt_model_edit = QLineEdit()
        box.addWidget(
            self._labeled("settings.stt_model", self.stt_model_edit, "settings.stt_model_hint")
        )

        self.stt_language_combo = QComboBox()
        for code in ("", "en", "fr", "ar"):
            self.stt_language_combo.addItem("", code)
        box.addWidget(
            self._labeled(
                "settings.stt_language",
                self.stt_language_combo,
                "settings.stt_language_hint",
            )
        )

        diarize_row = QWidget()
        diarize_layout = QHBoxLayout(diarize_row)
        diarize_layout.setContentsMargins(0, 0, 0, 0)
        diarize_layout.setSpacing(8)
        self.diarize_label = QLabel()
        self.diarize_label.setObjectName("FormLabel")
        self._label_pairs.append((self.diarize_label, "settings.diarize"))
        diarize_layout.addWidget(self.diarize_label, 0, Qt.AlignVCenter)
        diarize_layout.addStretch(1)
        self.diarize_toggle = ToggleSwitch()
        diarize_layout.addWidget(self.diarize_toggle, 0, Qt.AlignVCenter)
        box.addWidget(diarize_row)
        self._intro(box, "settings.diarize_hint")

        mic_row = QWidget()
        mic_layout = QHBoxLayout(mic_row)
        mic_layout.setContentsMargins(0, 0, 0, 0)
        mic_layout.setSpacing(6)
        self.mic_combo = QComboBox()
        self.mic_refresh = icon_button("refresh", "", COLORS["MUTED"], 16)
        self.mic_refresh.clicked.connect(lambda: self._load_mics(self.mic_combo.currentData()))
        mic_layout.addWidget(self.mic_combo, 1)
        mic_layout.addWidget(self.mic_refresh, 0)
        box.addWidget(
            self._labeled(
                "settings.audio_source",
                mic_row,
                "settings.audio_source_hint",
            )
        )
        return card

    def _build_kb_card(self) -> QFrame:
        card, box = self._card("settings.kb_title")
        self._intro(box, "settings.kb_hint")
        row = QHBoxLayout()
        row.setSpacing(14)
        self.chunk_size = QSpinBox()
        self.chunk_size.setRange(300, 4000)
        self.chunk_size.setSingleStep(50)
        row.addWidget(self._labeled("settings.chunk_size", self.chunk_size), 1)
        self.chunk_overlap = QSpinBox()
        self.chunk_overlap.setRange(0, 1000)
        self.chunk_overlap.setSingleStep(10)
        row.addWidget(self._labeled("settings.chunk_overlap", self.chunk_overlap), 1)
        self.top_k = QSpinBox()
        self.top_k.setRange(1, 10)
        self.top_k.setMaximumWidth(140)
        row.addWidget(self._labeled("settings.top_k", self.top_k), 0)
        box.addLayout(row)

        threshold_row = QHBoxLayout()
        threshold_row.setSpacing(14)
        self.match_threshold = QDoubleSpinBox()
        self.match_threshold.setRange(40.0, 99.0)
        self.match_threshold.setSingleStep(1.0)
        self.match_threshold.setDecimals(0)
        self.match_threshold.setSuffix(" %")
        self.match_threshold.setMaximumWidth(140)
        threshold_row.addWidget(
            self._labeled(
                "settings.match_threshold",
                self.match_threshold,
                "settings.match_threshold_hint",
            ),
            1,
        )
        threshold_row.addStretch(1)
        box.addLayout(threshold_row)
        return card

    def _build_privacy_card(self) -> QFrame:
        card, box = self._card("settings.privacy_title")
        self._intro(box, "settings.privacy_hint")

        auto_row = QWidget()
        auto_layout = QHBoxLayout(auto_row)
        auto_layout.setContentsMargins(0, 0, 0, 0)
        auto_layout.setSpacing(8)
        auto_label = QLabel()
        auto_label.setObjectName("FormLabel")
        self._label_pairs.append((auto_label, "settings.auto_answer"))
        auto_layout.addWidget(auto_label, 0, Qt.AlignVCenter)
        auto_layout.addStretch(1)
        self.auto_answer_toggle = ToggleSwitch()
        auto_layout.addWidget(self.auto_answer_toggle, 0, Qt.AlignVCenter)
        box.addWidget(auto_row)
        self._intro(box, "settings.auto_answer_hint")

        note = QLabel()
        note.setObjectName("PrivacyNote")
        note.setWordWrap(True)
        self._hint_pairs.append((note, "settings.store_false_note"))
        box.addWidget(note)

        clear_row = QHBoxLayout()
        self.clear_transcripts_button = QPushButton()
        self.clear_transcripts_button.setObjectName("Danger")
        self.clear_transcripts_button.setCursor(Qt.PointingHandCursor)
        self.clear_transcripts_button.clicked.connect(self._clear_transcripts)
        clear_row.addWidget(self.clear_transcripts_button)
        clear_row.addStretch(1)
        box.addLayout(clear_row)
        self._clear_task = None
        return card

    def _build_data_card(self) -> QFrame:
        card, box = self._card("settings.data_title")
        self._intro(box, "settings.data_hint")
        self.open_data_button = QPushButton()
        self.open_data_button.setIcon(icons.icon("folder", COLORS["TEXT_SOFT"], 14))
        self.open_data_button.setCursor(Qt.PointingHandCursor)
        self.open_data_button.clicked.connect(self._open_data_folder)
        row = QHBoxLayout()
        row.addWidget(self.open_data_button)
        row.addStretch(1)
        box.addLayout(row)
        return card

    def _build_updates_card(self) -> QFrame:
        card, box = self._card("settings.updates_title")
        self._intro(box, "settings.updates_hint")
        row = QHBoxLayout()
        row.setSpacing(8)
        self.check_updates_button = secondary_button("", "refresh")
        self.check_updates_button.clicked.connect(self._check_updates)
        row.addWidget(self.check_updates_button)
        self.install_update_button = primary_button("", "download")
        self.install_update_button.clicked.connect(self._install_update)
        self.install_update_button.setVisible(False)
        row.addWidget(self.install_update_button)
        row.addStretch(1)
        box.addLayout(row)
        self.update_status = QLabel()
        self.update_status.setObjectName("Hint")
        self.update_status.setWordWrap(True)
        box.addWidget(self.update_status)
        self.update_progress = QProgressBar()
        self.update_progress.setRange(0, 0)
        self.update_progress.setTextVisible(False)
        self.update_progress.setVisible(False)
        box.addWidget(self.update_progress)
        return card

    def _build_about_card(self) -> QFrame:
        card, box = self._card("settings.about_title")
        self.about_body = QLabel()
        self.about_body.setObjectName("Hint")
        self.about_body.setWordWrap(True)
        self._hint_pairs.append((self.about_body, "settings.about_body"))
        box.addWidget(self.about_body)
        self.version_label = QLabel()
        self.version_label.setObjectName("Muted")
        box.addWidget(self.version_label)
        return card

    # -- data binding ------------------------------------------------------
    def refresh_from_settings(self) -> None:
        settings = self.services.app_settings
        self._syncing = True
        try:
            provider_index = self.provider_combo.findData(settings.provider)
            self.provider_combo.setCurrentIndex(max(0, provider_index))
            self.base_url_edit.setText(settings.base_url)
            self.model_combo.setCurrentText(settings.model)
            self.temperature.setValue(float(settings.get("ai.temperature", 0.6)))
            self.max_tokens.setValue(int(settings.get("ai.max_tokens", 1024)))
            self._sync_length_combo(self.max_tokens.value())
            language_index = self.response_language_combo.findData(
                settings.response_language
            )
            if language_index >= 0:
                self.response_language_combo.setCurrentIndex(language_index)
            self.auto_answer_toggle.setChecked(settings.auto_answer)
            self.stt_model_edit.setText(settings.stt_model)
            language = settings.get_str("stt.language", "auto")
            stt_index = self.stt_language_combo.findData("" if language == "auto" else language)
            self.stt_language_combo.setCurrentIndex(max(0, stt_index))
            self.diarize_toggle.setChecked(settings.get_bool("stt.diarize", True))
            self.chunk_size.setValue(int(settings.get("kb.chunk_size", 900)))
            self.chunk_overlap.setValue(int(settings.get("kb.chunk_overlap", 150)))
            self.top_k.setValue(int(settings.get("kb.top_k", 4)))
            self.match_threshold.setValue(
                round(float(settings.get("qa.match_threshold", 0.78)) * 100)
            )
            index = self.language_combo.findData(self._tr.language)
            if index >= 0:
                self.language_combo.setCurrentIndex(index)
            self._load_mics(settings.get_str("stt.device", ""))
            self._sync_key_ui()
            self._set_test_state("idle")
        finally:
            self._syncing = False

    def _sync_length_combo(self, tokens: int) -> None:
        index = self.response_length_combo.findData(int(tokens))
        if index < 0:
            index = self.response_length_combo.findData(-1)
        self._syncing = True
        try:
            self.response_length_combo.setCurrentIndex(max(0, index))
        finally:
            self._syncing = False

    def _on_response_length(self, _index: int) -> None:
        if self._syncing:
            return
        tokens = self.response_length_combo.currentData()
        if isinstance(tokens, int) and tokens > 0:
            self.max_tokens.setValue(tokens)

    def _on_provider_changed(self, _index: int) -> None:
        if self._syncing:
            return
        provider = self.provider_combo.currentData()
        if not provider:
            return
        spec = provider_spec(provider)
        if provider != "custom":
            self.base_url_edit.setText(spec.base_url)
            self.model_combo.setCurrentText(spec.model)
            self.stt_model_edit.setText(spec.stt_model)
        self._sync_key_ui(provider)

    def _load_mics(self, selected: str = "") -> None:
        names = AudioRecorder.device_names()
        self._syncing = True
        try:
            self.mic_combo.clear()
            self.mic_combo.addItem(self._tr.tr("settings.mic_default"), "")
            for name in names:
                self.mic_combo.addItem(name, name)
            index = self.mic_combo.findData(selected) if selected else 0
            self.mic_combo.setCurrentIndex(max(0, index))
        finally:
            self._syncing = False

    def _sync_key_ui(self, provider: str | None = None) -> None:
        settings = self.services.app_settings
        provider = provider or settings.provider
        source = settings.api_key_source_for(provider)
        self.env_hint.setVisible(source == "environment")
        self.clear_key_button.setVisible(source == "stored")
        spec = provider_spec(provider)
        self.get_key_button.setVisible(bool(spec.key_url) and spec.requires_key)
        self.key_edit.clear()
        if settings.has_api_key_for(provider):
            self.key_edit.setPlaceholderText(
                settings.masked_api_key_for(provider) or "••••••••"
            )
        elif not spec.requires_key:
            self.key_edit.setPlaceholderText(self._tr.tr("settings.api_key_not_needed"))
        else:
            self.key_edit.setPlaceholderText(
                self._tr.tr("settings.api_key_placeholder")
            )

    def _toggle_key_visibility(self) -> None:
        if self.key_edit.echoMode() == QLineEdit.Password:
            self.key_edit.setEchoMode(QLineEdit.Normal)
            self.eye_button.setIcon(icons.icon("eye-off", COLORS["MUTED"], 16))
        else:
            self.key_edit.setEchoMode(QLineEdit.Password)
            self.eye_button.setIcon(icons.icon("eye", COLORS["MUTED"], 16))

    def _on_language_selected(self, _index: int) -> None:
        if self._syncing:
            return
        code = self.language_combo.currentData()
        if code:
            self.language_change_requested.emit(code)

    # -- actions -----------------------------------------------------------
    def _collect_values(self) -> dict | None:
        base_url = self.base_url_edit.text().strip().rstrip("/")
        model = self.model_combo.currentText().strip()
        stt_model = self.stt_model_edit.text().strip()
        if not (base_url.startswith("http://") or base_url.startswith("https://")):
            self.notify.emit(self._tr.tr("settings.invalid_url"), "error")
            return None
        if not model:
            self.notify.emit(self._tr.tr("settings.invalid_model"), "error")
            return None
        if not stt_model:
            self.notify.emit(self._tr.tr("settings.invalid_model"), "error")
            return None
        return {
            "ai.provider": self.provider_combo.currentData() or "xai",
            "ai.base_url": base_url,
            "ai.model": model,
            "ai.temperature": round(self.temperature.value(), 2),
            "ai.max_tokens": int(self.max_tokens.value()),
            "ai.language": self.response_language_combo.currentData() or "fr",
            "copilot.auto_answer": self.auto_answer_toggle.isChecked(),
            "stt.model": stt_model,
            "stt.device": self.mic_combo.currentData() or "",
            "stt.language": self.stt_language_combo.currentData() or "auto",
            "stt.diarize": self.diarize_toggle.isChecked(),
            "kb.chunk_size": int(self.chunk_size.value()),
            "kb.chunk_overlap": int(self.chunk_overlap.value()),
            "kb.top_k": int(self.top_k.value()),
            "qa.match_threshold": round(self.match_threshold.value() / 100, 2),
        }

    def _save(self, show_toast: bool = True) -> bool:
        values = self._collect_values()
        if values is None:
            return False
        settings = self.services.app_settings
        settings.update(values)
        key = self.key_edit.text().strip()
        if key:
            settings.set_api_key(key, provider=values["ai.provider"])
        self._sync_key_ui(values["ai.provider"])
        if show_toast:
            self.notify.emit(self._tr.tr("settings.saved"), "success")
        return True

    def _test_connection(self) -> None:
        if not self._save(show_toast=False):
            return
        settings = self.services.app_settings
        if not settings.ai_ready:
            self._set_test_state("needs_key")
            return
        self.test_button.setEnabled(False)
        self._set_test_state("testing")
        model = settings.model
        handle = self.services.runner.submit(
            lambda: self.services.ai.test_connection(model)
        )
        self._test_task = handle
        handle.succeeded.connect(self._on_test_ok)
        handle.failed.connect(self._on_test_failed)
        handle.finished.connect(self._on_test_finished)

    def _on_test_ok(self, reply: str) -> None:
        self._set_test_state("ok", str(reply)[:120])

    def _on_test_failed(self, message: str) -> None:
        self._set_test_state("error", message)

    def _on_test_finished(self) -> None:
        self._test_task = None
        self.test_button.setEnabled(True)

    def _set_test_state(self, state: str, detail: str = "") -> None:
        self._test_state = state
        self._test_detail = detail
        self._update_test_label()

    def _update_test_label(self) -> None:
        state = self._test_state
        if state == "testing":
            self.test_status.setText(self._tr.tr("settings.testing"))
            self.test_status.setStyleSheet(f"color: {COLORS['MUTED']};")
        elif state == "ok":
            self.test_status.setText(self._tr.tr("settings.test_ok", reply=self._test_detail))
            self.test_status.setStyleSheet(f"color: {COLORS['SUCCESS']};")
        elif state == "needs_key":
            self.test_status.setText(self._tr.tr("settings.test_needs_key"))
            self.test_status.setStyleSheet(f"color: {COLORS['WARNING']};")
        elif state == "error":
            self.test_status.setText(self._test_detail)
            self.test_status.setStyleSheet(f"color: {COLORS['DANGER']};")
        else:
            self.test_status.setText("")
            self.test_status.setStyleSheet("")

    def _open_key_page(self) -> None:
        provider = self.provider_combo.currentData() or self.services.app_settings.provider
        url = provider_spec(provider).key_url
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def _clear_key(self) -> None:
        if not ConfirmDialog.ask(
            self.window(),
            self._tr.tr("settings.clear_key"),
            self._tr.tr("settings.api_key_hint"),
            self._tr.tr("settings.clear_key"),
            self._tr.tr("dialog.cancel"),
        ):
            return
        provider = self.provider_combo.currentData() or self.services.app_settings.provider
        self.services.app_settings.set_api_key(None, provider=provider)
        self._sync_key_ui(provider)
        self.notify.emit(self._tr.tr("settings.key_removed"), "success")

    def _clear_transcripts(self) -> None:
        if not ConfirmDialog.ask(
            self.window(),
            self._tr.tr("settings.clear_transcripts_title"),
            self._tr.tr("settings.clear_transcripts_body"),
            self._tr.tr("settings.clear_transcripts"),
            self._tr.tr("dialog.cancel"),
        ):
            return
        self.clear_transcripts_button.setEnabled(False)
        handle = self.services.runner.submit_blocking(
            self.services.copilot.clear_all_transcripts
        )
        self._clear_task = handle
        handle.succeeded.connect(self._on_cleared)
        handle.failed.connect(self._on_clear_failed)
        handle.finished.connect(self._on_clear_finished)

    def _on_cleared(self, _count: int) -> None:
        if self.sender() is not self._clear_task:
            return
        self.notify.emit(self._tr.tr("settings.clear_transcripts_done"), "success")

    def _on_clear_failed(self, message: str) -> None:
        if self.sender() is not self._clear_task:
            return
        self.notify.emit(str(message), "error")

    def _on_clear_finished(self) -> None:
        if self.sender() is not self._clear_task:
            return
        self._clear_task = None
        self.clear_transcripts_button.setEnabled(True)

    def _open_data_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.data_dir())))

    # -- updates -----------------------------------------------------------
    def _check_updates(self) -> None:
        if self._update_task is not None:
            return
        self.check_updates_button.setEnabled(False)
        self._set_update_state("checking")
        handle = self.services.runner.submit(self.services.updates.check)
        self._update_task = handle
        handle.succeeded.connect(self._on_update_checked)
        handle.failed.connect(self._on_update_failed)
        handle.finished.connect(self._on_update_check_finished)

    def _on_update_checked(self, info) -> None:
        if self.sender() is not self._update_task:
            return
        self._update_info = info
        if info is None:
            self._set_update_state("uptodate")
        elif paths.is_frozen():
            self._set_update_state("available")
        else:
            self._set_update_state("dev")

    def _on_update_failed(self, message: str) -> None:
        if self.sender() is not self._update_task:
            return
        self._set_update_state("error", str(message))

    def _on_update_check_finished(self) -> None:
        if self.sender() is not self._update_task:
            return
        self._update_task = None
        self.check_updates_button.setEnabled(True)

    def _install_update(self) -> None:
        info = self._update_info
        if info is None or not paths.is_frozen():
            return
        if not ConfirmDialog.ask(
            self.window(),
            self._tr.tr("settings.updates_confirm_title"),
            self._tr.tr("settings.updates_confirm_body", version=info.version),
            self._tr.tr("settings.updates_install"),
            self._tr.tr("dialog.cancel"),
        ):
            return
        self.check_updates_button.setEnabled(False)
        self._set_update_state("downloading")
        handle = self.services.runner.submit(
            lambda info=info: self.services.updates.download(info)
        )
        self._update_task = handle
        handle.succeeded.connect(self._on_update_downloaded)
        handle.failed.connect(self._on_update_failed)
        handle.finished.connect(self._on_update_finished)

    def _on_update_downloaded(self, installer) -> None:
        if self.sender() is not self._update_task:
            return
        self._set_update_state("installing")
        try:
            self.services.updates.install(installer)
        except Exception as exc:  # noqa: BLE001 - surface the failure in the UI
            self._set_update_state("error", str(exc))
            return
        self._update_started = True
        QTimer.singleShot(400, QApplication.quit)

    def _on_update_finished(self) -> None:
        if self.sender() is not self._update_task:
            return
        self._update_task = None
        if self._update_started:
            return
        self.check_updates_button.setEnabled(True)
        self._render_update_state()

    def _set_update_state(self, state: str, detail: str = "") -> None:
        self._update_state = state
        self._update_detail = detail
        self.update_progress.setVisible(state == "downloading")
        self._render_update_state()

    def _render_update_state(self) -> None:
        state = self._update_state
        info = self._update_info
        version = info.version if info is not None else APP_VERSION
        color = ""
        if state == "checking":
            text, color = self._tr.tr("settings.updates_checking"), COLORS["MUTED"]
        elif state == "uptodate":
            text = self._tr.tr("settings.updates_up_to_date", version=APP_VERSION)
            color = COLORS["SUCCESS"]
        elif state == "available":
            text = self._tr.tr("settings.updates_available", version=version)
            color = COLORS["SUCCESS"]
        elif state == "dev":
            text = self._tr.tr("settings.updates_dev", version=version)
            color = COLORS["WARNING"]
        elif state == "downloading":
            text, color = self._tr.tr("settings.updates_downloading"), COLORS["MUTED"]
        elif state == "installing":
            text, color = self._tr.tr("settings.updates_installing"), COLORS["SUCCESS"]
        elif state == "error":
            text = self._tr.tr("settings.updates_failed", message=self._update_detail)
            color = COLORS["DANGER"]
        else:
            text = ""
        self.update_status.setText(text)
        self.update_status.setStyleSheet(f"color: {color};" if color else "")
        self.install_update_button.setVisible(state == "available")
        self.install_update_button.setEnabled(state == "available")

    def save_current(self) -> None:
        self._save(show_toast=True)

    # -- lifecycle ---------------------------------------------------------
    def on_shown(self) -> None:
        self._load_mics(self.mic_combo.currentData())
        self._sync_key_ui(self.provider_combo.currentData())

    def retranslate(self) -> None:
        self.header.retranslate()
        for label, key in self._label_pairs:
            label.setText(self._tr.tr(key))
        for hint, key in self._hint_pairs:
            hint.setText(self._tr.tr(key))
        for title, key in self._card_titles:
            title.setText(self._tr.tr(key))
        for index in range(self.provider_combo.count()):
            provider = self.provider_combo.itemData(index)
            self.provider_combo.setItemText(
                index, self._tr.tr(f"provider.{provider}")
            )
        self.save_button.setText(self._tr.tr("common.save"))
        self.test_button.setText(self._tr.tr("settings.test"))
        self.get_key_button.setText(self._tr.tr("settings.get_key"))
        self.clear_key_button.setText(self._tr.tr("settings.clear_key"))
        self.open_data_button.setText(self._tr.tr("settings.open_data"))
        self.check_updates_button.setText(self._tr.tr("settings.updates_check"))
        self.install_update_button.setText(self._tr.tr("settings.updates_install"))
        self._render_update_state()
        self.clear_transcripts_button.setText(
            self._tr.tr("settings.clear_transcripts")
        )
        length_labels = {
            "short": self._tr.tr("settings.length_short"),
            "standard": self._tr.tr("settings.length_standard"),
            "detailed": self._tr.tr("settings.length_detailed"),
            "custom": self._tr.tr("settings.length_custom"),
        }
        for index in range(self.response_length_combo.count()):
            tokens = self.response_length_combo.itemData(index)
            if tokens == -1:
                text = length_labels["custom"]
            elif tokens == 512:
                text = length_labels["short"]
            elif tokens == 1024:
                text = length_labels["standard"]
            else:
                text = length_labels["detailed"]
            self.response_length_combo.setItemText(index, text)
        self.mic_refresh.setToolTip(self._tr.tr("settings.refresh_devices"))
        self.eye_button.setToolTip(self._tr.tr("settings.api_key"))
        self.version_label.setText(self._tr.tr("settings.version", version=APP_VERSION))
        default_index = self.mic_combo.findData("")
        if default_index >= 0:
            self.mic_combo.setItemText(default_index, self._tr.tr("settings.mic_default"))
        stt_labels = {
            "": self._tr.tr("transcript.language_auto"),
            "en": self._tr.tr("transcript.language_en"),
            "fr": self._tr.tr("transcript.language_fr"),
            "ar": self._tr.tr("transcript.language_ar"),
        }
        for index in range(self.stt_language_combo.count()):
            code = self.stt_language_combo.itemData(index)
            self.stt_language_combo.setItemText(index, stt_labels.get(code, str(code)))
        self._syncing = True
        index = self.language_combo.findData(self._tr.language)
        if index >= 0:
            self.language_combo.setCurrentIndex(index)
        self._syncing = False
        self._sync_key_ui()
        self._update_test_label()
