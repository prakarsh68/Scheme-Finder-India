import pytest


@pytest.fixture(autouse=True)
def drafts_hidden(monkeypatch):
    """Tests expect the default (drafts hidden), whatever SHOW_DRAFTS says in .env.
    A test that needs another value sets it itself."""
    monkeypatch.setenv("SHOW_DRAFTS", "0")
