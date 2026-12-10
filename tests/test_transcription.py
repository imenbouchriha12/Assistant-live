import asyncio
import threading
import time

import numpy as np
import pytest

from ai.grok_client import SttFileResult
from core.exceptions import RateLimitError, TranscriptionError
from PySide6.QtMultimedia import QAudioFormat

from transcription.assembler import TranscriptAssembler
from transcription.audio_recorder import AudioRecorder
from transcription.audio_utils import boost_pcm16, pcm16_duration, pcm16_normalize
from transcription.models import TranscriptSegment
from transcription.question_detector import QuestionGate, detect_question, is_complete_question
from transcription.streaming import (
    BatchLiveSession,
    StreamingConfig,
    build_stream_url,
    is_plausible_transcript,
)
from transcription.transcription_service import TranscriptionService


# -- audio helpers ---------------------------------------------------------
def test_pcm16_normalize_downmixes_and_resamples():
    frames = 4800  # 100 ms at 48 kHz
    left = (np.sin(np.linspace(0, 20, frames)) * 12000).astype("<i2")
    right = (np.sin(np.linspace(0, 20, frames) + 1) * 12000).astype("<i2")
    stereo = np.column_stack([left, right]).tobytes()

    mono = pcm16_normalize(stereo, 48000, 2, 16000)

    assert pcm16_duration(mono, 16000) == pytest.approx(0.1, abs=0.005)
    samples = np.frombuffer(mono, dtype="<i2")
    assert np.abs(samples).max() <= 32767


def test_pcm16_normalize_handles_empty_frames():
    assert pcm16_normalize(b"", 16000, 1, 16000) == b""
    assert pcm16_normalize(b"\x00\x01\x02", 16000, 2, 16000) == b""


def test_boost_pcm16_amplifies_quiet_speech():
    quiet = (np.sin(np.linspace(0, 400, 16000)) * 1200).astype("<i2")

    boosted = np.frombuffer(boost_pcm16(quiet.tobytes()), dtype="<i2")

    quiet_rms = float(np.sqrt(np.mean(quiet.astype(np.float32) ** 2))) / 32768.0
    boosted_rms = float(np.sqrt(np.mean(boosted.astype(np.float32) ** 2))) / 32768.0
    assert quiet_rms < 0.05
    assert boosted_rms > quiet_rms * 2.0
    assert boosted_rms <= 0.12


def test_boost_pcm16_lifts_very_quiet_speech():
    faint = (np.sin(np.linspace(0, 400, 16000)) * 90).astype("<i2")

    boosted = np.frombuffer(boost_pcm16(faint.tobytes()), dtype="<i2")

    faint_rms = float(np.sqrt(np.mean(faint.astype(np.float32) ** 2))) / 32768.0
    boosted_rms = float(np.sqrt(np.mean(boosted.astype(np.float32) ** 2))) / 32768.0
    assert faint_rms < 0.0025
    assert boosted_rms > faint_rms * 6.0


def test_boost_pcm16_leaves_silence_and_loud_audio_untouched():
    silence = np.zeros(1600, dtype="<i2").tobytes()
    assert boost_pcm16(silence) == silence

    loud = (np.sin(np.linspace(0, 400, 16000)) * 12000).astype("<i2").tobytes()
    assert boost_pcm16(loud) == loud


def _audio_format(rate, channels, sample_format):
    fmt = QAudioFormat()
    fmt.setSampleRate(rate)
    fmt.setChannelCount(channels)
    fmt.setSampleFormat(sample_format)
    return fmt


class FakeAudioDevice:
    def __init__(self, preferred, supports) -> None:
        self._preferred = preferred
        self._supports = supports

    def preferredFormat(self):
        return self._preferred

    def isFormatSupported(self, fmt):
        return self._supports(fmt)

    def description(self):
        return "Fake microphone"


