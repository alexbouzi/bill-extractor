import pytest
from fastapi.testclient import TestClient

from app import pipeline
from tests.fakes import NRG, Fixed


@pytest.fixture
def client(monkeypatch, tmp_path):
    """The web app with a fake model and a throwaway database."""
    monkeypatch.setattr(pipeline, "get_provider", lambda model, retries=None, **kw: Fixed("fake", NRG))
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    for var in ("EXTRACTOR_ESCALATION_MODEL", "EXTRACTOR_FALLBACK_MODEL"):  # tests must not depend on a local .env
        monkeypatch.setenv(var, "")
    from app.main import app
    return TestClient(app)
