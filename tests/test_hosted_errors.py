"""Falhas classificadas pelo lado em que aconteceram e gravadas no banco do modo hospedado."""

from __future__ import annotations

import ftplib
import socket

import pytest

from guaraci.core.results import JobResult
from guaraci.services.error_kinds import classify
from tests.test_hosted_api import _FakeDownloads, _login, _user, _wait, hosted  # noqa: F401


class _ApiError(Exception):
    def __init__(self, category: str) -> None:
        super().__init__(f"api {category}")
        self.category = category


def _wrapped(inner: BaseException) -> RuntimeError:
    try:
        try:
            raise inner
        except BaseException as exc:
            raise RuntimeError("falha ao listar a fonte") from exc
    except RuntimeError as outer:
        return outer


@pytest.mark.parametrize(
    ("exc", "category", "retryable"),
    [
        (TimeoutError("timed out"), "unreachable", True),
        (socket.gaierror("dns"), "unreachable", True),
        (ConnectionRefusedError(), "unreachable", True),
        (ftplib.error_perm("550 No such file"), "not_found", False),
        (ftplib.error_temp("421 Too many users"), "upstream", True),
        (_ApiError("timeout"), "unreachable", True),
        (_ApiError("bad_response"), "upstream", True),
        (_wrapped(socket.timeout("timed out")), "unreachable", True),
        (ValueError("ano inválido"), "invalid", False),
        (RuntimeError("bug"), "internal", True),
    ],
)
def test_classify_finds_the_side_of_the_failure(exc, category, retryable) -> None:
    info = classify(exc)
    assert info.category == category
    assert info.retryable is retryable
    assert type(exc).__name__ in info.technical


def _admin(hosted):
    _user(hosted.runtime, "adm@exemplo.org", role="admin")
    return _login(hosted.module, "adm@exemplo.org")


def test_discovery_failure_names_the_side_and_is_recorded(hosted, monkeypatch) -> None:
    _user(hosted.runtime, "ana@exemplo.org")
    client, csrf = _login(hosted.module, "ana@exemplo.org")

    def boom(source, **params):  # noqa: ANN001, ANN003
        raise _wrapped(TimeoutError("timed out"))

    monkeypatch.setattr(hosted.module.download_service, "discover", boom)
    response = client.post(
        "/sources/ciha/discovery", json={"params": {"years": [2024]}}, headers={"X-CSRF-Token": csrf}
    )
    assert response.status_code == 504
    body = response.json()
    assert body["category"] == "unreachable"
    assert isinstance(body["error_id"], int)
    assert "RuntimeError" in body["technical"]

    admin, _ = _admin(hosted)
    data = admin.get("/admin/errors").json()
    item = data["items"][0]
    assert item["id"] == body["error_id"]
    assert item["origin"] == "discovery" and item["source"] == "ciha"
    assert item["email"] == "ana@exemplo.org"
    assert item["params"] == {"years": [2024]}
    assert "TimeoutError" in item["traceback"]
    assert data["summary"][0]["category"] == "unreachable"
    assert admin.get("/admin/stats").json()["errors"] == 1
    assert admin.get("/admin/errors?category=upstream").json()["items"] == []
    assert admin.get("/admin/errors?category=xyz").status_code == 400


def test_unexpected_route_failure_is_recorded(hosted, monkeypatch) -> None:
    _user(hosted.runtime, "bia@exemplo.org")
    client, _ = _login(hosted.module, "bia@exemplo.org")

    def boom(**kwargs):  # noqa: ANN003
        raise KeyError("campo")

    monkeypatch.setattr(hosted.module.download_service, "list_sources", boom)
    response = client.get("/sources")
    assert response.status_code == 500
    body = response.json()
    assert body["category"] == "internal"
    assert f"registro {body['error_id']}" in body["detail"]
    assert "traceback" not in response.text.lower()

    admin, _ = _admin(hosted)
    item = admin.get("/admin/errors").json()["items"][0]
    assert item["origin"] == "route" and item["path"] == "/sources"
    assert item["exc_type"] == "KeyError"


class _UnreachableDownloads(_FakeDownloads):
    def run(self, source: str, progress_callback=None, **kwargs) -> JobResult:  # noqa: ANN001, ANN003, ARG002
        raise ConnectionRefusedError("conexão recusada")


def test_job_failure_has_category_and_is_recorded(hosted) -> None:
    hosted.module.job_service._download_service = _UnreachableDownloads()
    _user(hosted.runtime, "caio@exemplo.org")
    client, csrf = _login(hosted.module, "caio@exemplo.org")
    created = client.post(
        "/jobs", json={"source": "snis", "params": {}}, headers={"X-CSRF-Token": csrf}
    )
    assert created.status_code == 202
    job_id = created.json()["job_id"]
    _wait(hosted.module, job_id)

    job = client.get(f"/jobs/{job_id}").json()
    assert job["status"] == "failed"
    assert job["error_category"] == "unreachable"

    admin, _ = _admin(hosted)
    item = admin.get("/admin/errors").json()["items"][0]
    assert item["origin"] == "job" and item["job_id"] == job_id
    assert item["source"] == "snis" and item["email"] == "caio@exemplo.org"
    assert item["exc_type"] == "ConnectionRefusedError"