def test_recorder_accepts_float_device_format(qapp):
    preferred = _audio_format(48000, 2, QAudioFormat.Float)
    device = FakeAudioDevice(
        preferred,
        lambda fmt: (
            fmt.sampleRate() == 48000
            and fmt.channelCount() == 2
            and fmt.sampleFormat() == QAudioFormat.Float
        ),
    )
    recorder = AudioRecorder()

    picked = recorder._pick_format(device)  # noqa: SLF001

    assert picked.sampleRate() == 48000
    assert picked.channelCount() == 2
    assert picked.sampleFormat() == QAudioFormat.Float


def test_recorder_falls_back_to_a_supported_pcm_format(qapp):
    preferred = _audio_format(96000, 4, QAudioFormat.Int32)
    device = FakeAudioDevice(
        preferred,
        lambda fmt: (
            fmt.sampleRate() == 48000
            and fmt.channelCount() == 2
            and fmt.sampleFormat() == QAudioFormat.Float
        ),
    )
    recorder = AudioRecorder()

    picked = recorder._pick_format(device)  # noqa: SLF001

    assert picked.sampleFormat() == QAudioFormat.Float
    assert picked.channelCount() == 2


def test_recorder_reports_unsupported_devices(qapp):
    preferred = _audio_format(96000, 4, QAudioFormat.Int32)
    device = FakeAudioDevice(preferred, lambda fmt: False)
    recorder = AudioRecorder()

    with pytest.raises(TranscriptionError, match="Fake microphone"):
        recorder._pick_format(device)  # noqa: SLF001


@pytest.mark.parametrize(
    ("sample_format", "raw", "expected"),
    [
        (QAudioFormat.Int16, b"\x00\x40\x00\xc0", [16384, -16384]),
        (
            QAudioFormat.Float,
            np.array([0.5, -0.5], dtype="<f4").tobytes(),
            [16383, -16383],
        ),
        (
            QAudioFormat.Int32,
            np.array([1 << 30, -(1 << 30)], dtype="<i4").tobytes(),
            [16384, -16384],
        ),
        (QAudioFormat.UInt8, bytes([255, 128, 0]), [32512, 0, -32768]),
    ],
)
def test_recorder_converts_captured_audio_to_pcm16(
    qapp, sample_format, raw, expected
):
    recorder = AudioRecorder()
    recorder._sample_format = sample_format  # noqa: SLF001

    converted = recorder._to_pcm16(raw)  # noqa: SLF001

    assert np.frombuffer(converted, dtype="<i2").tolist() == expected


# -- assembler -------------------------------------------------------------
def _words(*items):
    return [
        {"text": text, "start": start, "end": end, "speaker": speaker}
        for text, start, end, speaker in items
    ]


def test_assembler_emits_partial_then_single_final():
    assembler = TranscriptAssembler()
    assert assembler.feed({"type": "transcript.created"}).partial_text == ""

    update = assembler.feed(
        {"type": "transcript.partial", "text": "Hello", "is_final": False, "start": 0.0}
    )
    assert update.partial_text == "Hello"

    update = assembler.feed(
        {
            "type": "transcript.partial",
            "text": "Hello, how are you?",
            "is_final": False,
            "start": 0.0,
        }
    )
    assert update.partial_text == "Hello, how are you?"

    words = _words(
        ("Hello,", 0.0, 0.3, 0), ("how", 0.3, 0.5, 0), ("are", 0.5, 0.7, 0), ("you?", 0.7, 1.0, 0)
    )
    chunk_final = {
        "type": "transcript.partial",
        "text": "Hello, how are you?",
        "is_final": True,
        "speech_final": False,
        "start": 0.0,
        "duration": 1.0,
        "words": words,
    }
    update = assembler.feed(chunk_final)
    assert update.partial_text == "Hello, how are you?"
    assert update.segments == ()

    final = dict(chunk_final, speech_final=True)
    update = assembler.feed(final)
    assert update.speech_final is True
    assert len(update.segments) == 1
    segment = update.segments[0]
    assert segment.text == "Hello, how are you?"
    assert segment.start == pytest.approx(0.0)
    assert segment.end == pytest.approx(1.0)
    assert segment.speaker == 0
    assert segment.sentences == ("Hello, how are you?",)
    assert assembler.emitted_count == 1

    # Replaying the same utterance must not store it twice.
    assert assembler.feed(final).segments == ()
    assert assembler.emitted_count == 1


