"""Desafio do cadastro por senha: prova de trabalho, campo-armadilha e chave de desligar."""

from __future__ import annotations

import hashlib
import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from guaraci.api import main as api_main
from guaraci.hosted.captcha import MIN_SOLVE_SECONDS, CaptchaError, CaptchaService

PASSWORD = "senha-forte-123"
_ENV_KEYS = (
    "GUARACI_MODE", "GUARACI_SECRET_KEY", "GUARACI_OUTPUT_ROOT", "GUARACI_DB_PATH",
    "GUARACI_COOKIE_SECURE", "GUARACI_RATE_AUTH_PER_MINUTE", "GUARACI_MIN_FREE_DISK_GB",
    "GUARACI_JANITOR_SECONDS", "GUARACI_ORIGIN_PROBE_SECONDS", "GUARACI_CAPTCHA",
    "GUARACI_CAPTCHA_MAX_NUMBER", "GUARACI_RATE_SIGNUP_PER_HOUR",
)


class _Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


def _solve(ch: dict) -> int:
    for n in range(ch["max_number"]):
        if hashlib.sha256(f"{ch['salt']}{n}".encode()).hexdigest() == ch["challenge"]:
            return n
    raise AssertionError("sem solução")


def test_service_roundtrip_and_single_use() -> None:
    clock = _Clock()
    svc = CaptchaService("s" * 40, max_number=2000, clock=clock)
    ch = svc.issue()
    number = _solve(ch)
    clock.now += MIN_SOLVE_SECONDS + 1
    svc.verify(ch["token"], number)
    with pytest.raises(CaptchaError):
        svc.verify(ch["token"], number)  # uso único


def test_service_rejects_wrong_fast_expired_and_forged() -> None:
    clock = _Clock()
    svc = CaptchaService("s" * 40, max_number=2000, clock=clock)
    ch = svc.issue()
    number = _solve(ch)
    with pytest.raises(CaptchaError):
        svc.verify(ch["token"], number)  # rápido demais
    clock.now += MIN_SOLVE_SECONDS + 1
    with pytest.raises(CaptchaError):
        svc.verify(ch["token"], (number + 1) % 2000)  # número errado
    body, _, sig = ch["token"].partition(".")
    with pytest.raises(CaptchaError):
        svc.verify(body + "." + sig[::-1], number)  # assinatura trocada
    other = CaptchaService("outra-chave-" * 4, max_number=2000, clock=clock)
    with pytest.raises(CaptchaError):
        other.verify(ch["token"], number)  # emitido com outra chave
    for missing in (None, ""):
        with pytest.raises(CaptchaError):
            svc.verify(missing, number)
    with pytest.raises(CaptchaError):
        svc.verify(ch["token"], None)
    clock.now += 3600
    with pytest.raises(CaptchaError):
        svc.verify(ch["token"], number)  # vencido


@pytest.fixture
def hosted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    env = {
        "GUARACI_MODE": "hosted",
        "GUARACI_SECRET_KEY": "x" * 48,
        "GUARACI_OUTPUT_ROOT": str(tmp_path / "saidas"),
        "GUARACI_DB_PATH": str(tmp_path / "estado" / "guaraci.db"),
        "GUARACI_COOKIE_SECURE": "false",
        "GUARACI_RATE_AUTH_PER_MINUTE": "100",
        "GUARACI_RATE_SIGNUP_PER_HOUR": "100",
        "GUARACI_MIN_FREE_DISK_GB": "0",
        "GUARACI_JANITOR_SECONDS": "3600",
        "GUARACI_ORIGIN_PROBE_SECONDS": "0",
        "GUARACI_CAPTCHA_MAX_NUMBER": "3000",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    module = importlib.reload(api_main)
    runtime = module.runtime
    assert runtime is not None
    try:
        yield SimpleNamespace(module=module, runtime=runtime, monkeypatch=monkeypatch)
    finally:
        runtime.stop()
        runtime.db.close()
        for key in _ENV_KEYS:
            monkeypatch.delenv(key, raising=False)
        importlib.reload(api_main)


def _body(email: str = "ana@exemplo.org", **extra):  # noqa: ANN003
    return {"name": "Ana", "email": email, "password": PASSWORD, "consent": True, **extra}


def _solved_body(hosted, client, **extra):  # noqa: ANN001, ANN003
    ch = client.get("/auth/challenge").json()
    assert ch["enabled"] is True
    clock = hosted.runtime.captcha._clock  # tempo real: espera o mínimo avançando o relógio
    hosted.runtime.captcha._clock = lambda: clock() + MIN_SOLVE_SECONDS + 1
    return _body(captcha_token=ch["token"], captcha_number=_solve(ch), **extra)


def test_signup_without_proof_is_refused(hosted) -> None:
    client = TestClient(hosted.module.app)
    response = client.post("/auth/signup", json=_body())
    assert response.status_code == 400
    assert hosted.runtime.accounts.get_by_email("ana@exemplo.org") is None


def test_signup_with_proof_works_once(hosted) -> None:
    client = TestClient(hosted.module.app)
    body = _solved_body(hosted, client)
    assert client.post("/auth/signup", json=body).status_code == 202
    assert hosted.runtime.accounts.get_by_email("ana@exemplo.org") is not None
    replay = client.post("/auth/signup", json={**body, "email": "outra@exemplo.org"})
    assert replay.status_code == 400  # o mesmo desafio não vale duas vezes
    assert hosted.runtime.accounts.get_by_email("outra@exemplo.org") is None


def test_trap_field_creates_nothing_and_looks_like_success(hosted) -> None:
    client = TestClient(hosted.module.app)
    body = _solved_body(hosted, client, website="http://spam.example")
    response = client.post("/auth/signup", json=body)
    assert response.status_code == 202
    assert hosted.runtime.accounts.get_by_email("ana@exemplo.org") is None
    assert hosted.runtime.tracker.recent(kind="signup_blocked")


def test_challenge_is_public_and_not_cached(hosted) -> None:
    response = TestClient(hosted.module.app).get("/auth/challenge")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["max_number"] == 3000


def test_captcha_can_be_turned_off(hosted, monkeypatch) -> None:
    monkeypatch.setenv("GUARACI_CAPTCHA", "false")
    module = importlib.reload(api_main)
    try:
        client = TestClient(module.app)
        assert client.get("/auth/challenge").json() == {"enabled": False}
        assert client.post("/auth/signup", json=_body("livre@exemplo.org")).status_code == 202
    finally:
        module.runtime.stop()
        module.runtime.db.close()


def test_local_mode_has_no_challenge_route(monkeypatch) -> None:
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    module = importlib.reload(api_main)
    assert TestClient(module.app).get("/auth/challenge").status_code == 404
