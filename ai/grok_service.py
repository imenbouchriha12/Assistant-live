"""High-level Grok workflows shared by UI-facing services."""

from __future__ import annotations

import logging
import threading
from typing import AsyncIterator, Callable

from ai import prompts
from ai.grok_client import GrokClient, GrokResult, TokenUsage
from config.constants import (
    DEFAULT_AI_MAX_RETRIES,
    DEFAULT_AI_TIMEOUT,
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_TEMPERATURE,
    SUPPORTED_LANGUAGES,
)
from config.settings import SettingsManager
from core.exceptions import ValidationError
from models.entities import Message, RetrievedChunk

logger = logging.getLogger(__name__)

DEFAULT_ANSWER_LANGUAGE = "fr"


class GrokService:
    """Builds grounded prompts, calls Grok and tracks token usage."""

    def __init__(self, client: GrokClient, settings: SettingsManager) -> None:
        self._client = client
        self._settings = settings
        self._usage_lock = threading.Lock()
        self._last_usage = TokenUsage()
        self._total_usage = TokenUsage()

    @property
    def client(self) -> GrokClient:
        return self._client

    @property
    def last_usage(self) -> TokenUsage:
        with self._usage_lock:
            return self._last_usage

    @property
    def usage_total(self) -> TokenUsage:
        with self._usage_lock:
            return self._total_usage

    def reset_usage(self) -> None:
        with self._usage_lock:
            self._last_usage = TokenUsage()
            self._total_usage = TokenUsage()

    def _model(self) -> str:
        return self._settings.get_str("ai.model", DEFAULT_MODEL) or DEFAULT_MODEL

    def _temperature(self) -> float:
        return self._settings.get_float("ai.temperature", DEFAULT_TEMPERATURE)

    def _max_output_tokens(self) -> int:
        return max(
            1, self._settings.get_int("ai.max_tokens", DEFAULT_MAX_TOKENS)
        )

    def _timeout(self) -> float:
        return self._settings.get_float("ai.timeout", DEFAULT_AI_TIMEOUT)

    def _max_retries(self) -> int:
        return max(
            0,
            self._settings.get_int("ai.max_retries", DEFAULT_AI_MAX_RETRIES),
        )

    def _language(self, language: str | None) -> str:
        if language in SUPPORTED_LANGUAGES:
            return language
        configured = self._settings.get_str(
            "ai.language", DEFAULT_ANSWER_LANGUAGE
        )
        if configured in SUPPORTED_LANGUAGES:
            return configured
        return DEFAULT_ANSWER_LANGUAGE

    def _record_usage(self, usage: TokenUsage) -> None:
        with self._usage_lock:
            self._last_usage = usage
            self._total_usage = self._total_usage + usage
            total = self._total_usage
        logger.info(
            "Grok usage: input=%d output=%d total=%d reasoning=%d cached=%d",
            usage.input_tokens,
            usage.output_tokens,
            usage.total_tokens,
            usage.reasoning_tokens,
            usage.cached_input_tokens,
        )
        logger.debug("Grok cumulative usage: %s", total)

    async def _complete(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
    ) -> str:
        if not messages:
            raise ValidationError("Nothing to send to the model.")
        result: GrokResult = await self._client.responses(
            messages,
            model=self._model(),
            temperature=(
                self._temperature() if temperature is None else float(temperature)
            ),
            max_output_tokens=(
                self._max_output_tokens()
                if max_output_tokens is None
                else max(1, int(max_output_tokens))
            ),
            store=False,
            timeout=self._timeout(),
            max_retries=self._max_retries(),
        )
        self._record_usage(result.usage)
        return result.text

    async def generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
    ) -> str:
        return await self._complete(
            messages,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )

    async def answer_question(
        self,
        question: str,
        language: str | None = None,
        context: list[RetrievedChunk] | None = None,
        transcript_tail: str = "",
        history: list[Message] | None = None,
        question_kind: str | None = None,
        profile_block: str = "",
        on_delta: Callable[[str], None] | None = None,
    ) -> str:
        language = self._language(language)
        if on_delta is None:
            messages = prompts.answer_messages(
                question=question,
                language=language,
                context=context,
                transcript_tail=transcript_tail,
                history=history,
                question_kind=question_kind,
                profile_block=profile_block,
            )
            return await self._complete(messages)

        parts: list[str] = []

        def forward(delta: str) -> None:
            parts.append(delta)
            on_delta(delta)

        async for delta in self.stream_answer(
            question=question,
            language=language,
            context=context,
            transcript_tail=transcript_tail,
            history=history,
            question_kind=question_kind,
            profile_block=profile_block,
        ):
            forward(delta)
        return "".join(parts)

    async def stream_answer(
        self,
        question: str,
        language: str | None = None,
        context: list[RetrievedChunk] | None = None,
        transcript_tail: str = "",
        history: list[Message] | None = None,
        question_kind: str | None = None,
        profile_block: str = "",
    ) -> AsyncIterator[str]:
        messages = prompts.answer_messages(
            question=question,
            language=self._language(language),
            context=context,
            transcript_tail=transcript_tail,
            history=history,
            question_kind=question_kind,
            profile_block=profile_block,
        )
        if not messages:
            raise ValidationError("Nothing to send to the model.")
        async for event in self._client.stream_response(
            messages,
            model=self._model(),
            temperature=self._temperature(),
            max_output_tokens=self._max_output_tokens(),
            store=False,
            timeout=self._timeout(),
            max_retries=self._max_retries(),
        ):
            if event.delta:
                yield event.delta
            if event.completed and event.usage is not None:
                self._record_usage(event.usage)

    async def summarize(self, transcript: str, language: str | None = None) -> str:
        return await self._complete(
            prompts.summary_messages(transcript, self._language(language)),
            temperature=0.4,
        )

    async def followups(self, transcript: str, language: str | None = None) -> str:
        return await self._complete(
            prompts.followup_messages(transcript, self._language(language)),
            temperature=0.7,
        )

    async def chat(
        self, language: str | None, history: list[dict[str, str]]
    ) -> str:
        return await self._complete(
            prompts.chat_messages(self._language(language), history)
        )

    async def test_connection(self, model: str) -> str:
        result = await self._client.test_connection(
            model,
            timeout=self._timeout(),
            max_retries=self._max_retries(),
        )
        return result
