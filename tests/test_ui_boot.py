"""Offscreen boot test: every page constructs, navigates and retranslates."""

from __future__ import annotations

import asyncio

import httpx
import numpy as np
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit

from services.container import ServiceContainer
from transcription.models import TranscriptSegment
from transcription.streaming import BatchLiveSession, StreamingConfig
from ui.main_window import PAGE_KEYS, STACK_KEYS, MainWindow


def _services(tmp_path) -> ServiceContainer:
    container = ServiceContainer(
        settings_path=tmp_path / "settings.json",
        secrets_path=tmp_path / "secrets.json",
        db_path=tmp_path / "app.db",
        kb_dir=tmp_path / "chroma",
        transport=httpx.MockTransport(lambda request: httpx.Response(500)),
    )
    container.app_settings.set_api_key("sk-test-ui")
    return container


def test_main_window_boots_and_navigates_every_page(qapp, tmp_path):
    services = _services(tmp_path)
    window = MainWindow(services)
    try:
        window.show()
        qapp.processEvents()

        assert set(window.pages) == set(STACK_KEYS)
        assert window.stack.count() == len(STACK_KEYS)
        assert window.services is services

        profile = services.profile.get()
        assert "ESPRIT" in profile["education"]
        assert "Banque de Tunisie" in profile["experience"]
        assert services.profile.verified_count() == 0
        assert not window.profile_page.review_hint.isHidden()
        assert window.profile_page.verify_pill.text()

        for key in PAGE_KEYS:
            window.navigate(key)
            qapp.processEvents()
            assert window.stack.currentWidget() is window.pages[key]
            assert window.sidebar._active_key == key  # noqa: SLF001 - assertion only

        for page in window.pages.values():
            page.retranslate()
        qapp.processEvents()

        assert len(window._shortcuts) >= len(PAGE_KEYS)  # noqa: SLF001
        window.resize(1000, 660)
        qapp.processEvents()
        assert window.width() >= 1000 and window.height() >= 660
    finally:
        window.close()
        services.shutdown()


def test_live_questions_split_across_chunks_are_auto_answered(qapp, tmp_path):
    services = _services(tmp_path)
    window = MainWindow(services)
    page = window.copilot_page
    answered = []
    try:
        page._ensure_session()  # noqa: SLF001 - exercise the live path
        page._auto_answer = answered.append  # noqa: SLF001 - capture analyses

        page._store_live_segment(  # noqa: SLF001
            TranscriptSegment(text="You led the migration", start=0.0, end=0.8)
        )
        assert answered == []

        page._store_live_segment(  # noqa: SLF001
            TranscriptSegment(text="yourself?", start=0.9, end=1.2)
        )
        QTest.qWait(1300)  # the debounce merges the trailing fragment first
        assert [item.text for item in answered] == ["You led the migration yourself?"]

        page._store_live_segment(  # noqa: SLF001
            TranscriptSegment(
                text="Why did you choose that approach?", start=1.4, end=2.2
            )
        )
        QTest.qWait(1300)
        assert [item.text for item in answered][-1] == (
            "Why did you choose that approach?"
        )
        assert len(answered) == 2
    finally:
        window.close()
        services.shutdown()


def test_live_question_buried_in_punctuation_free_chunks_is_auto_answered(
    qapp, tmp_path
):
    services = _services(tmp_path)
    window = MainWindow(services)
    page = window.copilot_page
    answered = []
    try:
        page._ensure_session()  # noqa: SLF001 - exercise the live path
        page._auto_answer = answered.append  # noqa: SLF001 - capture analyses

        page._store_live_segment(  # noqa: SLF001
            TranscriptSegment(text="merci beaucoup thank you", start=0.0, end=0.8)
        )
        page._store_live_segment(  # noqa: SLF001
            TranscriptSegment(text="This is what I did", start=0.9, end=1.2)
        )
        assert answered == []

        page._store_live_segment(  # noqa: SLF001
            TranscriptSegment(
                text="comment tu réaliser et de spark", start=1.3, end=2.0
            )
        )
        QTest.qWait(1300)
        assert [item.text for item in answered] == [
            "Comment tu réaliser et de spark"
        ]

        page._store_live_segment(  # noqa: SLF001
            TranscriptSegment(
                text="Bonjour Émile, présentez-vous.", start=2.1, end=2.8
            )
        )
        QTest.qWait(1300)
        assert len(answered) == 2
    finally:
        window.close()
        services.shutdown()


def test_question_answer_waits_for_untranscribed_batch_audio(qapp, tmp_path):
    services = _services(tmp_path)
    window = MainWindow(services)
    page = window.copilot_page
    answered = []
    loop = asyncio.new_event_loop()
    session = BatchLiveSession(
        client=object(),
        config=StreamingConfig(sample_rate=16000),
        loop=loop,
        on_update=lambda update: None,
        chunk_seconds=1.8,
    )
    try:
        page._ensure_session()  # noqa: SLF001 - exercise the live path
        page._live_session = session  # noqa: SLF001
        page._auto_answer = answered.append  # noqa: SLF001 - capture analyses

        speech = (np.sin(np.linspace(0, 40, 8000)) * 8000).astype("<i2")
        session.push_audio(speech.tobytes(), sample_rate=16000, channels=1)
        session._inflight = True  # noqa: SLF001 - a chunk is being transcribed

        page._store_live_segment(  # noqa: SLF001
            TranscriptSegment(
                text="Why did you choose that approach?", start=0.0, end=1.2
            )
        )
        QTest.qWait(900)
        assert answered == []  # the tail of the question is still in flight

        session._inflight = False  # noqa: SLF001
        session._buffer.clear()  # noqa: SLF001
        QTest.qWait(800)
        assert [item.text for item in answered] == [
            "Why did you choose that approach?"
        ]
    finally:
        window.close()
        services.shutdown()
        loop.close()