def test_assembler_handles_cumulative_chunk_text_without_duplication():
    assembler = TranscriptAssembler()
    assembler.feed(
        {
            "type": "transcript.partial",
            "text": "I worked at Acme.",
            "is_final": True,
            "speech_final": False,
            "start": 0.0,
        }
    )
    update = assembler.feed(
        {
            "type": "transcript.partial",
            "text": "I worked at Acme. I led the platform team.",
            "is_final": True,
            "speech_final": True,
            "start": 0.0,
            "duration": 3.0,
        }
    )
    assert len(update.segments) == 1
    assert update.segments[0].text == "I worked at Acme. I led the platform team."


def test_assembler_splits_speaker_turns():
    assembler = TranscriptAssembler()
    words = _words(
        ("Hello", 0.0, 0.2, 0),
        ("there.", 0.2, 0.4, 0),
        ("Fine", 0.5, 0.7, 1),
        ("thanks.", 0.7, 0.9, 1),
    )
    update = assembler.feed(
        {
            "type": "transcript.partial",
            "text": "Hello there. Fine thanks.",
            "is_final": True,
            "speech_final": True,
            "start": 0.0,
            "duration": 1.0,
            "words": words,
        }
    )
    assert [segment.speaker for segment in update.segments] == [0, 1]
    assert [segment.text for segment in update.segments] == ["Hello there.", "Fine thanks."]


def test_assembler_flushes_interim_and_done_fallback():
    assembler = TranscriptAssembler()
    assembler.feed(
        {"type": "transcript.partial", "text": "Pending words", "is_final": False, "start": 0.5}
    )
    update = assembler.flush()
    assert [segment.text for segment in update.segments] == ["Pending words"]
    assert update.segments[0].start == pytest.approx(0.5)

    other = TranscriptAssembler()
    update = other.feed(
        {"type": "transcript.done", "text": "Whole session text.", "duration": 12.0}
    )
    assert [segment.text for segment in update.segments] == ["Whole session text."]


# -- question detection ----------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "Tell me about yourself.",
        "How do you handle conflict?",
        "Can you walk me through your last project?",
        "Pouvez-vous décrire un projet difficile?",
        "Parlez-moi de votre expérience.",
        "Qu'est-ce que vous avez appris ?",
        "Bonjour Émile, présentez-vous.",
        "Présenter le projet Idusperc",
        "Tu peux me présenter le projet Idusperc.",
        "Explique-moi comment fonctionne votre PFE.",
        "حدثني عن نفسك",
        "ما هي نقاط قوتك؟",
        "اشرح لي مشروعاً قمت به.",
    ],
)
def test_detects_complete_questions(text):
    assert is_complete_question(text)


@pytest.mark.parametrize(
    "text",
    [
        "Vous pouvez me parler de votre stage.",
        "Tu peux me raconter ton PFE.",
        "Let's talk about your last project.",
        "Let's discuss your experience with databases.",
    ],
)
def test_detects_conversational_prompts_without_question_mark(text):
    assert is_complete_question(text)


def test_detects_statement_form_experience_questions_without_question_mark():
    assert is_complete_question(
        "Vous avez déjà travaillé sur des projets liés à l'intelligence artificielle."
    )
    assert is_complete_question("Tu as déjà utilisé Docker en production.")
    assert is_complete_question("Vous connaissez Kubernetes.")
    assert is_complete_question("You have already worked on AI projects.")
    assert is_complete_question("You have ever shipped a data pipeline.")


def test_statements_led_by_vous_stay_rejected():
    assert not is_complete_question("Vous avez travaillé chez Acme pendant deux ans.")
    assert not is_complete_question("J'ai déjà travaillé sur des projets d'IA.")
    assert not is_complete_question("Nous avons déjà livré le projet.")


def test_detects_questions_after_spoken_connectors():
    assert is_complete_question("Et pourquoi voulez-vous rejoindre notre équipe ?")
    assert is_complete_question("Et vous pouvez me parler de votre PFE.")
    assert not is_complete_question("Et j'ai travaillé chez Acme pendant deux ans.")


