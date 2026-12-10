import json

from core.security import SecretStore, mask_secret


def test_secret_roundtrip(tmp_path):
    store = SecretStore(tmp_path / "secrets.json")
    store.set_secret("xai_api_key", "sk-test-1234567890")
    assert store.get_secret("xai_api_key") == "sk-test-1234567890"
    assert store.has_secret("xai_api_key")

    # A fresh store must decrypt from disk.
    reopened = SecretStore(tmp_path / "secrets.json")
    assert reopened.get_secret("xai_api_key") == "sk-test-1234567890"

    reopened.delete_secret("xai_api_key")
    assert reopened.get_secret("xai_api_key") is None

    payload = json.loads((tmp_path / "secrets.json").read_text(encoding="utf-8"))
    assert "sk-test" not in json.dumps(payload)


def test_env_fallback(tmp_path, monkeypatch):
    store = SecretStore(tmp_path / "secrets.json")
    monkeypatch.setenv("XAI_API_KEY", "env-key")
    assert store.resolve("xai_api_key", "XAI_API_KEY") == "env-key"

    store.set_secret("xai_api_key", "stored-key")
    assert store.resolve("xai_api_key", "XAI_API_KEY") == "stored-key"


def test_mask_secret():
    assert mask_secret(None) == ""
    assert mask_secret("short") == "••••"
    assert mask_secret("sk-abcdefghijklmnop") == "sk-a…mnop"
