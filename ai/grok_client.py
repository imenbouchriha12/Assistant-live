"""Async client for the xAI Grok Responses API and speech-to-text."""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Callable

import httpx

from config.constants import (
    DEFAULT_AI_MAX_RETRIES,
    DEFAULT_AI_TIMEOUT,
    DEFAULT_PROVIDER,
    provider_spec,
)
from core.exceptions import AIError, AuthenticationError, RateLimitError

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}
_MAX_RETRY_DELAY = 20.0


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


@dataclass(slots=True)
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cached_input_tokens: int = 0
    reasoning_tokens: int = 0
    cost_in_usd_ticks: int = 0

    @property
    def cost_usd(self) -> float:
        return self.cost_in_usd_ticks / 10_000_000_000

    def __add__(self, other: "TokenUsage") -> "TokenUsage":
        if not isinstance(other, TokenUsage):
            return NotImplemented
        return TokenUsage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            total_tokens=self.total_tokens + other.total_tokens,
            cached_input_tokens=self.cached_input_tokens + other.cached_input_tokens,
            reasoning_tokens=self.reasoning_tokens + other.reasoning_tokens,
            cost_in_usd_ticks=self.cost_in_usd_ticks + other.cost_in_usd_ticks,
        )


@dataclass(slots=True)
class GrokResult:
    text: str
    usage: TokenUsage = field(default_factory=TokenUsage)
    response_id: str = ""
    model: str = ""
    status: str = ""


@dataclass(slots=True)
class GrokStreamEvent:
    delta: str = ""
    usage: TokenUsage | None = None
    completed: bool = False
    response_id: str = ""


@dataclass(slots=True)
class SttFileResult:
    text: str = ""
    language: str = ""
    duration: float = 0.0
    words: list[dict[str, Any]] = field(default_factory=list)