@pytest.mark.parametrize(
    "text",
    [
        "I worked at Acme for five years.",
        "Nous avons livré le projet en juin.",
        "أعمل مهندس برمجيات منذ خمس سنوات.",
        "Thanks, that is helpful.",
    ],
)
def test_rejects_statements(text):
    assert not is_complete_question(text)


def test_detect_question_returns_last_question_in_sentence_list():
    text = "I joined in 2019. How do you measure impact? We use OKRs."
    assert detect_question(text) == "How do you measure impact?"


def test_detect_question_recovers_question_in_punctuation_free_run_on():
    text = "merci beaucoup thank you thank you comment tu réaliser et de spark"
    assert detect_question(text) == "comment tu realiser et de spark"


def test_detect_question_ignores_reported_questions_in_statements():
    assert detect_question("I know what you did there") is None


def test_question_gate_dedupes_repeats_and_prefixes():
    gate = QuestionGate(cooldown=20.0)
    now = 1000.0
    assert gate.accept("How do you handle conflict?", now=now)
    assert not gate.accept("How do you handle conflict?", now=now + 1)
    assert not gate.accept("How do you handle conflict at work?", now=now + 2)
    assert gate.accept("Why do you want this role?", now=now + 3)
    assert gate.accept("How do you handle conflict?", now=now + 25)
    assert not gate.accept("Too short?", now=now)


# -- streaming configuration ----------------------------------------------
def test_stream_url_auto_language_omits_language_and_format():
    url = build_stream_url(
        "https://api.x.ai/v1/", StreamingConfig(language="auto", diarize=True)
    )
    assert url.startswith("wss://api.x.ai/v1/stt?")
    assert "model=grok-voice-transcribe-2.0" in url
    assert "encoding=pcm" in url
    assert "interim_results=true" in url
    assert "diarize=true" in url
    assert "language=" not in url
    assert "format=" not in url


def test_stream_url_includes_language_format_and_keyterms():
    url = build_stream_url(
        "https://api.x.ai/v1",
        StreamingConfig(language="ar", keyterms=("Grok", "xAI"), smart_turn=0.7),
    )
    assert "language=ar" in url
    assert "format=true" in url
    assert url.count("keyterm=") == 2
    assert "smart_turn=0.70" in url


# -- service mapping -------------------------------------------------------
class FakeSettings:
    def __init__(self, values):
        self._values = values

    def get_str(self, key, default=""):
        return str(self._values.get(key, default))

    def get_bool(self, key, default=False):
        return bool(self._values.get(key, default))

    def get_int(self, key, default=0):
        return int(self._values.get(key, default))

    def get_float(self, key, default=0.0):
        return float(self._values.get(key, default))


class FakeSttClient:
    def __init__(self, result):
        self.result = result
        self.calls = []

    async def stt_file(self, path, model, language=None, diarize=True):
        self.calls.append(
            {"path": path, "model": model, "language": language, "diarize": diarize}
        )
        return self.result


def test_service_maps_file_result_to_segments(tmp_path):
    client = FakeSttClient(
        SttFileResult(
            text="Hello there. Fine thanks.",
            language="en",
            duration=2.0,
            words=[
                {"text": "Hello", "start": 0.0, "end": 0.2, "speaker": 0},
                {"text": "there.", "start": 0.2, "end": 0.4, "speaker": 0},
                {"text": "Fine", "start": 0.5, "end": 0.7, "speaker": 1},
                {"text": "thanks.", "start": 0.7, "end": 0.9, "speaker": 1},
            ],
        )
    )
    settings = FakeSettings(
        {"stt.model": "grok-voice-transcribe-2.0", "stt.language": "auto", "stt.diarize": True}
    )
    service = TranscriptionService(client, settings)
    audio = tmp_path / "clip.wav"
    audio.write_bytes(b"RIFF...")

    result = asyncio.run(service.transcribe_file(audio, language="fr"))

    assert result.text == "Hello there. Fine thanks."
    assert result.language == "en"
    assert [segment.speaker for segment in result.segments] == [0, 1]
    assert all(isinstance(segment, TranscriptSegment) for segment in result.segments)
    assert client.calls[0]["language"] == "fr"
    assert client.calls[0]["model"] == "grok-voice-transcribe-2.0"


