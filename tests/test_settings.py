from config.settings import SettingsManager
from core.security import SecretStore
from services.settings_service import AppSettings


def test_defaults_and_persistence(tmp_path):
    path = tmp_path / "settings.json"
    manager = SettingsManager(path)
    assert manager.get_str("ui.language") == "en"
    assert manager.get_float("ai.temperature") == 0.6
    assert manager.get_int("kb.top_k") == 4
    assert manager.get_str("ai.model") == "grok-4.7"
    assert manager.get_str("ai.language") == "fr"
    assert manager.get_int("ai.max_retries") == 2
    assert manager.get_float("qa.match_threshold") == 0.78

    manager.set("ui.language", "fr")
    manager.update({"ai.model": "grok-4-fast", "copilot.auto_answer": False})

    reloaded = SettingsManager(path)
    assert reloaded.get_str("ui.language") == "fr"
    assert reloaded.get_str("ai.model") == "grok-4-fast"
    assert reloaded.get_bool("copilot.auto_answer") is False


def test_unknown_keys_are_preserved(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"custom.flag": true}', encoding="utf-8")
    manager = SettingsManager(path)
    assert manager.get_bool("custom.flag") is True
    manager.set("ui.language", "ar")
    assert manager.as_dict()["custom.flag"] is True


def test_corrupt_file_falls_back(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not valid json", encoding="utf-8")
    manager = SettingsManager(path)
    assert manager.get_str("ui.language") == "en"


def test_type_coercion_defaults(tmp_path):
    manager = SettingsManager(tmp_path / "settings.json")
    manager.set("ai.temperature", "not-a-number")
    assert manager.get_float("ai.temperature", 0.5) == 0.5


def test_api_keys_are_stored_per_provider(tmp_path, monkeypatch):
    for name in ("XAI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "AI_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    app = AppSettings(
        SettingsManager(tmp_path / "settings.json"),
        SecretStore(tmp_path / "secrets.json"),
    )
    assert app.provider == "xai"
    assert app.has_api_key is False
    assert app.ai_ready is False

    app.set_api_key("xai-key")
    assert app.has_api_key is True
    assert app.ai_ready is True

    app.set("ai.provider", "groq")
    assert app.provider == "groq"
    assert app.has_api_key is False
    assert app.ai_ready is False
    assert app.api_key_for("xai") == "xai-key"

    app.set_api_key("groq-key")
    assert app.api_key == "groq-key"
    assert app.api_key_source == "stored"

    app.set("ai.provider", "xai")
    assert app.api_key == "xai-key"


def test_keyless_provider_is_ready_without_a_key(tmp_path, monkeypatch):
    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
    app = AppSettings(
        SettingsManager(tmp_path / "settings.json"),
        SecretStore(tmp_path / "secrets.json"),
    )
    app.set("ai.provider", "ollama")
    assert app.provider_spec.id == "ollama"
    assert app.requires_api_key is False
    assert app.has_api_key is False
    assert app.ai_ready is True


def test_provider_key_falls_back_to_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-from-env")
    app = AppSettings(
        SettingsManager(tmp_path / "settings.json"),
        SecretStore(tmp_path / "secrets.json"),
    )
    app.set("ai.provider", "groq")
    assert app.api_key == "gsk-from-env"
    assert app.api_key_source == "environment"
    assert app.ai_ready is True
