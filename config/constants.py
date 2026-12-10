"""Immutable application-wide constants."""

from __future__ import annotations

from dataclasses import dataclass

APP_NAME = "InterviewCopilot"
APP_DISPLAY_NAME = "Interview Copilot"
APP_VERSION = "1.1.5"
ORG_NAME = "InterviewCopilot"
APP_TAGLINE = "AI interview assistant"

DEFAULT_API_BASE = "https://api.x.ai/v1"
DEFAULT_MODEL = "grok-4.7"
DEFAULT_STT_MODEL = "grok-voice-transcribe-2.0"
DEFAULT_PROVIDER = "xai"
DEFAULT_STT_LANGUAGE = "auto"
DEFAULT_STT_ENDPOINTING_MS = 500
DEFAULT_STT_SMART_TURN = 0.6
DEFAULT_STT_SMART_TURN_TIMEOUT_MS = 3000

DEFAULT_TEMPERATURE = 0.6
DEFAULT_MAX_TOKENS = 2048
DEFAULT_AI_TIMEOUT = 120.0
DEFAULT_AI_MAX_RETRIES = 2

DEFAULT_CHUNK_SIZE = 900
DEFAULT_CHUNK_OVERLAP = 150
DEFAULT_TOP_K = 4

SUPPORTED_LANGUAGES = ("en", "fr", "ar")
LANGUAGE_LABELS = {"en": "English", "fr": "Français", "ar": "العربية"}
RTL_LANGUAGES = frozenset({"ar"})

# Personal knowledge base categories (stable slugs; labels live in locales).
KNOWLEDGE_CATEGORIES = (
    "personal_introduction",
    "education",
    "internships",
    "technical_skills",
    "academic_projects",
    "professional_projects",
    "ai_ml",
    "software_engineering",
    "motivation",
    "hr_questions",
    "behavioral_questions",
    "technical_questions",
    "project_questions",
)
QUESTION_CATEGORIES = frozenset(
    {
        "hr_questions",
        "behavioral_questions",
        "technical_questions",
        "project_questions",
    }
)

QA_DIFFICULTIES = ("beginner", "intermediate", "advanced")

# Confidence above which a prepared answer is returned without calling the model.
DEFAULT_QA_MATCH_THRESHOLD = 0.78
QA_MATCH_MIN_THRESHOLD = 0.40
QA_MATCH_MAX_THRESHOLD = 0.99

# Secret names stored in the encrypted local store.
SECRET_API_KEY = "xai_api_key"

API_KEY_ENV_VAR = "XAI_API_KEY"


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    """Capabilities and defaults for one AI provider."""

    id: str
    base_url: str
    model: str
    stt_model: str
    api_style: str
    stt_style: str
    live_style: str
    secret_name: str
    env_var: str
    requires_key: bool
    key_url: str = ""


AI_PROVIDERS: dict[str, ProviderSpec] = {
    "xai": ProviderSpec(
        id="xai",
        base_url=DEFAULT_API_BASE,
        model=DEFAULT_MODEL,
        stt_model=DEFAULT_STT_MODEL,
        api_style="responses",
        stt_style="xai",
        live_style="xai",
        secret_name=SECRET_API_KEY,
        env_var=API_KEY_ENV_VAR,
        requires_key=True,
        key_url="https://console.x.ai",
    ),
    "groq": ProviderSpec(
        id="groq",
        base_url="https://api.groq.com/openai/v1",
        model="openai/gpt-oss-120b",
        stt_model="whisper-large-v3-turbo",
        api_style="chat",
        stt_style="openai",
        live_style="batch",
        secret_name="groq_api_key",
        env_var="GROQ_API_KEY",
        requires_key=True,
        key_url="https://console.groq.com/keys",
    ),
    "ollama": ProviderSpec(
        id="ollama",
        base_url="http://localhost:11434/v1",
        model="qwen2.5:7b",
        stt_model="local",
        api_style="chat",
        stt_style="none",
        live_style="none",
        secret_name="ollama_api_key",
        env_var="OLLAMA_API_KEY",
        requires_key=False,
        key_url="https://ollama.com/download",
    ),
    "openrouter": ProviderSpec(
        id="openrouter",
        base_url="https://openrouter.ai/api/v1",
        model="meta-llama/llama-3.3-70b-instruct:free",
        stt_model="none",
        api_style="chat",
        stt_style="none",
        live_style="none",
        secret_name="openrouter_api_key",
        env_var="OPENROUTER_API_KEY",
        requires_key=True,
        key_url="https://openrouter.ai/keys",
    ),
    "custom": ProviderSpec(
        id="custom",
        base_url="",
        model="",
        stt_model="",
        api_style="chat",
        stt_style="openai",
        live_style="batch",
        secret_name="custom_api_key",
        env_var="AI_API_KEY",
        requires_key=True,
    ),
}

AI_PROVIDER_ORDER = ("xai", "groq", "ollama", "openrouter", "custom")


def provider_spec(provider: str | None) -> ProviderSpec:
    return AI_PROVIDERS.get((provider or "").strip().lower(), AI_PROVIDERS[DEFAULT_PROVIDER])

# UI thresholds (px) used for responsive layout decisions.
SIDEBAR_EXPANDED_WIDTH = 236
SIDEBAR_COMPACT_WIDTH = 76
COMPACT_BREAKPOINT = 1080