class GrokClient:
    """Resilient wrapper around the xAI Responses and transcription endpoints."""

    def __init__(
        self,
        base_url_provider: Callable[[], str],
        api_key_provider: Callable[[], str | None],
        timeout: float = DEFAULT_AI_TIMEOUT,
        max_retries: int = DEFAULT_AI_MAX_RETRIES,
        backoff: float = 0.8,
        transport: httpx.AsyncBaseTransport | None = None,
        provider_provider: Callable[[], str] | None = None,
    ) -> None:
        self._base_url_provider = base_url_provider
        self._api_key_provider = api_key_provider
        self._provider_provider = provider_provider or (lambda: DEFAULT_PROVIDER)
        self._timeout = timeout
        self._max_retries = max(0, int(max_retries))
        self._backoff = max(0.0, float(backoff))
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    @property
    def provider(self) -> str:
        return (self._provider_provider() or DEFAULT_PROVIDER).strip().lower()

    @property
    def provider_spec(self):
        return provider_spec(self.provider)

    @property
    def api_style(self) -> str:
        return self.provider_spec.api_style

    @property
    def stt_style(self) -> str:
        return self.provider_spec.stt_style

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout, connect=min(20.0, self._timeout)),
                follow_redirects=True,
                transport=self._transport,
            )
        return self._client

    def _base_url(self) -> str:
        return self._base_url_provider().rstrip("/")

    @property
    def base_url(self) -> str:
        return self._base_url()

    def auth_headers(self) -> dict[str, str]:
        """Bearer headers without JSON content type (used by the WS handshake)."""
        key = (self._api_key_provider() or "").strip()
        if not key and self.provider_spec.requires_key:
            raise AuthenticationError(
                "No API key configured for this provider. Add it in Settings."
            )
        headers = {"User-Agent": "InterviewCopilot/1.0"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _headers(self) -> dict[str, str]:
        key = (self._api_key_provider() or "").strip()
        if not key and self.provider_spec.requires_key:
            raise AuthenticationError(
                "No API key configured for this provider. Add it in Settings."
            )
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "InterviewCopilot/1.0",
        }
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _timeout_for(self, timeout: float | None) -> httpx.Timeout:
        seconds = max(1.0, float(timeout if timeout is not None else self._timeout))
        return httpx.Timeout(seconds, connect=min(20.0, seconds))

    def _attempts(self, max_retries: int | None) -> int:
        if max_retries is None:
            return self._max_retries
        return max(0, int(max_retries))

    def _retry_delay(self, attempt: int, response: httpx.Response | None = None) -> float:
        if response is not None:
            header = response.headers.get("Retry-After")
            if header:
                try:
                    return min(_MAX_RETRY_DELAY, max(0.0, float(header)))
                except ValueError:
                    pass
        return min(_MAX_RETRY_DELAY, self._backoff * (2**attempt))

    @staticmethod
    def _error_detail(response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            return response.text[:300].strip()
        if not isinstance(payload, dict):
            return str(payload)[:300]
        error = payload.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error.get("code") or error)[:500]
        if error:
            return str(error)[:500]
        return str(payload.get("message") or "")[:500]

    @classmethod
    def _raise_for_status(cls, response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        detail = cls._error_detail(response)
        suffix = f" {detail}".rstrip() if detail else ""

        if response.status_code in (401, 403):
            raise AuthenticationError(
                f"The AI provider rejected the API key ({response.status_code}).{suffix}"
            )
        if response.status_code == 429:
            raise RateLimitError(
                f"The AI provider rate limit was reached. Try again in a moment.{suffix}"
            )
        if response.status_code == 404:
            raise AIError(
                "The AI endpoint or model was not found. Check the API base URL and "
                f"model in Settings.{suffix}"
            )
        if response.status_code >= 500:
            raise AIError(
                f"The AI service is temporarily unavailable ({response.status_code}). "
                "Please retry."
            )
        raise AIError(
            f"AI request failed ({response.status_code}): "
            f"{detail or 'unknown error'}"
        )

    @staticmethod
    def _parse_usage(payload: Any) -> TokenUsage:
        usage = payload if isinstance(payload, dict) else {}
        input_details = usage.get("input_tokens_details") or {}
        output_details = usage.get("output_tokens_details") or {}
        input_tokens = _as_int(usage.get("input_tokens", usage.get("prompt_tokens")))
        output_tokens = _as_int(
            usage.get("output_tokens", usage.get("completion_tokens"))
        )
        total_tokens = _as_int(usage.get("total_tokens")) or (
            input_tokens + output_tokens
        )
        return TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            cached_input_tokens=_as_int(
                input_details.get("cached_tokens") if isinstance(input_details, dict) else 0
            ),
            reasoning_tokens=_as_int(
                output_details.get("reasoning_tokens")
                if isinstance(output_details, dict)
                else 0
            ),
            cost_in_usd_ticks=_as_int(usage.get("cost_in_usd_ticks")),
        )

    @staticmethod
    def _error_message(payload: Any) -> str:
        if not isinstance(payload, dict):
            return str(payload or "").strip()
        error = payload.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error.get("code") or error).strip()
        if error:
            return str(error).strip()
        return str(payload.get("message") or "").strip()

    @classmethod
    def _extract_text(cls, payload: Any) -> str:
        if not isinstance(payload, dict):
            return ""
        direct = payload.get("output_text")
        if isinstance(direct, str) and direct.strip():
            return direct.strip()

        parts: list[str] = []
        refusal = ""
        for item in payload.get("output") or []:
            if not isinstance(item, dict):
                continue
            item_type = item.get("type")
            if item_type == "output_text":
                text = item.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
                continue
            if item_type != "message":
                continue
            content = item.get("content")
            if isinstance(content, str):
                if content.strip():
                    parts.append(content.strip())
                continue
            if not isinstance(content, list):
                continue
            for chunk in content:
                if not isinstance(chunk, dict):
                    continue
                chunk_type = chunk.get("type")
                if chunk_type in {"output_text", "text"}:
                    text = chunk.get("text")
                    if isinstance(text, str) and text.strip():
                        parts.append(text.strip())
                elif chunk_type == "refusal":
                    value = chunk.get("refusal") or chunk.get("text")
                    if value:
                        refusal = str(value).strip()
        if parts:
            return "\n".join(parts).strip()
        if refusal:
            raise AIError(f"The model refused the request: {refusal}")
        return ""

    @staticmethod
    def _extract_chat_text(payload: Any) -> str:
        if not isinstance(payload, dict):
            return ""
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            return ""
        parts: list[str] = []
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            message = choice.get("message")
            if not isinstance(message, dict):
                continue
            content = message.get("content")
            if isinstance(content, str) and content.strip():
                parts.append(content.strip())
            elif isinstance(content, list):
                for chunk in content:
                    if not isinstance(chunk, dict):
                        continue
                    text = chunk.get("text")
                    if isinstance(text, str) and text.strip():
                        parts.append(text.strip())
        return "\n".join(parts).strip()

    def _payload(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float,
        max_output_tokens: int,
        store: bool,
        stream: bool,
        previous_response_id: str | None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "input": messages,
            "temperature": max(0.0, min(2.0, float(temperature))),
            "max_output_tokens": max(1, int(max_output_tokens)),
            "store": bool(store),
            "stream": bool(stream),
        }
        if previous_response_id:
            payload["previous_response_id"] = previous_response_id
        return payload

    async def responses(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float = 0.6,
        max_output_tokens: int = 1024,
        store: bool = False,
        timeout: float | None = None,
        max_retries: int | None = None,
        previous_response_id: str | None = None,
    ) -> GrokResult:
        """Create a non-streaming completion with the configured provider."""
        if self.api_style != "responses":
            return await self._chat_completion(
                messages,
                model=model,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                timeout=timeout,
                max_retries=max_retries,
            )
        url = f"{self._base_url()}/responses"
        headers = self._headers()
        payload = self._payload(
            messages,
            model,
            temperature,
            max_output_tokens,
            store,
            False,
            previous_response_id,
        )
        attempts = self._attempts(max_retries)
        logger.debug(
            "Grok responses request model=%s messages=%d tokens=%d",
            model,
            len(messages),
            max_output_tokens,
        )

        for attempt in range(attempts + 1):
            try:
                response = await self._get_client().post(
                    url,
                    json=payload,
                    headers=headers,
                    timeout=self._timeout_for(timeout),
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt < attempts:
                    delay = self._retry_delay(attempt)
                    logger.warning(
                        "Grok request failed (%s), retrying in %.1fs (%d/%d)",
                        exc.__class__.__name__,
                        delay,
                        attempt + 1,
                        attempts,
                    )
                    await asyncio.sleep(delay)
                    continue
                if isinstance(exc, httpx.TimeoutException):
                    raise AIError(
                        "The AI request timed out. Check your connection or increase "
                        "the timeout in Settings."
                    ) from exc
                raise AIError(f"Could not reach the AI provider: {exc}") from exc

            if response.status_code in _RETRYABLE_STATUS and attempt < attempts:
                delay = self._retry_delay(attempt, response)
                logger.warning(
                    "Grok returned %s, retrying in %.1fs (%d/%d)",
                    response.status_code,
                    delay,
                    attempt + 1,
                    attempts,
                )
                await asyncio.sleep(delay)
                continue

            self._raise_for_status(response)
            try:
                data = response.json()
            except ValueError as exc:
                raise AIError("The AI provider returned an unreadable response.") from exc
            text = self._extract_text(data)
            if not text:
                raise AIError("The model returned an empty answer.")
            return GrokResult(
                text=text,
                usage=self._parse_usage(data.get("usage") if isinstance(data, dict) else {}),
                response_id=str(data.get("id") or "") if isinstance(data, dict) else "",
                model=str(data.get("model") or model) if isinstance(data, dict) else model,
                status=str(data.get("status") or "") if isinstance(data, dict) else "",
            )

        raise AIError("AI request failed after all retries.")

    async def stream_response(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float = 0.6,
        max_output_tokens: int = 1024,
        store: bool = False,
        timeout: float | None = None,
        max_retries: int | None = None,
        previous_response_id: str | None = None,
    ) -> AsyncIterator[GrokStreamEvent]:
        """Stream a completion as text deltas and a final usage event."""
        if self.api_style != "responses":
            async for event in self._stream_chat_completion(
                messages,
                model=model,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                timeout=timeout,
                max_retries=max_retries,
            ):
                yield event
            return
        url = f"{self._base_url()}/responses"
        headers = self._headers()
        payload = self._payload(
            messages,
            model,
            temperature,
            max_output_tokens,
            store,
            True,
            previous_response_id,
        )
        attempts = self._attempts(max_retries)
        logger.debug(
            "Grok streaming request model=%s messages=%d tokens=%d",
            model,
            len(messages),
            max_output_tokens,
        )

        for attempt in range(attempts + 1):
            emitted = False
            try:
                async with self._get_client().stream(
                    "POST",
                    url,
                    json=payload,
                    headers=headers,
                    timeout=self._timeout_for(timeout),
                ) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        if (
                            response.status_code in _RETRYABLE_STATUS
                            and attempt < attempts
                        ):
                            delay = self._retry_delay(attempt, response)
                            logger.warning(
                                "Grok stream returned %s, retrying in %.1fs (%d/%d)",
                                response.status_code,
                                delay,
                                attempt + 1,
                                attempts,
                            )
                            await asyncio.sleep(delay)
                            continue
                        self._raise_for_status(response)

                    response_id = ""
                    usage = TokenUsage()
                    final_text = ""
                    async for line in response.aiter_lines():
                        if not line or line.startswith(":") or line.startswith("event:"):
                            continue
                        if not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if not raw or raw == "[DONE]":
                            continue
                        try:
                            event = json.loads(raw)
                        except json.JSONDecodeError:
                            logger.debug("Ignoring malformed SSE frame: %s", raw[:200])
                            continue
                        if not isinstance(event, dict):
                            continue

                        event_type = event.get("type")
                        if event_type == "response.created":
                            snapshot = event.get("response") or {}
                            if isinstance(snapshot, dict):
                                response_id = str(snapshot.get("id") or response_id)
                        elif event_type == "response.output_text.delta":
                            delta = event.get("delta")
                            if isinstance(delta, str) and delta:
                                emitted = True
                                yield GrokStreamEvent(delta=delta)
                        elif event_type == "response.completed":
                            snapshot = event.get("response") or {}
                            if isinstance(snapshot, dict):
                                response_id = str(snapshot.get("id") or response_id)
                                usage = self._parse_usage(snapshot.get("usage"))
                                final_text = self._extract_text(snapshot)
                            if not emitted and final_text:
                                emitted = True
                                yield GrokStreamEvent(delta=final_text)
                            yield GrokStreamEvent(
                                usage=usage,
                                completed=True,
                                response_id=response_id,
                            )
                            if not emitted:
                                raise AIError("The model returned an empty answer.")
                            return
                        elif event_type in {"response.failed", "response.incomplete"}:
                            snapshot = event.get("response") or {}
                            detail = self._error_message(snapshot) or self._error_message(
                                event
                            )
                            if event_type == "response.incomplete":
                                reason = ""
                                if isinstance(snapshot, dict):
                                    reason = str(
                                        (snapshot.get("incomplete_details") or {}).get(
                                            "reason"
                                        )
                                        or ""
                                    )
                                detail = detail or reason or "the response was incomplete"
                                raise AIError(
                                    f"The model stopped before completing the answer: {detail}"
                                )
                            raise AIError(
                                f"AI streaming failed: {detail or 'unknown error'}"
                            )
                        elif event_type == "error":
                            detail = self._error_message(event) or "unknown error"
                            raise AIError(f"AI streaming error: {detail}")

                    if not emitted and final_text:
                        emitted = True
                        yield GrokStreamEvent(delta=final_text)
                    yield GrokStreamEvent(
                        usage=usage,
                        completed=True,
                        response_id=response_id,
                    )
                    if not emitted:
                        raise AIError("The model returned an empty answer.")
                    return
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if emitted or attempt >= attempts:
                    if isinstance(exc, httpx.TimeoutException):
                        raise AIError(
                            "The AI streaming request timed out. Check your connection "
                            "or increase the timeout in Settings."
                        ) from exc
                    raise AIError(f"Could not reach the AI provider: {exc}") from exc
                delay = self._retry_delay(attempt)
                logger.warning(
                    "AI stream failed (%s), retrying in %.1fs (%d/%d)",
                    exc.__class__.__name__,
                    delay,
                    attempt + 1,
                    attempts,
                )
                await asyncio.sleep(delay)

        raise AIError("AI streaming request failed after all retries.")

    async def _chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        model: str,
        temperature: float,
        max_output_tokens: int,
        timeout: float | None,
        max_retries: int | None,
    ) -> GrokResult:
        url = f"{self._base_url()}/chat/completions"
        headers = self._headers()
        payload = {
            "model": model,
            "messages": messages,
            "temperature": max(0.0, min(2.0, float(temperature))),
            "max_tokens": max(1, int(max_output_tokens)),
            "stream": False,
        }
        attempts = self._attempts(max_retries)
        logger.debug(
            "Chat completion request model=%s messages=%d tokens=%d",
            model,
            len(messages),
            max_output_tokens,
        )

        for attempt in range(attempts + 1):
            try:
                response = await self._get_client().post(
                    url,
                    json=payload,
                    headers=headers,
                    timeout=self._timeout_for(timeout),
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt < attempts:
                    delay = self._retry_delay(attempt)
                    logger.warning(
                        "AI request failed (%s), retrying in %.1fs (%d/%d)",
                        exc.__class__.__name__,
                        delay,
                        attempt + 1,
                        attempts,
                    )
                    await asyncio.sleep(delay)
                    continue
                if isinstance(exc, httpx.TimeoutException):
                    raise AIError(
                        "The AI request timed out. Check your connection or increase "
                        "the timeout in Settings."
                    ) from exc
                raise AIError(f"Could not reach the AI provider: {exc}") from exc

            if response.status_code in _RETRYABLE_STATUS and attempt < attempts:
                delay = self._retry_delay(attempt, response)
                logger.warning(
                    "AI provider returned %s, retrying in %.1fs (%d/%d)",
                    response.status_code,
                    delay,
                    attempt + 1,
                    attempts,
                )
                await asyncio.sleep(delay)
                continue

            self._raise_for_status(response)
            try:
                data = response.json()
            except ValueError as exc:
                raise AIError("The AI provider returned an unreadable response.") from exc
            text = self._extract_chat_text(data)
            if not text:
                raise AIError("The model returned an empty answer.")
            choice = {}
            if isinstance(data, dict):
                choices = data.get("choices")
                if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                    choice = choices[0]
            return GrokResult(
                text=text,
                usage=self._parse_usage(
                    data.get("usage") if isinstance(data, dict) else {}
                ),
                response_id=str(data.get("id") or "") if isinstance(data, dict) else "",
                model=str(data.get("model") or model) if isinstance(data, dict) else model,
                status=str(choice.get("finish_reason") or ""),
            )

        raise AIError("AI request failed after all retries.")

    async def _stream_chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        model: str,
        temperature: float,
        max_output_tokens: int,
        timeout: float | None,
        max_retries: int | None,
    ) -> AsyncIterator[GrokStreamEvent]:
        url = f"{self._base_url()}/chat/completions"
        headers = self._headers()
        payload = {
            "model": model,
            "messages": messages,
            "temperature": max(0.0, min(2.0, float(temperature))),
            "max_tokens": max(1, int(max_output_tokens)),
            "stream": True,
        }
        attempts = self._attempts(max_retries)
        logger.debug(
            "Chat streaming request model=%s messages=%d tokens=%d",
            model,
            len(messages),
            max_output_tokens,
        )

        for attempt in range(attempts + 1):
            emitted = False
            try:
                async with self._get_client().stream(
                    "POST",
                    url,
                    json=payload,
                    headers=headers,
                    timeout=self._timeout_for(timeout),
                ) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        if (
                            response.status_code in _RETRYABLE_STATUS
                            and attempt < attempts
                        ):
                            delay = self._retry_delay(attempt, response)
                            logger.warning(
                                "AI stream returned %s, retrying in %.1fs (%d/%d)",
                                response.status_code,
                                delay,
                                attempt + 1,
                                attempts,
                            )
                            await asyncio.sleep(delay)
                            continue
                        self._raise_for_status(response)

                    response_id = ""
                    usage = TokenUsage()
                    finished = False
                    async for line in response.aiter_lines():
                        if not line or line.startswith(":") or line.startswith("event:"):
                            continue
                        if not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if not raw:
                            continue
                        if raw == "[DONE]":
                            finished = True
                            break
                        try:
                            event = json.loads(raw)
                        except json.JSONDecodeError:
                            logger.debug("Ignoring malformed SSE frame: %s", raw[:200])
                            continue
                        if not isinstance(event, dict):
                            continue
                        if event.get("error"):
                            detail = self._error_message(event) or "unknown error"
                            raise AIError(f"The AI provider reported an error: {detail}")
                        if event.get("usage"):
                            usage = self._parse_usage(event.get("usage"))
                        if event.get("id"):
                            response_id = str(event.get("id"))
                        choices = event.get("choices")
                        if not isinstance(choices, list):
                            continue
                        for choice in choices:
                            if not isinstance(choice, dict):
                                continue
                            delta = choice.get("delta")
                            if isinstance(delta, dict):
                                content = delta.get("content")
                                if isinstance(content, str) and content:
                                    emitted = True
                                    yield GrokStreamEvent(delta=content)
                                elif isinstance(content, list):
                                    for chunk in content:
                                        if not isinstance(chunk, dict):
                                            continue
                                        text = chunk.get("text")
                                        if isinstance(text, str) and text:
                                            emitted = True
                                            yield GrokStreamEvent(delta=text)
                            if choice.get("finish_reason"):
                                finished = True

                    if not emitted:
                        raise AIError("The model returned an empty answer.")
                    yield GrokStreamEvent(
                        usage=usage,
                        completed=True,
                        response_id=response_id,
                    )
                    if finished:
                        logger.debug("Chat stream finished")
                    return
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if emitted or attempt >= attempts:
                    if isinstance(exc, httpx.TimeoutException):
                        raise AIError(
                            "The AI streaming request timed out. Check your connection "
                            "or increase the timeout in Settings."
                        ) from exc
                    raise AIError(f"Could not reach the AI provider: {exc}") from exc
                delay = self._retry_delay(attempt)
                logger.warning(
                    "AI stream failed (%s), retrying in %.1fs (%d/%d)",
                    exc.__class__.__name__,
                    delay,
                    attempt + 1,
                    attempts,
                )
                await asyncio.sleep(delay)

        raise AIError("AI streaming request failed after all retries.")

    async def stream(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float = 0.6,
        max_output_tokens: int = 1024,
        store: bool = False,
        timeout: float | None = None,
        max_retries: int | None = None,
        previous_response_id: str | None = None,
    ) -> AsyncIterator[str]:
        """Convenience streaming iterator that yields only answer text deltas."""
        async for event in self.stream_response(
            messages,
            model=model,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            store=store,
            timeout=timeout,
            max_retries=max_retries,
            previous_response_id=previous_response_id,
        ):
            if event.delta:
                yield event.delta

    async def stt_file(
        self,
        audio_path: Path,
        model: str,
        language: str | None = None,
        diarize: bool = True,
        filler_words: bool = False,
        keyterms: list[str] | None = None,
        timeout: float = 180.0,
    ) -> SttFileResult:
        """Transcribe an audio file with the configured provider."""
        if self.stt_style == "none":
            raise AIError(
                "Speech-to-text is not available for this provider. "
                "Choose Groq or xAI in Settings."
            )
        if self.stt_style != "xai":
            path = Path(audio_path)
            if not path.exists():
                raise AIError("Recording file was not found.")
            return await self.stt_bytes(
                path.read_bytes(),
                filename=path.name,
                model=model,
                language=language,
                timeout=timeout,
            )

        url = f"{self._base_url()}/stt"
        headers = self.auth_headers()

        normalized_language = (language or "").strip().lower()
        if normalized_language == "auto":
            normalized_language = ""
        data: dict[str, str] = {"model": model}
        if normalized_language:
            data["language"] = normalized_language
            if normalized_language in {"ar", "de", "en", "es", "fr", "ja", "pt", "ru", "sv", "vi", "zh"}:
                data["format"] = "true"
        if diarize:
            data["diarize"] = "true"
        if filler_words:
            data["filler_words"] = "true"
        # Repeatable ``keyterm`` fields go through the multipart list so they can
        # repeat; httpx writes these before the file, keeping audio last.
        fields = [
            ("keyterm", (None, cleaned))
            for cleaned in (str(term or "").strip()[:50] for term in (keyterms or [])[:100])
            if cleaned
        ]

        path = Path(audio_path)
        if not path.exists():
            raise AIError("Recording file was not found.")
        try:
            with path.open("rb") as handle:
                response = await self._get_client().post(
                    url,
                    headers=headers,
                    data=data,
                    files=[*fields, ("file", (path.name, handle, "application/octet-stream"))],
                    timeout=httpx.Timeout(max(10.0, timeout), connect=20.0),
                )
        except httpx.TimeoutException as exc:
            raise AIError("Transcription timed out. Try a shorter recording.") from exc
        except httpx.HTTPError as exc:
            raise AIError(f"Could not reach the transcription API: {exc}") from exc

        self._raise_for_status(response)
        try:
            payload = response.json()
        except ValueError as exc:
            raise AIError("Transcription returned an unreadable response.") from exc
        if not isinstance(payload, dict):
            raise AIError("Transcription returned an unreadable response.")
        text = str(payload.get("text") or "").strip()
        if not text:
            raise AIError("No speech was detected in the recording.")
        words = payload.get("words")
        return SttFileResult(
            text=text,
            language=str(payload.get("language") or ""),
            duration=max(0.0, float(payload.get("duration") or 0.0)),
            words=[item for item in words if isinstance(item, dict)] if isinstance(words, list) else [],
        )

    async def stt_bytes(
        self,
        data: bytes,
        *,
        filename: str,
        model: str,
        language: str | None = None,
        prompt: str | None = None,
        timeout: float = 180.0,
    ) -> SttFileResult:
        """Transcribe in-memory audio through an OpenAI-compatible endpoint."""
        if self.stt_style == "none":
            raise AIError(
                "Speech-to-text is not available for this provider. "
                "Choose Groq or xAI in Settings."
            )
        if self.stt_style == "xai":
            raise AIError("Use stt_file() for the xAI speech endpoint.")
        if not data:
            raise AIError("No speech was detected in the recording.")

        url = f"{self._base_url()}/audio/transcriptions"
        headers = self.auth_headers()
        normalized_language = (language or "").strip().lower()
        if normalized_language == "auto":
            normalized_language = ""
        fields: dict[str, str] = {
            "model": model,
            "response_format": "verbose_json",
        }
        if normalized_language:
            fields["language"] = normalized_language
        if prompt:
            # Context from the previous chunk keeps wording, names and
            # punctuation consistent when one question spans two chunks.
            fields["prompt"] = str(prompt).strip()[-600:]
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        try:
            response = await self._get_client().post(
                url,
                headers=headers,
                data=fields,
                files={"file": (filename, data, mime)},
                timeout=httpx.Timeout(max(10.0, timeout), connect=20.0),
            )
        except httpx.TimeoutException as exc:
            raise AIError("Transcription timed out. Try a shorter recording.") from exc
        except httpx.HTTPError as exc:
            raise AIError(f"Could not reach the transcription API: {exc}") from exc

        self._raise_for_status(response)
        try:
            payload = response.json()
        except ValueError as exc:
            raise AIError("Transcription returned an unreadable response.") from exc
        if not isinstance(payload, dict):
            raise AIError("Transcription returned an unreadable response.")
        text = str(payload.get("text") or "").strip()
        if not text:
            raise AIError("No speech was detected in the recording.")

        words: list[dict[str, Any]] = []
        raw_words = payload.get("words")
        if isinstance(raw_words, list):
            for item in raw_words:
                if not isinstance(item, dict):
                    continue
                value = item.get("word") or item.get("text")
                if not isinstance(value, str) or not value.strip():
                    continue
                start = _as_float(item.get("start"))
                end = _as_float(item.get("end")) or start
                words.append(
                    {"text": value.strip(), "start": start, "end": max(start, end)}
                )

        duration = max(0.0, _as_float(payload.get("duration")))
        if duration <= 0.0 and words:
            duration = max(word["end"] for word in words)
        return SttFileResult(
            text=text,
            language=str(payload.get("language") or ""),
            duration=duration,
            words=words,
        )

    async def test_connection(
        self,
        model: str,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> str:
        """Minimal round-trip used by the settings screen."""
        result = await self.responses(
            [{"role": "user", "content": "Reply with the single word: ready"}],
            model=model,
            temperature=0.0,
            max_output_tokens=512,
            store=False,
            timeout=timeout,
            max_retries=max_retries,
        )
        return result.text

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None
