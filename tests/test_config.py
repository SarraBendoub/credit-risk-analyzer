from credit_risk.config import Settings


def test_default_values():
    settings = Settings(_env_file=None)
    assert settings.llm_model == "qwen2.5:7b"
    assert settings.ollama_url == "http://localhost:11434"


def test_environment_variable_overrides_default(monkeypatch):
    monkeypatch.setenv("CREDIT_RISK_LLM_MODEL", "aya:8b")
    settings = Settings(_env_file=None)
    assert settings.llm_model == "aya:8b"