class FakeNoSttClient:
    stt_style = "none"


def test_service_rejects_live_without_stt_support():
    service = TranscriptionService(
        FakeNoSttClient(), FakeSettings({"stt.model": "qwen2.5:7b"})
    )
    with pytest.raises(TranscriptionError, match="not available"):
        service.start_live(None, lambda update: None)


class FakeBatchSttClient:
    stt_style = "openai"

    def __init__(self, text="Hello world.", language="en"):
        self.calls = []
        self.text = text
        self.language = language

    async def stt_bytes(
        self, data, *, filename, model, language=None, prompt=None, timeout=180.0
    ):
        self.calls.append(
            {
                "data": data,
                "filename": filename,
                "model": model,
                "language": language,
                "prompt": prompt,
                "timeout": timeout,
            }
        )
        return SttFileResult(
            text=self.text,
            language=self.language,
            duration=1.0,
            words=[
                {"text": "Hello", "start": 0.0, "end": 0.2},
                {"text": "world.", "start": 0.2, "end": 0.5},
            ],
        )


def test_discards_whisper_hallucinations_from_background_noise():
    # Latin noise exclamations and Russian "to be continued" style output are
    # classic Whisper hallucinations on silence or distant audio.
    assert not is_plausible_transcript("Aduh.", "id")
    assert not is_plausible_transcript("Amo?", "it")
    assert not is_plausible_transcript("Mbl YBVIAMM.", "ru")
    assert not is_plausible_transcript(
        "n poAonxeH91e cneAyeT.", "ru"
    )
    assert not is_plausible_transcript(
        "Ceiuac Mbl YB\"AVIM.", "ru"
    )
    assert not is_plausible_transcript("Продолжение следует...", "ru")
    assert not is_plausible_transcript("Thank you for watching!", "en")
    assert not is_plausible_transcript("Sous-titres réalisés par la communauté", "fr")
    # A lone word that is not a real answer or question is dropped too.
    assert not is_plausible_transcript("Blah", "en")


def test_keeps_real_interview_questions_and_answers():
    assert is_plausible_transcript(
        "Pouvez-vous me parler de votre expérience ?", "fr"
    )
    assert is_plausible_transcript("Why did you choose that approach?", "en")
    assert is_plausible_transcript("ما هي نقاط قوتك؟", "ar")
    assert is_plausible_transcript("Oui.", "fr")
    assert is_plausible_transcript("Yes.", "en")
    assert is_plausible_transcript("Comment ?", "fr")
    # Fixed language settings reject a result in another language.
    assert not is_plausible_transcript("Продолжение следует", "ru")
    # Bilingual interviews switch languages: a supported language that differs
    # from the configured one must still be kept.
    assert is_plausible_transcript("Hello there, how are you?", "en")
    assert is_plausible_transcript("Tell me about your project.", "en")
    assert is_plausible_transcript("ما هي نقاط قوتك؟", "ar")
    # Groq/OpenAI verbose_json returns full language names; xAI uses codes and
    # some endpoints add a region. All three forms must be accepted.
    assert is_plausible_transcript(
        "Pouvez-vous me parler de votre expérience ?", "French"
    )
    assert is_plausible_transcript("Why did you choose that approach?", "English")
    assert is_plausible_transcript("ما هي نقاط قوتك؟", "Arabic")
    assert is_plausible_transcript("Comment gérez-vous le stress ?", "fr-FR")
    assert not is_plausible_transcript("Il nostro corso gratuito.", "Italian")


