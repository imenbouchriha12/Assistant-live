import asyncio
import json

import httpx
import pytest

from ai.grok_client import GrokClient
from core.exceptions import AIError, AuthenticationError, RateLimitError


def make_client(handler, provider="xai", api_key="sk-test", **kwargs):
    transport = httpx.MockTransport(handler)
    return GrokClient(
        base_url_provider=lambda: "https://api.test/v1",
        api_key_provider=lambda: api_key,
        provider_provider=lambda: provider,
        backoff=0.0,
        transport=transport,
        **kwargs,
    )


def response_payload(text="Hello", usage=None, response_id="resp_1"):
    return {
        "id": response_id,
        "model": "grok-4.7",
        "status": "completed",
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": text}],
            }
        ],
        "usage": usage
        or {
            "input_tokens": 12,
            "input_tokens_details": {"cached_tokens": 4},
            "output_tokens": 7,
            "output_tokens_details": {"reasoning_tokens": 2},
            "total_tokens": 19,
            "cost_in_usd_ticks": 123000,
        },
    }


def test_responses_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/responses"
        assert request.headers["Authorization"] == "Bearer sk-test"
        body = json.loads(request.content)
        assert body["model"] == "grok-4.7"
        assert body["input"] == [{"role": "user", "content": "hi"}]
        assert body["max_output_tokens"] == 64
        assert body["store"] is False
        assert body["stream"] is False
        return httpx.Response(200, json=response_payload(" Hello "))

    client = make_client(handler)
    result = asyncio.run(
        client.responses(
            [{"role": "user", "content": "hi"}],
            model="grok-4.7",
            max_output_tokens=64,
        )
    )
    assert result.text == "Hello"
    assert result.response_id == "resp_1"
    assert result.usage.input_tokens == 12
    assert result.usage.output_tokens == 7
    assert result.usage.total_tokens == 19
    assert result.usage.cached_input_tokens == 4
    assert result.usage.reasoning_tokens == 2
    assert result.usage.cost_usd == pytest.approx(0.0000123)


def test_missing_key_raises():
    client = GrokClient(
        base_url_provider=lambda: "https://api.test/v1",
        api_key_provider=lambda: None,
    )
    with pytest.raises(AuthenticationError):
        asyncio.run(
            client.responses([{"role": "user", "content": "hi"}], model="grok-4.7")
        )


def test_auth_error_maps():
    client = make_client(
        lambda request: httpx.Response(
            401, json={"error": {"message": "Invalid API key"}}
        )
    )
    with pytest.raises(AuthenticationError, match="Invalid API key"):
        asyncio.run(
            client.responses(
                [{"role": "user", "content": "hi"}],
                model="grok-4.7",
                max_retries=0,
            )
        )


def test_rate_limit_maps():
    client = make_client(lambda request: httpx.Response(429, json={}))
    with pytest.raises(RateLimitError):
        asyncio.run(
            client.responses(
                [{"role": "user", "content": "hi"}],
                model="grok-4.7",
                max_retries=0,
            )
        )


def test_empty_answer_raises():
    client = make_client(
        lambda request: httpx.Response(
            200,
            json={
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": "  "}],
                    }
                ]
            },
        )
    )
    with pytest.raises(AIError):
        asyncio.run(
            client.responses([{"role": "user", "content": "hi"}], model="grok-4.7")
        )


def test_404_reports_model_detail():
    client = make_client(
        lambda request: httpx.Response(
            404,
            json={
                "error": {
                    "message": "The model `retired-model` does not exist.",
                    "code": "model_not_found",
                }
            },
        ),
        provider="groq",
        api_key="groq-key",
    )
    with pytest.raises(AIError) as error:
        asyncio.run(
            client.responses(
                [{"role": "user", "content": "hi"}],
                model="retired-model",
                max_retries=0,
            )
        )
    message = str(error.value)
    assert "model" in message.casefold()
    assert "retired-model" in message


def test_transient_server_error_is_retried():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(503, json={"error": {"message": "busy"}})
        return httpx.Response(200, json=response_payload("Ready"))

    client = make_client(handler)
    result = asyncio.run(
        client.responses(
            [{"role": "user", "content": "hi"}],
            model="grok-4.7",
            max_retries=1,
        )
    )
    assert result.text == "Ready"
    assert calls["count"] == 2


def test_timeout_raises_after_retries():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    client = make_client(handler)
    with pytest.raises(AIError, match="timed out"):
        asyncio.run(
            client.responses(
                [{"role": "user", "content": "hi"}],
                model="grok-4.7",
                max_retries=0,
            )
        )


