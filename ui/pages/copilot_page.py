"""Main copilot workspace: transcript + grounded chat."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.exceptions import AppError, TranscriptionError, ValidationError
from models.entities import Message, Session, Transcript
from services.container import ServiceContainer
from services.question_engine import QuestionAnalysis
from transcription.audio_recorder import AudioRecorder
from transcription.models import LiveUpdate, TranscriptSegment
from transcription.loopback import is_available as loopback_available
from transcription.streaming import BatchLiveSession, LiveSession
from ui import icons
from ui.base import BasePage, PageHeader, StatusPill, icon_button, primary_button
from ui.dialogs.confirm import ConfirmDialog
from ui.theme import COLORS
from ui.widgets.chat_view import ChatView
from ui.widgets.composer import Composer
from ui.widgets.transcript_panel import TranscriptPanel


class _LiveBridge(QObject):
    """Marshals loop-thread callbacks onto the GUI thread via queued signals."""

    update = Signal(object)
    error = Signal(str)
    closed = Signal()


_LIVE_TAIL_SEGMENTS = 6
_LIVE_TAIL_CHARS = 900
# A detected question is answered only once the speaker has stopped and every
# captured chunk has been transcribed, otherwise a question split across two
# batch chunks would receive two separate answers.
_QUESTION_SETTLE_MS = 600
_QUESTION_RECHECK_MS = 300
# If the audio buffer never looks quiet (call background noise), stop holding
# the answer after this short delay instead of waiting for the end of the call.
_QUESTION_MAX_HOLD = 2.0


class CopilotPage(BasePage):
    request_page = Signal(str)
    compact_requested = Signal()
    live_question = Signal(str)
    live_answer_delta = Signal(str)
    live_answer_ready = Signal(str)
    listening_changed = Signal(bool)

    def __init__(self, services: ServiceContainer, tr, parent=None) -> None:
        super().__init__(parent)
        self.services = services
        self._tr = tr
        self._session: Session | None = None
        self._last_transcript_text = ""
        self._busy = 0
        self._streaming = False
        self._stream_used = False
        self._stt_pending = False
        self._stt_task = None
        self._request_task = None
        self._record_started = 0.0
        self._live_session: LiveSession | None = None
        self._live_bridge: _LiveBridge | None = None
        self._live_connected = False
        self._live_failed = False
        self._live_segments = 0
        self._pending_wav: Path | None = None
        self._live_partial_text = ""
        self._live_tail: list[str] = []
        self._auto_scan: list[str] = []
        self._auto_handle = None
        self._auto_pending: QuestionAnalysis | None = None
        self._pending_analysis: QuestionAnalysis | None = None
        self._last_auto_key = ""
        self._last_auto_at = 0.0
        self._auto_user_pending = False
        self._auto_stream_used = False
        self._compact_question = ""
        self._compact_answer = ""
        self._question_held_since = 0.0
        self._question_flush_serial = 0

        self._recorder = AudioRecorder(self)
        self._recorder.level_changed.connect(self._on_level)
        self._recorder.audio_frame.connect(self._on_audio_frame)
        self._record_timer = QTimer(self)
        self._record_timer.setInterval(250)
        self._record_timer.timeout.connect(self._tick_recording)

        self._partial_timer = QTimer(self)
        self._partial_timer.setSingleShot(True)
        self._partial_timer.setInterval(400)
        self._partial_timer.timeout.connect(self._answer_partial)

        # Batch STT cuts audio into chunks, so a question can be split across
        # two finalized segments. The timer only schedules a check: the answer
        # itself waits until the live session has no captured speech left.
        self._question_timer = QTimer(self)
        self._question_timer.setSingleShot(True)
        self._question_timer.setInterval(_QUESTION_SETTLE_MS)
        self._question_timer.timeout.connect(self._fire_pending_question)

        self._build_ui()
        self._load_devices()
        self._load_preferences()
        self.update_setup_visibility(self.services.app_settings.ai_ready)
        self.services.app_settings.api_key_changed.connect(self.update_setup_visibility)
        self.retranslate()

    # -- construction ------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(14)

        self.header = PageHeader(self._tr, "copilot.title", "copilot.subtitle")
        self.session_pill = StatusPill()
        self.session_pill.set_kind("accent", "")
        self.session_pill.setMaximumWidth(260)
        self.header.add_action(self.session_pill)

        self.compact_button = icon_button("expand", "", COLORS["FAINT"], 16)
        self.compact_button.clicked.connect(self.compact_requested.emit)
        self.header.add_action(self.compact_button)
        self.new_button = primary_button("", "plus")
        self.new_button.clicked.connect(self._new_session)
        self.header.add_action(self.new_button)
        layout.addWidget(self.header)

        self.setup_bar = QFrame()
        self.setup_bar.setObjectName("SetupBar")
        setup_layout = QHBoxLayout(self.setup_bar)
        setup_layout.setContentsMargins(14, 10, 12, 10)
        setup_layout.setSpacing(12)
        key_icon = QLabel()
        key_icon.setPixmap(icons.pixmap("key", COLORS["WARNING"], 18))
        key_icon.setFixedSize(18, 18)
        setup_layout.addWidget(key_icon, 0, Qt.AlignVCenter)
        setup_texts = QVBoxLayout()
        setup_texts.setSpacing(1)
        self.setup_title = QLabel()
        self.setup_title.setObjectName("SetupTitle")
        self.setup_body = QLabel()
        self.setup_body.setObjectName("SetupBody")
        self.setup_body.setWordWrap(True)
        setup_texts.addWidget(self.setup_title)
        setup_texts.addWidget(self.setup_body)
        setup_layout.addLayout(setup_texts, 1)
        self.setup_button = QPushButton()
        self.setup_button.clicked.connect(lambda: self.request_page.emit("settings"))
        setup_layout.addWidget(self.setup_button, 0, Qt.AlignVCenter)
        layout.addWidget(self.setup_bar)

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(14)

        self.transcript = TranscriptPanel(self._tr)
        self.transcript.mic_clicked.connect(self._toggle_recording)
        self.transcript.clear_requested.connect(self._clear_transcript)
        self.transcript.device_changed.connect(self._on_device_changed)
        self.transcript.refresh_devices_requested.connect(self._load_devices)
        self.transcript.language_changed.connect(self._on_language_changed)
        self.transcript.file_requested.connect(self._import_audio_file)
        self.transcript.auto_answer_toggled.connect(self._on_auto_answer_toggled)
        self.splitter.addWidget(self.transcript)

        chat_card = QFrame()
        chat_card.setObjectName("Card")
        chat_layout = QVBoxLayout(chat_card)
        chat_layout.setContentsMargins(16, 14, 16, 12)
        chat_layout.setSpacing(10)

        answers_header = QHBoxLayout()
        answers_header.setSpacing(8)
        self.answers_title = QLabel()
        self.answers_title.setObjectName("SectionTitle")
        answers_header.addWidget(self.answers_title)
        answers_header.addStretch(1)
        chat_layout.addLayout(answers_header)

        self.chat = ChatView(self._tr)
        self.chat.installEventFilter(self)
        chat_layout.addWidget(self.chat, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.answer_button = self._chip("bolt")
        self.answer_button.clicked.connect(self._answer_latest)
        self.summary_button = self._chip("sparkles")
        self.summary_button.clicked.connect(self._summarize)
        self.followup_button = self._chip("chat")
        self.followup_button.clicked.connect(self._followups)
        actions.addWidget(self.answer_button)
        actions.addWidget(self.summary_button)
        actions.addWidget(self.followup_button)
        actions.addStretch(1)
        chat_layout.addLayout(actions)
        self._chips = (
            (self.answer_button, "copilot.answer_latest"),
            (self.summary_button, "copilot.summarize"),
            (self.followup_button, "copilot.followups"),
        )

        self.composer = Composer(self._tr)
        self.composer.submitted.connect(self._ask)
        chat_layout.addWidget(self.composer)

        self.splitter.addWidget(chat_card)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([390, 850])
        layout.addWidget(self.splitter, 1)

        self._update_session_pill()

    def _chip(self, icon_name: str) -> QPushButton:
        button = QPushButton()
        button.setObjectName("Chip")
        button.setIcon(icons.icon(icon_name, COLORS["ACCENT_TEXT"], 14))
        button.setCursor(Qt.PointingHandCursor)
        return button

    def _sync_action_chips(self) -> None:
        icons_only = self.chat.width() < 560
        for button, key in self._chips:
            text = self._tr.tr(key)
            button.setText("" if icons_only else text)
            button.setToolTip(text)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.chat and event.type() == QEvent.Resize:
            self._sync_action_chips()
        return super().eventFilter(obj, event)

    # -- preferences -------------------------------------------------------
    def _load_preferences(self) -> None:
        self.transcript.set_auto_answer(self.services.app_settings.auto_answer)
        self.transcript.set_language(self.services.app_settings.get_str("stt.language", "auto"))

    def _load_devices(self) -> None:
        names = AudioRecorder.device_names()
        loopback_label = ""
        if loopback_available():
            loopback_label = self._tr.tr("transcript.loopback_device")
        self.transcript.set_devices(
            names,
            self.services.app_settings.get_str("stt.device", ""),
            loopback_label=loopback_label,
        )

    def _on_device_changed(self, name: str) -> None:
        self.services.app_settings.set("stt.device", name)

    def _on_language_changed(self, language: str) -> None:
        self.services.app_settings.set("stt.language", language or "auto")

    def _on_auto_answer_toggled(self, enabled: bool) -> None:
        self.services.app_settings.set_auto_answer(enabled)

    def _on_level(self, level: float) -> None:
        self.transcript.set_level(level)

    def update_setup_visibility(self, has_key: bool) -> None:
        self.setup_bar.setVisible(not has_key)

    # -- sessions ----------------------------------------------------------
    def _ensure_session(self) -> Session:
        if self._session is None:
            self._session = self.services.copilot.create_session(self._tr.language)
            self._update_session_pill()
        return self._session

    def _update_session_pill(self) -> None:
        self.session_pill.setVisible(self._session is not None)
        if self._session is None:
            title = self._tr.tr("copilot.untitled")
        else:
            title = self._session.title.strip() or self._tr.tr("copilot.untitled")
        metrics = self.session_pill.fontMetrics()
        self.session_pill.setText(metrics.elidedText(title, Qt.ElideRight, 230))
        self.session_pill.setToolTip(self._tr.tr("copilot.session_pill_tooltip"))

    def _refresh_session(self) -> None:
        if self._session is None:
            return
        fresh = self.services.copilot.get_session(self._session.id)
        if fresh is not None:
            self._session = fresh
        self._update_session_pill()

    def _reset_workspace(self) -> None:
        self._teardown_live()
        if self._recorder.is_recording:
            self._recorder.cancel()
        self._record_timer.stop()
        self._partial_timer.stop()
        self._cancel_auto_answer()
        self.transcript.set_recording(False)
        self.transcript.set_state("idle")
        self.transcript.set_record_enabled(True)
        self._stt_pending = False
        self._pending_wav = None
        self._live_partial_text = ""
        self._live_tail.clear()
        self._auto_scan.clear()
        self._pending_analysis = None
        self._last_auto_key = ""
        self._last_auto_at = 0.0
        self._session = None
        self._last_transcript_text = ""
        self.services.question_engine.reset_session()
        self.chat.clear()
        self.chat.hide_typing()
        self.transcript.clear_segments()
        self._update_session_pill()

    def new_session(self) -> None:
        self._reset_workspace()
        self.composer.focus()

    def toggle_recording(self) -> None:
        self._toggle_recording()

    @property
    def is_listening(self) -> bool:
        return self._recorder.is_recording or self._live_session is not None

    @property
    def compact_question(self) -> str:
        return self._compact_question

    @property
    def compact_answer(self) -> str:
        return self._compact_answer

    def _new_session(self) -> None:
        self.new_session()

    def handle_session_deleted(self, session_id: str) -> None:
        if self._session is not None and self._session.id == session_id:
            self._reset_workspace()

    def load_session(self, session_id: str) -> None:
        try:
            session, messages, transcripts = self.services.copilot.load_session(session_id)
        except ValidationError as exc:
            self.notify.emit(str(exc), "error")
            return
        self._reset_workspace()
        self._session = session
        self._last_transcript_text = transcripts[-1].text if transcripts else ""
        self.chat.load(messages)
        for transcript in transcripts:
            self.transcript.add_segment(
                transcript.text, transcript.created_at, transcript.speaker
            )
        self._update_session_pill()
        self.services.copilot.set_language(session.id, self._tr.language)

    # -- chat --------------------------------------------------------------
    def _has_key(self) -> bool:
        if self.services.app_settings.ai_ready:
            return True
        self.notify.emit(self._tr.tr("settings.key_required"), "warning")
        self.request_page.emit("settings")
        return False

    def _begin_request(self) -> None:
        self._busy += 1
        self.composer.set_busy(True)
        for button in (self.answer_button, self.summary_button, self.followup_button):
            button.setEnabled(False)

    def _end_request(self) -> None:
        self._busy = max(0, self._busy - 1)
        if self._busy == 0:
            self.composer.set_busy(False)
            for button in (self.answer_button, self.summary_button, self.followup_button):
                button.setEnabled(True)

    def _submit_request(self, coro_factory, on_success) -> None:
        handle = self.services.runner.submit(coro_factory)
        self._request_task = handle
        handle.succeeded.connect(on_success)
        handle.failed.connect(self._on_request_failed)
        handle.finished.connect(self._on_request_finished)

    def _submit_streaming_request(self, coro_factory, on_success) -> None:
        handle = self.services.runner.submit_stream(coro_factory)
        self._request_task = handle
        self._streaming = True
        self._stream_used = False
        handle.delta.connect(self._on_stream_delta)
        handle.succeeded.connect(on_success)
        handle.failed.connect(self._on_request_failed)
        handle.finished.connect(self._on_request_finished)

    def _on_stream_delta(self, delta: str) -> None:
        if not delta:
            return
        if not self._stream_used:
            self._stream_used = True
            self.chat.hide_typing()
            self.chat.begin_stream()
        self.chat.append_stream(delta)

    def _ask(self, text: str) -> None:
        if self._busy:
            return
        if not self._has_key():
            return
        self._partial_timer.stop()
        self._question_timer.stop()
        self._cancel_auto_answer()
        session = self._ensure_session()
        self.services.copilot.set_language(session.id, self._tr.language)
        self.chat.add_message("user", text)
        self.chat.show_typing()
        self._begin_request()
        session_id, language = session.id, self._tr.language
        self._submit_streaming_request(
            lambda on_delta: self.services.copilot.ask_stream(
                session_id, text, language, on_delta
            ),
            self._on_answer_ready,
        )

    def _on_answer_ready(self, message: Message) -> None:
        self.chat.hide_typing()
        if self._session is not None and self._session.id == message.session_id:
            if self._stream_used:
                self.chat.finish_stream(message.content, message.meta, message.created_at)
            else:
                self.chat.add_message(
                    "assistant", message.content, message.meta, message.created_at
                )
            self._refresh_session()
        elif self._stream_used:
            self.chat.cancel_stream()

    def _on_request_failed(self, message: str) -> None:
        self.chat.hide_typing()
        if self._stream_used:
            self.chat.cancel_stream()
        self.notify.emit(message, "error")

    def _on_request_finished(self) -> None:
        self.chat.hide_typing()
        self._streaming = False
        self._stream_used = False
        self._end_request()
        self._request_task = None
        self._drain_auto_pending()

    def _answer_latest(self) -> None:
        if self._busy or not self._has_key():
            return
        if self._session is None or not self._last_transcript_text:
            self.notify.emit(self._tr.tr("transcript.empty"), "warning")
            return
        self._partial_timer.stop()
        self._question_timer.stop()
        self._cancel_auto_answer()
        question = self._live_tail_text() or self._last_transcript_text
        analysis = self.services.question_engine.analyze(question)
        display = analysis.text if analysis is not None else question
        meta = {"auto": True}
        if analysis is not None:
            meta["topic"] = analysis.topic
            meta["follow_up"] = analysis.is_follow_up
        self.chat.add_message("user", display, meta)
        self.chat.show_typing()
        self._begin_request()
        session_id, language = self._session.id, self._tr.language
        self._submit_streaming_request(
            lambda on_delta: self.services.copilot.auto_answer_stream(
                session_id, language, on_delta, question=question, analysis=analysis
            ),
            self._on_answer_ready,
        )

    def _summarize(self) -> None:
        self._transcript_task("copilot.summary_label", "summarize")

    def _followups(self) -> None:
        self._transcript_task("copilot.followups_label", "followups", needs_transcript=False)

    def _transcript_task(self, label_key: str, kind: str, needs_transcript: bool = True) -> None:
        if self._busy or not self._has_key():
            return
        if needs_transcript and (self._session is None or not self._last_transcript_text):
            self.notify.emit(self._tr.tr("transcript.empty"), "warning")
            return
        self._partial_timer.stop()
        self._question_timer.stop()
        self._cancel_auto_answer()
        session = self._ensure_session()
        label = self._tr.tr(label_key)
        self.chat.add_message("user", label, {"task": kind})
        self.chat.show_typing()
        self._begin_request()
        session_id, language = session.id, self._tr.language
        if kind == "summarize":
            factory = lambda: self.services.copilot.summarize(session_id, language, label)  # noqa: E731
        else:
            factory = lambda: self.services.copilot.followups(session_id, language, label)  # noqa: E731
        self._submit_request(factory, self._on_answer_ready)

    # -- recording ---------------------------------------------------------
    def _toggle_recording(self) -> None:
        if self._live_session is not None or self._recorder.is_recording:
            self._stop_recording()
        else:
            self._start_recording()

    def _start_recording(self) -> None:
        if self._stt_pending or self._live_session is not None:
            return
        if not self._has_key():
            return
        if not ConfirmDialog.ask(
            self.window(),
            self._tr.tr("transcript.consent_title"),
            self._tr.tr("transcript.consent_body"),
            self._tr.tr("transcript.consent_accept"),
            self._tr.tr("dialog.cancel"),
            danger=False,
        ):
            return
        self._ensure_session()
        try:
            self._recorder.start(self.transcript.selected_device())
        except TranscriptionError as exc:
            self.notify.emit(str(exc), "error")
            return
        except Exception as exc:  # noqa: BLE001 - audio backend failures
            self.notify.emit(str(exc), "error")
            return

        bridge = _LiveBridge(self)
        bridge.update.connect(lambda update, b=bridge: self._on_live_update(b, update))
        bridge.error.connect(lambda message, b=bridge: self._on_live_error(b, message))
        bridge.closed.connect(lambda b=bridge: self._on_live_closed(b))
        self._live_bridge = bridge
        self._live_connected = False
        self._live_failed = False
        self._live_segments = 0
        self._pending_wav = None
        self._live_partial_text = ""
        self._live_tail.clear()
        self._auto_scan.clear()
        self._pending_analysis = None
        self._last_auto_key = ""
        self._last_auto_at = 0.0
        self._partial_timer.stop()
        self._question_timer.stop()
        self._question_held_since = 0.0
        self._question_flush_serial = 0
        self.services.question_engine.reset_session()
        self._record_started = time.monotonic()

        try:
            self._live_session = self.services.copilot.start_live(
                self.services.runner.loop,
                on_update=bridge.update.emit,
                on_error=bridge.error.emit,
                on_close=bridge.closed.emit,
                source_rate=self._recorder.sample_rate,
                source_channels=self._recorder.channels,
            )
        except Exception as exc:  # noqa: BLE001 - surface setup failures
            self._teardown_live()
            self._recorder.cancel()
            self.notify.emit(str(exc), "error")
            return
        if self._live_bridge is not bridge:
            # The session closed while it was being handed back to the UI.
            self._live_session = None
            self._recorder.cancel()
            return

        self._record_timer.start()
        self.transcript.set_recording(True)
        self.transcript.set_state("connecting", 0.0)
        self.transcript.set_record_enabled(True)
        self.listening_changed.emit(True)

    def _on_audio_frame(self, data: bytes) -> None:
        session = self._live_session
        if session is not None:
            session.push_audio(data)

    def _tick_recording(self) -> None:
        if not self._recorder.is_recording:
            return
        state = "live" if self._live_connected else "connecting"
        self.transcript.set_state(state, time.monotonic() - self._record_started)

    def _stop_recording(self) -> None:
        if not self._recorder.is_recording and self._live_session is None:
            return
        self.listening_changed.emit(False)
        self._record_timer.stop()
        try:
            self._pending_wav = self._recorder.stop()
        except TranscriptionError as exc:
            self.transcript.set_recording(False)
            self.transcript.set_state("idle")
            self.notify.emit(str(exc), "error")
            return
        self.transcript.set_recording(False)

        session = self._live_session
        if session is not None:
            self.transcript.set_state("finalizing")
            self.transcript.set_record_enabled(False)
            session.stop()
            return
        path = self._pending_wav
        self._pending_wav = None
        if path is None:
            self.transcript.set_state("idle")
            return
        self._fallback_transcribe(path)

    def _teardown_live(self) -> None:
        session = self._live_session
        bridge = self._live_bridge
        self._question_timer.stop()
        self._question_held_since = 0.0
        self._question_flush_serial = 0
        self._live_session = None
        self._live_bridge = None
        self._live_connected = False
        self._live_failed = False
        self._live_segments = 0
        if session is not None:
            session.cancel()
        if bridge is not None:
            bridge.blockSignals(True)
            bridge.deleteLater()
        self.listening_changed.emit(False)

    def _on_live_update(self, bridge: _LiveBridge, update: LiveUpdate) -> None:
        if bridge is not self._live_bridge or self._session is None:
            return
        if update.partial_text or update.segments:
            self._live_connected = True
            if self._recorder.is_recording:
                self.transcript.set_state("live", time.monotonic() - self._record_started)
        self.transcript.set_partial(update.partial_text, update.speaker)
        self._live_partial_text = update.partial_text or ""
        self._schedule_partial_answer()
        for segment in update.segments:
            self._store_live_segment(segment)

    def _schedule_partial_answer(self) -> None:
        if (
            not self.services.app_settings.auto_answer
            or not self._live_partial_text.strip()
            or self._busy
        ):
            self._partial_timer.stop()
            return
        self._partial_timer.start()

    def _answer_partial(self) -> None:
        if (
            not self.services.app_settings.auto_answer
            or self._busy
            or self._session is None
            or not self.services.app_settings.ai_ready
        ):
            return
        analysis = self.services.question_engine.analyze_partial(
            self._live_partial_text
        )
        if analysis is None:
            return
        if not self.services.question_engine.should_answer(analysis):
            return
        self._auto_answer(analysis)

    @staticmethod
    def _append_window(window: list[str], text: str) -> str:
        cleaned = " ".join((text or "").split())
        if cleaned:
            window.append(cleaned)
        while len(window) > _LIVE_TAIL_SEGMENTS:
            window.pop(0)
        while len(window) > 1 and len(" ".join(window)) > _LIVE_TAIL_CHARS:
            window.pop(0)
        return " ".join(window)

    def _live_tail_text(self) -> str:
        return " ".join(self._live_tail)

    def _pending_question_text(self) -> str:
        return " ".join(self._auto_scan)

    def _store_live_segment(self, segment: TranscriptSegment) -> None:
        if self._session is None:
            return
        try:
            transcript = self.services.copilot.add_transcript(
                self._session.id,
                segment.text,
                speaker=segment.speaker,
            )
        except AppError as exc:
            self.notify.emit(str(exc), "error")
            return
        self._live_segments += 1
        self.transcript.add_segment(segment.text, transcript.created_at, segment.speaker)
        self._last_transcript_text = segment.text
        # Batch STT cuts audio into chunks, so a question can be split across
        # several finalized segments. Analyze everything heard since the last
        # question so the complete sentence is reconstructed before answering.
        self._append_window(self._live_tail, segment.text)
        pending = self._append_window(self._auto_scan, segment.text)
        if (
            self.services.app_settings.auto_answer
            and self.services.app_settings.ai_ready
        ):
            # Check the fresh segment on its own first: joined live chunks lose
            # their punctuation, and a question buried in the run-on window
            # would otherwise only be visible to the manual "answer" button.
            analysis = self.services.question_engine.analyze(segment.text)
            if analysis is None:
                analysis = self.services.question_engine.analyze(
                    pending, allow_tail=True
                )
            if analysis is None:
                return
            self._pending_analysis = analysis
            session = self._live_session
            if isinstance(session, BatchLiveSession):
                self._question_flush_serial = session.flush_serial
            # New transcribed evidence resets the hold: a long question still
            # arriving in chunks must not be force-answered mid-sentence.
            self._question_held_since = 0.0
            self._question_timer.start()

    def _fire_pending_question(self) -> None:
        if (
            not self.services.app_settings.auto_answer
            or not self.services.app_settings.ai_ready
            or self._session is None
        ):
            return
        session = self._live_session
        if isinstance(session, BatchLiveSession):
            now = time.monotonic()
            # Only the next chunk flush can reveal a continuation of the
            # question. The raw buffer is not a reliable signal: background
            # noise from the call can keep it non-empty for the whole meeting.
            waiting = session.is_transcribing or (
                session.flush_serial == self._question_flush_serial
                and session.has_untranscribed_speech()
            )
            if waiting:
                if self._question_held_since == 0.0:
                    self._question_held_since = now
                if now - self._question_held_since < _QUESTION_MAX_HOLD:
                    self._question_timer.start(_QUESTION_RECHECK_MS)
                    return
        self._question_held_since = 0.0
        analysis = self._pending_analysis
        if analysis is None:
            analysis = self.services.question_engine.analyze(
                self._pending_question_text(), allow_tail=True
            )
        self._pending_analysis = None
        self._auto_scan.clear()
        if analysis is not None and self.services.question_engine.should_answer(
            analysis
        ):
            self._auto_answer(analysis)

    def _on_live_error(self, bridge: _LiveBridge, message: str) -> None:
        if bridge is not self._live_bridge:
            return
        self._live_failed = True
        self.notify.emit(message, "error")

    def _on_live_closed(self, bridge: _LiveBridge) -> None:
        if bridge is not self._live_bridge:
            return
        self._live_bridge = None
        self._live_session = None
        self._record_timer.stop()
        self._partial_timer.stop()
        self._live_partial_text = ""
        if self._recorder.is_recording:
            try:
                self._pending_wav = self._recorder.stop()
            except TranscriptionError:
                self._pending_wav = None
        self.transcript.set_recording(False)
        self.transcript.set_partial("")
        bridge.deleteLater()
        self.listening_changed.emit(False)

        path = self._pending_wav
        self._pending_wav = None
        failed = self._live_failed
        emitted = self._live_segments
        self._live_connected = False
        self._live_failed = False
        self._live_segments = 0

        if self._session is None:
            self.transcript.set_state("idle")
            self.transcript.set_record_enabled(True)
            return
        if not failed and emitted == 0 and path is not None:
            self._fallback_transcribe(path)
            return
        self.transcript.set_state("idle")
        self.transcript.set_record_enabled(True)

    def _fallback_transcribe(self, path: Path) -> None:
        if self._session is None:
            self.transcript.set_state("idle")
            return
        self.transcript.set_state("transcribing")
        self.transcript.set_record_enabled(False)
        self._stt_pending = True
        session_id = self._session.id
        handle = self.services.runner.submit(
            lambda: self.services.copilot.transcribe_file(session_id, Path(path))
        )
        self._stt_task = handle
        handle.succeeded.connect(self._on_transcribed)
        handle.failed.connect(self._on_transcribe_failed)
        handle.finished.connect(self._on_transcribe_finished)

    def _import_audio_file(self) -> None:
        if self._stt_pending or self._live_session is not None or self._recorder.is_recording:
            return
        if not self._has_key():
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            self._tr.tr("transcript.import_title"),
            "",
            self._tr.tr("transcript.import_filter"),
        )
        if not path:
            return
        self._ensure_session()
        self._fallback_transcribe(Path(path))

    def _on_transcribed(self, transcripts: list[Transcript]) -> None:
        if self._session is None:
            return
        for transcript in transcripts:
            if transcript.session_id != self._session.id:
                continue
            self.transcript.add_segment(
                transcript.text, transcript.created_at, transcript.speaker
            )
            self._last_transcript_text = transcript.text
            self._append_window(self._live_tail, transcript.text)
            self._append_window(self._auto_scan, transcript.text)
        self.transcript.set_state("idle")
        if not transcripts:
            return
        if (
            self.services.app_settings.auto_answer
            and self.services.app_settings.ai_ready
        ):
            analysis = self.services.question_engine.analyze(
                self._pending_question_text() or self._last_transcript_text,
                allow_tail=True,
            )
            self._pending_analysis = None
            self._auto_scan.clear()
            if analysis is not None and self.services.question_engine.should_answer(
                analysis
            ):
                self._auto_answer(analysis)

    def _auto_answer(self, analysis: QuestionAnalysis) -> None:
        if self._session is None or not analysis.text:
            return
        if not self.services.app_settings.ai_ready:
            return
        now = time.monotonic()
        if (
            analysis.normalized
            and analysis.normalized == self._last_auto_key
            and now - self._last_auto_at < self.services.question_engine.cooldown
        ):
            return
        self._last_auto_key = analysis.normalized
        self._last_auto_at = now
        if self._busy or self._auto_handle is not None:
            # Answer it as soon as the current answer or request completes so
            # every interviewer question is handled without a manual click.
            self._auto_pending = analysis
            return
        self._start_auto_answer(analysis)

    def _start_auto_answer(self, analysis: QuestionAnalysis) -> None:
        self._cancel_auto_answer(drop_pending=False)
        self._auto_user_pending = True
        self._auto_stream_used = False
        self._compact_question = analysis.text
        self._compact_answer = ""
        self.live_question.emit(analysis.text)
        self.chat.add_message(
            "user",
            analysis.text,
            {
                "auto": True,
                "topic": analysis.topic,
                "follow_up": analysis.is_follow_up,
            },
        )
        self.chat.show_typing()
        session_id, language = self._session.id, self._tr.language
        handle = self.services.runner.submit_stream(
            lambda on_delta: self.services.copilot.auto_answer_stream(
                session_id, language, on_delta, analysis=analysis
            )
        )
        self._auto_handle = handle
        handle.delta.connect(self._on_auto_delta)
        handle.succeeded.connect(self._on_auto_answer_ready)
        handle.failed.connect(self._on_auto_failed)
        handle.finished.connect(self._on_auto_finished)

    def _auto_event(self) -> bool:
        """Ignore late signals from a replaced auto-answer handle."""
        return self.sender() is self._auto_handle

    def _cancel_auto_answer(self, *, drop_pending: bool = True) -> None:
        """Cancel an in-flight auto answer and drop its optimistic question."""
        handle, self._auto_handle = self._auto_handle, None
        if handle is not None:
            handle.cancel()
        if self._auto_stream_used:
            self.chat.cancel_stream()
            self._auto_stream_used = False
        if self._auto_user_pending:
            self.chat.discard_last_user()
            self._auto_user_pending = False
        if handle is not None:
            self.chat.hide_typing()
        if drop_pending:
            self._auto_pending = None

    def _drain_auto_pending(self) -> None:
        if (
            self._auto_pending is None
            or self._busy
            or self._auto_handle is not None
        ):
            return
        if self._session is None or not self.services.app_settings.ai_ready:
            self._auto_pending = None
            return
        analysis, self._auto_pending = self._auto_pending, None
        self._start_auto_answer(analysis)

    def _on_auto_delta(self, delta: str) -> None:
        if not self._auto_event() or not delta:
            return
        if not self._auto_stream_used:
            self._auto_stream_used = True
            self.chat.hide_typing()
            self.chat.begin_stream()
        self.chat.append_stream(delta)
        self._compact_answer += delta
        self.live_answer_delta.emit(delta)

    def _on_auto_answer_ready(self, message: Message) -> None:
        if not self._auto_event():
            return
        self._compact_answer = message.content
        self.live_answer_ready.emit(message.content)
        self.chat.hide_typing()
        if self._session is not None and self._session.id == message.session_id:
            if self._auto_stream_used:
                self.chat.finish_stream(
                    message.content, message.meta, message.created_at
                )
            else:
                self.chat.add_message(
                    "assistant", message.content, message.meta, message.created_at
                )
            self._refresh_session()
        elif self._auto_stream_used:
            self.chat.cancel_stream()
        self._auto_stream_used = False
        self._auto_user_pending = False

    def _on_auto_failed(self, message: str) -> None:
        if not self._auto_event():
            return
        self.chat.hide_typing()
        if self._auto_stream_used:
            self.chat.cancel_stream()
            self._auto_stream_used = False
        if self._auto_user_pending:
            self.chat.discard_last_user()
            self._auto_user_pending = False
        self.notify.emit(message, "error")

    def _on_auto_finished(self) -> None:
        if not self._auto_event():
            return
        self._auto_handle = None
        self._drain_auto_pending()

    def _on_transcribe_failed(self, message: str) -> None:
        self.transcript.set_state("idle")
        self.notify.emit(message, "error")

    def _on_transcribe_finished(self) -> None:
        self._stt_pending = False
        self._stt_task = None
        self.transcript.set_record_enabled(True)

    def _clear_transcript(self) -> None:
        if self._session is None:
            return
        if not ConfirmDialog.ask(
            self.window(),
            self._tr.tr("transcript.clear_title"),
            self._tr.tr("transcript.clear_body"),
            self._tr.tr("transcript.clear"),
            self._tr.tr("dialog.cancel"),
            danger=False,
        ):
            return
        self._partial_timer.stop()
        self._question_timer.stop()
        self._question_held_since = 0.0
        self._question_flush_serial = 0
        self._cancel_auto_answer()
        self.services.copilot.clear_transcripts(self._session.id)
        self.services.question_engine.reset_session()
        self.transcript.clear_segments()
        self._live_tail.clear()
        self._auto_scan.clear()
        self._pending_analysis = None
        self._last_auto_key = ""
        self._last_auto_at = 0.0
        self._last_transcript_text = ""

    # -- lifecycle ---------------------------------------------------------
    def on_shown(self) -> None:
        self.composer.focus()

    def retranslate(self) -> None:
        self.header.retranslate()
        self.new_button.setText(self._tr.tr("copilot.new_session"))
        self.compact_button.setToolTip(self._tr.tr("copilot.compact_tooltip"))
        self.answers_title.setText(self._tr.tr("copilot.answers_title"))
        self.setup_title.setText(self._tr.tr("copilot.setup_title"))
        self.setup_body.setText(self._tr.tr("copilot.setup_body"))
        self.setup_button.setText(self._tr.tr("copilot.open_settings"))
        self._sync_action_chips()
        self.transcript.retranslate()
        self.chat.retranslate()
        self.composer.retranslate()
        self._update_session_pill()