def test_mixing_real_text_with_cyrillic_noise_is_rejected():
    assert not is_plausible_transcript("Очень Mbl YBVIAMM today", "ru")
    assert is_plausible_transcript("Notre projet OVH fonctionne bien.", "fr")



    loop = asyncio.new_event_loop()
    try:
        session = BatchLiveSession(
            client=object(),
            config=StreamingConfig(sample_rate=16000),
            loop=loop,
            on_update=lambda update: None,
            chunk_seconds=1.0,
            max_chunk_seconds=3.0,
            silence_threshold=80.0,
        )
        soft = (np.sin(np.linspace(0, 400, 16000)) * 500).astype("<i2")
        session.push_audio(soft.tobytes(), sample_rate=16000, channels=1)
        assert not session._trailing_silence()  # quiet but continuous speech

        loud = (np.sin(np.linspace(0, 400, 16000)) * 3000).astype("<i2")
        session.push_audio(loud.tobytes(), sample_rate=16000, channels=1)
        dip = (np.sin(np.linspace(0, 80, 9600)) * 500).astype("<i2")
        session.push_audio(dip.tobytes(), sample_rate=16000, channels=1)
        assert session._trailing_silence()  # clear drop after louder speech
        session.cancel()
    finally:
        loop.close()


def test_batch_session_waits_for_a_pause_before_cutting_a_chunk():
    loop = asyncio.new_event_loop()
    try:
        session = BatchLiveSession(
            client=object(),
            config=StreamingConfig(sample_rate=16000),
            loop=loop,
            on_update=lambda update: None,
            chunk_seconds=1.0,
            max_chunk_seconds=2.0,
            silence_threshold=200.0,
        )
        tone = (np.sin(np.linspace(0, 40, 16000)) * 8000).astype("<i2")
        session.push_audio(tone.tobytes(), sample_rate=16000, channels=1)
        assert not session._ready_to_flush()  # no pause yet, keep the utterance whole

        session.push_audio(
            np.zeros(4800, dtype="<i2").tobytes(), sample_rate=16000, channels=1
        )
        assert not session._ready_to_flush()  # a 0.3 s dip is not a turn boundary

        session.push_audio(
            np.zeros(8000, dtype="<i2").tobytes(), sample_rate=16000, channels=1
        )
        assert session._ready_to_flush()

        capped = BatchLiveSession(
            client=object(),
            config=StreamingConfig(sample_rate=16000),
            loop=loop,
            on_update=lambda update: None,
            chunk_seconds=1.0,
            max_chunk_seconds=2.0,
        )
        long_tone = (np.sin(np.linspace(0, 80, 35200)) * 8000).astype("<i2")
        capped.push_audio(long_tone.tobytes(), sample_rate=16000, channels=1)
        assert capped._ready_to_flush()  # bounded latency without a pause
        session.cancel()
        capped.cancel()
    finally:
        loop.close()


def test_batch_session_flushes_a_short_tail_after_a_long_pause():
    loop = asyncio.new_event_loop()
    try:
        session = BatchLiveSession(
            client=object(),
            config=StreamingConfig(sample_rate=16000),
            loop=loop,
            on_update=lambda update: None,
            chunk_seconds=1.8,
            max_chunk_seconds=6.0,
            silence_threshold=200.0,
        )
        speech = (np.sin(np.linspace(0, 40, 8000)) * 8000).astype("<i2")  # 0.5 s
        pause = np.zeros(16000, dtype="<i2")  # 1.0 s
        session.push_audio(
            np.concatenate([speech, pause]).tobytes(),
            sample_rate=16000,
            channels=1,
        )
        assert session._buffered_seconds() < session._chunk_seconds
        assert session._ready_to_flush()  # leftover audio must not leak into the next question
        assert session._take_chunk(final=False) is not None
        session.cancel()
    finally:
        loop.close()


def test_batch_session_tracks_chunk_flushes():
    loop = asyncio.new_event_loop()
    try:
        session = BatchLiveSession(
            client=object(),
            config=StreamingConfig(sample_rate=16000),
            loop=loop,
            on_update=lambda update: None,
            chunk_seconds=1.0,
            max_chunk_seconds=2.0,
            silence_threshold=200.0,
        )
        assert session.flush_serial == 0
        tone = (np.sin(np.linspace(0, 80, 35200)) * 8000).astype("<i2")
        session.push_audio(tone.tobytes(), sample_rate=16000, channels=1)
        assert session.flush_serial == 0
        assert session._take_chunk(final=False) is not None
        assert session.flush_serial == 1
        session.cancel()
    finally:
        loop.close()


