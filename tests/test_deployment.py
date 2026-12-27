import pytest
from app.config import validate_runtime_config


def test_production_rejects_placeholder_secrets(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET_KEY", "change-me-" + "x" * 40)
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        validate_runtime_config()


def test_production_requires_integration_urls(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET_KEY", "a" * 40)
    monkeypatch.setenv("N8N_SHARED_SECRET", "b" * 40)
    monkeypatch.setenv("OLLAMA_BASE_URL", "")
    with pytest.raises(RuntimeError, match="OLLAMA_BASE_URL"):
        validate_runtime_config()


def test_ollama_uses_deployment_configuration(monkeypatch):
    from app.agent.ollama_client import OllamaClient

    monkeypatch.setenv("OLLAMA_BASE_URL", "http://model-service:11434/")
    monkeypatch.setenv("OLLAMA_MODEL", "test-model")
    client = OllamaClient()
    assert client.base_url == "http://model-service:11434"
    assert client.model == "test-model"
