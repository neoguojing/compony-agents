from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from compony_agents import api


@pytest.fixture(autouse=True)
def _upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RESUME_FILE_DIR", str(tmp_path))
    settings = api.Settings(_env_file=None, agui_api_key="")
    monkeypatch.setattr(api, "get_settings", lambda: settings)


def test_upload_file_stores_in_business_directory(tmp_path: Path) -> None:
    content = b"%PDF-1.7\nresume bytes"
    client = TestClient(api.app)

    response = client.post(
        "/files",
        files={"file": ("cv.pdf", content, "application/pdf")},
        data={"business": "resume"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["business"] == "resume"
    assert payload["file_name"] == "cv.pdf"
    assert payload["size_bytes"] == len(content)
    assert payload["content_type"] == "application/pdf"
    assert payload["stored_file_name"].startswith("cv-")
    assert payload["stored_file_name"].endswith(".pdf")
    stored = Path(payload["file_path"])
    assert stored.parent == tmp_path.resolve()
    assert stored.name == payload["stored_file_name"]
    assert stored.read_bytes() == content
    assert list(tmp_path.glob("*.part")) == []


def test_upload_file_defaults_to_resume_and_never_overwrites(tmp_path: Path) -> None:
    client = TestClient(api.app)

    first = client.post("/files", files={"file": ("cv.pdf", b"first", "application/pdf")})
    second = client.post("/files", files={"file": ("cv.pdf", b"second", "application/pdf")})

    assert first.status_code == second.status_code == 200
    assert first.json()["business"] == "resume"
    assert first.json()["stored_file_name"] != second.json()["stored_file_name"]
    assert Path(first.json()["file_path"]).read_bytes() == b"first"
    assert Path(second.json()["file_path"]).read_bytes() == b"second"


def test_upload_sanitizes_path_traversal_filename(tmp_path: Path) -> None:
    client = TestClient(api.app)

    response = client.post(
        "/files",
        files={"file": ("../../evil name?.pdf", b"%PDF-1.7", "application/pdf")},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["file_name"] == "evil_name_.pdf"
    stored = Path(payload["file_path"])
    assert stored.parent == tmp_path.resolve()
    assert stored.is_file()
    assert not (tmp_path.parent / "evil_name_.pdf").exists()


def test_upload_rejects_unknown_business(tmp_path: Path) -> None:
    client = TestClient(api.app)

    response = client.post(
        "/files",
        files={"file": ("cv.pdf", b"%PDF-1.7", "application/pdf")},
        data={"business": "ghost"},
    )

    assert response.status_code == 404
    assert "Unknown business" in response.json()["detail"]
    assert list(tmp_path.iterdir()) == []


def test_upload_uses_default_file_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RESUME_FILE_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        api,
        "get_settings",
        lambda: api.Settings(_env_file=None, agui_api_key=""),
    )
    client = TestClient(api.app)

    response = client.post(
        "/files",
        files={"file": ("cv.pdf", b"%PDF-1.7", "application/pdf")},
    )

    assert response.status_code == 200
    stored = Path(response.json()["file_path"])
    assert stored.parent == (tmp_path / "data" / "resumes").resolve()
    assert stored.read_bytes() == b"%PDF-1.7"


def test_upload_returns_503_when_file_directory_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("file", encoding="utf-8")
    monkeypatch.setenv("RESUME_FILE_DIR", str(blocker))
    monkeypatch.setattr(
        api,
        "get_settings",
        lambda: api.Settings(_env_file=None, agui_api_key=""),
    )
    client = TestClient(api.app)

    response = client.post(
        "/files",
        files={"file": ("cv.pdf", b"%PDF-1.7", "application/pdf")},
    )

    assert response.status_code == 503
    assert "Upload directory is unavailable" in response.json()["detail"]


def test_upload_rejects_empty_file(tmp_path: Path) -> None:
    client = TestClient(api.app)

    response = client.post(
        "/files",
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )

    assert response.status_code == 400
    assert "empty" in response.json()["detail"]
    assert list(tmp_path.iterdir()) == []


def test_upload_rejects_oversized_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "MAX_UPLOAD_BYTES", 4)
    client = TestClient(api.app)

    response = client.post(
        "/files",
        files={"file": ("big.pdf", b"12345", "application/pdf")},
    )

    assert response.status_code == 413
    assert "maximum size" in response.json()["detail"]
    assert list(tmp_path.iterdir()) == []


def test_upload_requires_bearer_when_api_key_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api.get_settings(), "agui_api_key", "secret")
    client = TestClient(api.app)

    assert (
        client.post(
            "/files", files={"file": ("cv.pdf", b"%PDF-1.7", "application/pdf")}
        ).status_code
        == 401
    )
    response = client.post(
        "/files",
        files={"file": ("cv.pdf", b"%PDF-1.7", "application/pdf")},
        headers={"Authorization": "Bearer secret"},
    )
    assert response.status_code == 200