def test_batch_session_reports_full_utterance_readiness():
    loop = asyncio.new_event_loop()
    try:
        session = BatchLiveSession(
            client=object(),
            config=StreamingConfig(sample_rate=16000),
            loop=loop,
            on_update=lambda update: None,
            chunk_seconds=1.8,
            max_chunk_seconds=6.0,
            silence_threshold=200.0,
        )
        assert not session.has_untranscribed_speech()
        speech = (np.sin(np.linspace(0, 40, 8000)) * 8000).astype("<i2")
        session.push_audio(speech.tobytes(), sample_rate=16000, channels=1)
        assert session.has_untranscribed_speech()
        assert not session.is_transcribing
        session.cancel()
    finally:
        loop.close()


def test_batch_live_session_transcribes_buffered_audio():
    loop = asyncio.new_event_loop()
    loop_thread = threading.Thread(target=loop.run_forever, daemon=True)
    loop_thread.start()
    client = FakeBatchSttClient()
    updates = []
    closed = threading.Event()

    session = BatchLiveSession(
        client=client,
        config=StreamingConfig(model="whisper-large-v3-turbo", sample_rate=16000),
        loop=loop,
        on_update=updates.append,
        on_close=closed.set,
        chunk_seconds=1.0,
    )
    try:
        session.start()
        speech = (np.sin(np.linspace(0, 40, 19200)) * 8000).astype("<i2")
        pause = np.zeros(14400, dtype="<i2")  # 900 ms of silence closes the chunk
        session.push_audio(
            np.concatenate([speech, pause]).tobytes(),
            sample_rate=16000,
            channels=1,
        )

        deadline = time.monotonic() + 5.0
        while not updates and time.monotonic() < deadline:
            time.sleep(0.05)

        session.stop()
        assert closed.wait(timeout=5.0)
    finally:
        session.cancel()
        loop.call_soon_threadsafe(loop.stop)
        loop_thread.join(timeout=5.0)
        loop.close()

    assert len(client.calls) == 1
    assert client.calls[0]["filename"] == "live-0001.wav"
    assert client.calls[0]["model"] == "whisper-large-v3-turbo"
    assert client.calls[0]["prompt"] is None
    assert client.calls[0]["data"].startswith(b"RIFF")
    assert session.emitted_count >= 1
    assert updates[0].segments[0].text == "Hello world."


def test_batch_session_accepts_full_language_names_from_groq():
    loop = asyncio.new_event_loop()
    loop_thread = threading.Thread(target=loop.run_forever, daemon=True)
    loop_thread.start()
    client = FakeBatchSttClient(
        text="Pouvez-vous vous présenter ?", language="French"
    )
    updates = []
    closed = threading.Event()

    session = BatchLiveSession(
        client=client,
        config=StreamingConfig(model="whisper-large-v3-turbo", sample_rate=16000),
        loop=loop,
        on_update=updates.append,
        on_close=closed.set,
        chunk_seconds=1.0,
    )
    try:
        session.start()
        speech = (np.sin(np.linspace(0, 40, 19200)) * 8000).astype("<i2")
        pause = np.zeros(14400, dtype="<i2")
        session.push_audio(
            np.concatenate([speech, pause]).tobytes(),
            sample_rate=16000,
            channels=1,
        )
        deadline = time.monotonic() + 5.0
        while not updates and time.monotonic() < deadline:
            time.sleep(0.05)
        session.stop()
        assert closed.wait(timeout=5.0)
    finally:
        session.cancel()
        loop.call_soon_threadsafe(loop.stop)
        loop_thread.join(timeout=5.0)
        loop.close()

    assert updates
    assert updates[0].segments[0].text == "Pouvez-vous vous présenter ?"


class FlakyRateLimitSttClient(FakeBatchSttClient):
    def __init__(self):
        super().__init__(text="Pouvez-vous vous présenter ?", language="French")
        self.failures = 1

    async def stt_bytes(self, data, **kwargs):
        if self.failures:
            self.failures -= 1
            raise RateLimitError("rate limit reached")
        return await super().stt_bytes(data, **kwargs)


