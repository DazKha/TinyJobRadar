import pytest


@pytest.fixture(autouse=True)
def disable_configured_provider_credentials(monkeypatch):
    """Keep the suite provider-free even when a developer has real keys in .env."""
    import app

    monkeypatch.setattr(app, "KEY", "")
    monkeypatch.setattr(app, "JEV_KEY", "")
    monkeypatch.setattr(app, "DEEPSEEK_KEY", "")
