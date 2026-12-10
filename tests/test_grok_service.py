import asyncio

from ai.grok_client import GrokResult, GrokStreamEvent, TokenUsage
from ai.grok_service import GrokService
from config.settings import SettingsManager
from models.entities import RetrievedChunk


class FakeGrokClient:
    def __init__(self) -> None:
        self.last_messages = []
        self.last_options = {}
        self.test_model = ""

    async def responses(self, messages, **options):
        self.last_messages = messages
        self.last_options = options
        return GrokResult(
            text="Grounded answer.",
            usage=TokenUsage(
                input_tokens=30,
                output_tokens=10,
                total_tokens=40,
                reasoning_tokens=4,
            ),
            response_id="resp_1",
            model=options.get("model", ""),
        )

    async def stream_response(self, messages, **options):
        self.last_messages = messages
        self.last_options = options
        yield GrokStreamEvent(delta="Grounded ")
        yield GrokStreamEvent(delta="answer.")
        yield GrokStreamEvent(
            usage=TokenUsage(input_tokens=20, output_tokens=5, total_tokens=25),
            completed=True,
            response_id="resp_stream",
        )

    async def test_connection(self, model, timeout=None, max_retries=None):
        self.test_model = model
        return "ready"


def make_service(tmp_path):
    settings = SettingsManager(tmp_path / "settings.json")
    client = FakeGrokClient()
    return GrokService(client, settings), client, settings


def test_answer_question_builds_hr_prompt_and_tracks_usage(tmp_path):
    service, client, _settings = make_service(tmp_path)
    chunk = RetrievedChunk(
        document_id="doc-1",
        filename="cv.pdf",
        text="Eight years of Python experience.",
        score=0.9,
        category="professional_projects",
    )

    answer = asyncio.run(
        service.answer_question(
            "Parlez-moi de vous.",
            "",
            context=[chunk],
            transcript_tail="Question précédente.",
        )
    )

    assert answer == "Grounded answer."
    assert client.last_options["model"] == "grok-4.7"
    assert client.last_options["store"] is False
    system = client.last_messages[0]["content"]
    assert "natural conversational French" in system
    assert "HR / behavioural" in system
    assert "Eight years of Python experience" in client.last_messages[-1]["content"]
    assert service.last_usage.total_tokens == 40
    assert service.usage_total.total_tokens == 40


def test_stream_answer_forwards_deltas_and_records_usage(tmp_path):
    service, _client, _settings = make_service(tmp_path)

    async def collect():
        parts = []
        async for delta in service.stream_answer(
            "How do you design an idempotent API?",
            "en",
        ):
            parts.append(delta)
        return "".join(parts)

    assert asyncio.run(collect()) == "Grounded answer."
    assert service.last_usage.total_tokens == 25


def test_streaming_callback_aggregates_answer(tmp_path):
    service, _client, _settings = make_service(tmp_path)
    chunks: list[str] = []

    answer = asyncio.run(
        service.answer_question(
            "Décrivez une migration que vous avez menée.",
            "fr",
            on_delta=chunks.append,
        )
    )

    assert answer == "Grounded answer."
    assert chunks == ["Grounded ", "answer."]
    assert "project context" in _system_prompt(service)


def _system_prompt(service: GrokService) -> str:
    return service.client.last_messages[0]["content"]


def test_test_connection_uses_configured_model(tmp_path):
    service, client, _settings = make_service(tmp_path)
    assert asyncio.run(service.test_connection("grok-test")) == "ready"
    assert client.test_model == "grok-test"
