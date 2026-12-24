import pytest

from backend.app.main import _configured_cors_origins


def test_cors_defaults_to_local_frontend_origins(monkeypatch):
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    assert _configured_cors_origins() == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


def test_cors_reads_explicit_production_origins(monkeypatch):
    monkeypatch.setenv(
        "CORS_ORIGINS",
        " https://buildui.vercel.app/ , https://preview.buildui.app ",
    )

    assert _configured_cors_origins() == [
        "https://buildui.vercel.app",
        "https://preview.buildui.app",
    ]


@pytest.mark.parametrize("value", ["", " , ", "*", "https://app.example, *"])
def test_cors_rejects_empty_or_wildcard_origins(monkeypatch, value):
    monkeypatch.setenv("CORS_ORIGINS", value)

    with pytest.raises(ValueError, match="explicit frontend origins"):
        _configured_cors_origins()