def test_streaming_text_and_usage():
    sse = "\n\n".join(
        [
            "event: response.created\ndata: "
            + json.dumps(
                {
                    "type": "response.created",
                    "response": {"id": "resp_stream", "model": "grok-4.7"},
                }
            ),
            "event: response.output_text.delta\ndata: "
            + json.dumps({"type": "response.output_text.delta", "delta": "Hello "}),
            "event: response.output_text.delta\ndata: "
            + json.dumps({"type": "response.output_text.delta", "delta": "world"}),
            "event: response.completed\ndata: "
            + json.dumps(
                {
                    "type": "response.completed",
                    "response": {
                        "id": "resp_stream",
                        "status": "completed",
                        "usage": {
                            "input_tokens": 8,
                            "output_tokens": 2,
                            "total_tokens": 10,
                        },
                    },
                }
            ),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["stream"] is True
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=sse,
        )

    client = make_client(handler)

    async def collect():
        deltas: list[str] = []
        usage = None
        completed = False
        response_id = ""
        async for event in client.stream_response(
            [{"role": "user", "content": "hi"}],
            model="grok-4.7",
        ):
            if event.delta:
                deltas.append(event.delta)
            if event.usage is not None:
                usage = event.usage
            completed = completed or event.completed
            response_id = event.response_id or response_id
        return "".join(deltas), usage, completed, response_id

    text, usage, completed, response_id = asyncio.run(collect())
    assert text == "Hello world"
    assert completed is True
    assert response_id == "resp_stream"
    assert usage is not None
    assert usage.total_tokens == 10


def test_streaming_auth_error_maps():
    client = make_client(
        lambda request: httpx.Response(
            401, json={"error": {"message": "Invalid API key"}}
        )
    )

    async def collect():
        async for _event in client.stream_response(
            [{"role": "user", "content": "hi"}],
            model="grok-4.7",
            max_retries=0,
        ):
            pass

    with pytest.raises(AuthenticationError, match="Invalid API key"):
        asyncio.run(collect())


def test_stt_file_success(tmp_path):
    audio = tmp_path / "clip.wav"
    audio.write_bytes(b"RIFF...")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/stt"
        assert request.headers["Authorization"] == "Bearer sk-test"
        assert "multipart/form-data" in request.headers["Content-Type"]
        body = request.content
        assert b'name="language"' in body and b"en" in body
        assert b'name="diarize"' in body
        # The audio file must be the last multipart field.
        assert body.rfind(b'name="file"') > body.rfind(b'name="model"')
        return httpx.Response(
            200,
            json={
                "text": "Tell me about yourself.",
                "language": "en",
                "duration": 2.5,
                "words": [
                    {"text": "Tell", "start": 0.1, "end": 0.3, "speaker": 0},
                    {"text": "me", "start": 0.3, "end": 0.4, "speaker": 0},
                ],
            },
        )

    client = make_client(handler)
    result = asyncio.run(
        client.stt_file(audio, model="grok-voice-transcribe-2.0", language="en")
    )
    assert result.text == "Tell me about yourself."
    assert result.language == "en"
    assert result.duration == 2.5
    assert result.words[0]["speaker"] == 0


def test_chat_completion_for_openai_compatible_provider():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer groq-key"
        body = json.loads(request.content)
        assert body["model"] == "openai/gpt-oss-120b"
        assert body["messages"] == [{"role": "user", "content": "hi"}]
        assert body["max_tokens"] == 64
        assert body["temperature"] == 0.6
        assert body["stream"] is False
        return httpx.Response(
            200,
            json={
                "id": "chat_1",
                "model": "openai/gpt-oss-120b",
                "choices": [
                    {
                        "message": {"role": "assistant", "content": " Hello "},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                    "total_tokens": 15,
                },
            },
        )

    client = make_client(handler, provider="groq", api_key="groq-key")
    result = asyncio.run(
        client.responses(
            [{"role": "user", "content": "hi"}],
            model="openai/gpt-oss-120b",
            max_output_tokens=64,
        )
    )
    assert result.text == "Hello"
    assert result.response_id == "chat_1"
    assert result.model == "openai/gpt-oss-120b"
    assert result.status == "stop"
    assert result.usage.input_tokens == 10
    assert result.usage.output_tokens == 5
    assert result.usage.total_tokens == 15


def test_chat_completion_accepts_content_parts():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": [
                                {"type": "text", "text": "Hello "},
                                {"type": "text", "text": "there"},
                            ]
                        }
                    }
                ]
            },
        )

    client = make_client(handler, provider="ollama", api_key="")
    result = asyncio.run(
        client.responses([{"role": "user", "content": "hi"}], model="qwen2.5:7b")
    )
    assert result.text.split() == ["Hello", "there"]