def test_question_is_answered_after_the_next_flush_despite_background_noise(
    qapp, tmp_path
):
    services = _services(tmp_path)
    window = MainWindow(services)
    page = window.copilot_page
    answered = []
    loop = asyncio.new_event_loop()
    session = BatchLiveSession(
        client=object(),
        config=StreamingConfig(sample_rate=16000),
        loop=loop,
        on_update=lambda update: None,
        chunk_seconds=1.8,
    )
    try:
        page._ensure_session()  # noqa: SLF001 - exercise the live path
        page._live_session = session  # noqa: SLF001
        page._auto_answer = answered.append  # noqa: SLF001 - capture analyses

        # Continuous call noise: the raw buffer never goes quiet.
        noise = (np.sin(np.linspace(0, 900, 16000)) * 400).astype("<i2")
        session.push_audio(noise.tobytes(), sample_rate=16000, channels=1)
        assert session.has_untranscribed_speech()

        page._store_live_segment(  # noqa: SLF001
            TranscriptSegment(
                text="Why did you choose that approach?", start=0.0, end=1.2
            )
        )
        QTest.qWait(900)
        assert answered == []  # still waiting for a possible continuation

        session._flush_serial += 1  # noqa: SLF001 - the next chunk was taken
        QTest.qWait(700)
        assert [item.text for item in answered] == [
            "Why did you choose that approach?"
        ]
    finally:
        window.close()
        services.shutdown()
        loop.close()


def test_question_answer_is_not_blocked_by_noise_for_more_than_two_seconds(
    qapp, tmp_path
):
    services = _services(tmp_path)
    window = MainWindow(services)
    page = window.copilot_page
    answered = []
    loop = asyncio.new_event_loop()
    session = BatchLiveSession(
        client=object(),
        config=StreamingConfig(sample_rate=16000),
        loop=loop,
        on_update=lambda update: None,
        chunk_seconds=1.8,
    )
    try:
        page._ensure_session()  # noqa: SLF001
        page._live_session = session  # noqa: SLF001
        page._auto_answer = answered.append  # noqa: SLF001

        noise = (np.sin(np.linspace(0, 900, 16000)) * 400).astype("<i2")
        session.push_audio(noise.tobytes(), sample_rate=16000, channels=1)
        page._store_live_segment(  # noqa: SLF001
            TranscriptSegment(
                text="Why did you choose that approach?", start=0.0, end=1.2
            )
        )
        QTest.qWait(1300)
        assert answered == []
        QTest.qWait(1700)
        assert [item.text for item in answered] == [
            "Why did you choose that approach?"
        ]
    finally:
        window.close()
        services.shutdown()
        loop.close()


def test_async_runner_is_live_while_the_window_is_open(qapp, tmp_path):
    services = _services(tmp_path)
    window = MainWindow(services)
    try:
        window.show()
        qapp.processEvents()
        assert services.runner.loop.is_running()
    finally:
        window.close()
        services.shutdown()
    assert not services.runner.loop.is_running()


def test_empty_link_import_opens_url_dialog_instead_of_an_error(
    qapp, tmp_path, monkeypatch
):
    services = _services(tmp_path)
    window = MainWindow(services)
    opened = []

    class FakeDialog:
        def __init__(self, parent, tr):
            self.url = ""
            self.url_edit = QLineEdit()
            opened.append(self)

        def exec(self):
            return 0

    monkeypatch.setattr("ui.pages.profile_page.UrlImportDialog", FakeDialog)
    notices = []
    window.profile_page.notify.connect(lambda text, kind: notices.append(kind))
    try:
        field = window.profile_page._fields["portfolio_url"]  # noqa: SLF001
        field.setText("")
        window.profile_page._import_url(field, "portfolio_url")  # noqa: SLF001
        assert opened
        assert notices == []
    finally:
        window.close()
        services.shutdown()


def test_settings_provider_presets_update_fields(qapp, tmp_path):
    services = _services(tmp_path)
    window = MainWindow(services)
    page = window.settings_page
    try:
        page.refresh_from_settings()
        assert page.provider_combo.currentData() == "xai"
        assert page.base_url_edit.text() == "https://api.x.ai/v1"

        page.provider_combo.setCurrentIndex(page.provider_combo.findData("groq"))
        qapp.processEvents()
        assert page.base_url_edit.text() == "https://api.groq.com/openai/v1"
        assert page.model_combo.currentText() == "openai/gpt-oss-120b"
        assert page.stt_model_edit.text() == "whisper-large-v3-turbo"
        assert not page.get_key_button.isHidden()

        page.provider_combo.setCurrentIndex(page.provider_combo.findData("ollama"))
        qapp.processEvents()
        assert page.base_url_edit.text() == "http://localhost:11434/v1"
        assert page.model_combo.currentText() == "qwen2.5:7b"
        assert page.key_edit.placeholderText() == page._tr.tr(  # noqa: SLF001
            "settings.api_key_not_needed"
        )
        assert page.get_key_button.isHidden()

        page.provider_combo.setCurrentIndex(page.provider_combo.findData("openrouter"))
        qapp.processEvents()
        assert page.base_url_edit.text() == "https://openrouter.ai/api/v1"
        assert page.stt_model_edit.text() == "none"
        assert not page.get_key_button.isHidden()
    finally:
        window.close()
        services.shutdown()