def test_batch_session_survives_a_rate_limit_and_keeps_listening():
    loop = asyncio.new_event_loop()
    loop_thread = threading.Thread(target=loop.run_forever, daemon=True)
    loop_thread.start()
    client = FlakyRateLimitSttClient()
    updates = []
    closed = threading.Event()

    session = BatchLiveSession(
        client=client,
        config=StreamingConfig(model="whisper-large-v3-turbo", sample_rate=16000),
        loop=loop,
        on_update=updates.append,
        on_close=closed.set,
        chunk_seconds=1.0,
    )
    try:
        session.start()
        speech = (np.sin(np.linspace(0, 40, 19200)) * 8000).astype("<i2")
        pause = np.zeros(14400, dtype="<i2")
        session.push_audio(
            np.concatenate([speech, pause]).tobytes(),
            sample_rate=16000,
            channels=1,
        )
        deadline = time.monotonic() + 8.0
        while not updates and time.monotonic() < deadline:
            time.sleep(0.05)
        session.stop()
        assert closed.wait(timeout=5.0)
    finally:
        session.cancel()
        loop.call_soon_threadsafe(loop.stop)
        loop_thread.join(timeout=5.0)
        loop.close()

    assert updates
    assert updates[0].segments[0].text == "Pouvez-vous vous présenter ?"
    assert session.is_active is False


def test_batch_session_forwards_previous_text_as_prompt_for_a_fixed_language():
    loop = asyncio.new_event_loop()
    loop_thread = threading.Thread(target=loop.run_forever, daemon=True)
    loop_thread.start()
    client = FakeBatchSttClient()
    updates = []

    session = BatchLiveSession(
        client=client,
        config=StreamingConfig(
            model="whisper-large-v3-turbo", sample_rate=16000, language="fr"
        ),
        loop=loop,
        on_update=updates.append,
        chunk_seconds=1.0,
    )
    speech = (np.sin(np.linspace(0, 40, 19200)) * 8000).astype("<i2")
    pause = np.zeros(14400, dtype="<i2")
    try:
        session.start()
        session.push_audio(
            np.concatenate([speech, pause]).tobytes(),
            sample_rate=16000,
            channels=1,
        )
        deadline = time.monotonic() + 5.0
        while len(updates) < 1 and time.monotonic() < deadline:
            time.sleep(0.05)
        session.push_audio(
            np.concatenate([speech, pause]).tobytes(),
            sample_rate=16000,
            channels=1,
        )
        while len(updates) < 2 and time.monotonic() < deadline:
            time.sleep(0.05)
        session.stop()
    finally:
        session.cancel()
        loop.call_soon_threadsafe(loop.stop)
        loop_thread.join(timeout=5.0)
        loop.close()

    assert len(client.calls) >= 2
    assert "Hello world." in (client.calls[1]["prompt"] or "")


def test_batch_session_omits_prompt_when_language_is_automatic():
    loop = asyncio.new_event_loop()
    loop_thread = threading.Thread(target=loop.run_forever, daemon=True)
    loop_thread.start()
    client = FakeBatchSttClient()
    updates = []

    session = BatchLiveSession(
        client=client,
        config=StreamingConfig(model="whisper-large-v3-turbo", sample_rate=16000),
        loop=loop,
        on_update=updates.append,
        chunk_seconds=1.0,
    )
    speech = (np.sin(np.linspace(0, 40, 19200)) * 8000).astype("<i2")
    pause = np.zeros(14400, dtype="<i2")
    try:
        session.start()
        for _ in range(2):
            session.push_audio(
                np.concatenate([speech, pause]).tobytes(),
                sample_rate=16000,
                channels=1,
            )
            deadline = time.monotonic() + 5.0
            expected = len(updates) + 1
            while len(updates) < expected and time.monotonic() < deadline:
                time.sleep(0.05)
        session.stop()
    finally:
        session.cancel()
        loop.call_soon_threadsafe(loop.stop)
        loop_thread.join(timeout=5.0)
        loop.close()

    assert len(client.calls) >= 2
    assert client.calls[1]["prompt"] is None