def test_keyless_provider_sends_no_authorization_header():
    def handler(request: httpx.Request) -> httpx.Response:
        assert "Authorization" not in request.headers
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "Local answer"}}]}
        )

    client = make_client(handler, provider="ollama", api_key="")
    result = asyncio.run(
        client.responses([{"role": "user", "content": "hi"}], model="qwen2.5:7b")
    )
    assert result.text == "Local answer"


def test_streaming_chat_completion():
    sse = "\n\n".join(
        [
            "data: "
            + json.dumps(
                {"id": "chat_stream", "choices": [{"delta": {"content": "Hello "}}]}
            ),
            "data: "
            + json.dumps(
                {
                    "id": "chat_stream",
                    "choices": [
                        {"delta": {"content": "world"}, "finish_reason": "stop"}
                    ],
                }
            ),
            "data: "
            + json.dumps(
                {
                    "choices": [{"delta": {}}],
                    "usage": {
                        "prompt_tokens": 3,
                        "completion_tokens": 2,
                        "total_tokens": 5,
                    },
                }
            ),
            "data: [DONE]",
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        body = json.loads(request.content)
        assert body["stream"] is True
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=sse,
        )

    client = make_client(handler, provider="groq", api_key="groq-key")

    async def collect():
        deltas: list[str] = []
        usage = None
        completed = False
        response_id = ""
        async for event in client.stream_response(
            [{"role": "user", "content": "hi"}],
            model="openai/gpt-oss-120b",
        ):
            if event.delta:
                deltas.append(event.delta)
            if event.usage is not None:
                usage = event.usage
            completed = completed or event.completed
            response_id = event.response_id or response_id
        return "".join(deltas), usage, completed, response_id

    text, usage, completed, response_id = asyncio.run(collect())
    assert text == "Hello world"
    assert completed is True
    assert response_id == "chat_stream"
    assert usage is not None
    assert usage.total_tokens == 5


def test_openai_compatible_stt(tmp_path):
    audio = tmp_path / "clip.wav"
    audio.write_bytes(b"RIFF...")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/audio/transcriptions"
        assert request.headers["Authorization"] == "Bearer groq-key"
        body = request.content
        assert b'name="model"' in body and b"whisper-large-v3-turbo" in body
        assert b'name="response_format"' in body and b"verbose_json" in body
        assert b'name="language"' in body and b"fr" in body
        assert b'name="file"' in body
        return httpx.Response(
            200,
            json={
                "text": "Parlez-moi de vous.",
                "language": "fr",
                "duration": 1.5,
                "words": [
                    {"word": "Parlez-moi", "start": 0.0, "end": 0.4},
                    {"word": "de", "start": 0.4, "end": 0.5},
                    {"word": "vous.", "start": 0.5, "end": 0.8},
                ],
            },
        )

    client = make_client(handler, provider="groq", api_key="groq-key")
    result = asyncio.run(
        client.stt_file(
            audio, model="whisper-large-v3-turbo", language="fr", diarize=False
        )
    )
    assert result.text == "Parlez-moi de vous."
    assert result.language == "fr"
    assert result.duration == 1.5
    assert result.words[0]["text"] == "Parlez-moi"


def test_stt_unsupported_provider_raises(tmp_path):
    audio = tmp_path / "clip.wav"
    audio.write_bytes(b"RIFF...")
    client = make_client(lambda request: httpx.Response(500), provider="ollama")

    with pytest.raises(AIError, match="not available"):
        asyncio.run(
            client.stt_file(audio, model="qwen2.5:7b")
        )


def test_stt_file_uses_openai_endpoint_for_groq(tmp_path):
    audio = tmp_path / "clip.wav"
    audio.write_bytes(b"RIFF...")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/audio/transcriptions"
        return httpx.Response(200, json={"text": "Recorded answer."})

    client = make_client(handler, provider="groq", api_key="groq-key")
    result = asyncio.run(
        client.stt_file(audio, model="whisper-large-v3-turbo", language="auto")
    )
    assert result.text == "Recorded answer."
