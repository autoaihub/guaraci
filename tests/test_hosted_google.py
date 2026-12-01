"""Login com Google no modo hospedado: pré-aprovados, pendentes, state e senha só de admin."""

from __future__ import annotations

import base64
import dataclasses
import importlib
import json
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from guaraci.api import main as api_main

PASSWORD = "senha-forte-123"
CLIENT_ID = "cliente-teste.apps.googleusercontent.com"
ORIGIN = "https://guaraci.exemplo.org"
_ENV = {
    "GUARACI_MODE": "hosted",
    "GUARACI_SECRET_KEY": "y" * 48,
    "GUARACI_COOKIE_SECURE": "false",
    "GUARACI_RATE_AUTH_PER_MINUTE": "100",
    "GUARACI_MIN_FREE_DISK_GB": "0",
    "GUARACI_JANITOR_SECONDS": "3600",
    "GUARACI_PUBLIC_ORIGIN": ORIGIN,
    "GUARACI_GOOGLE_CLIENT_ID": CLIENT_ID,
    "GUARACI_GOOGLE_CLIENT_SECRET": "segredo-teste",
    "GUARACI_PREAPPROVED_EMAILS": "Equipe@USP.br, outra@usp.br",
}


def _jwt(claims: dict) -> str:
    def part(data: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'RS256'})}.{part(claims)}.assinatura"


class FakeGoogle:
    """Faz o papel do endpoint de token: devolve o id_token do próximo login."""

    def __init__(self) -> None:
        self.identity: dict = {}
        self.calls: list = []
        self.nonce_override = None
        self.pending_nonce = ""

    def __call__(self, url: str, data: dict) -> dict:  # noqa: ARG002
        self.calls.append(data)
        claims = {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "exp": time.time() + 600,
            "email_verified": True,
            "nonce": self.nonce_override or self.pending_nonce,
            **self.identity,
        }
        return {"id_token": _jwt(claims)}


@pytest.fixture
def g(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    for key, value in _ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("GUARACI_OUTPUT_ROOT", str(tmp_path / "saidas"))
    monkeypatch.setenv("GUARACI_DB_PATH", str(tmp_path / "estado" / "guaraci.db"))
    module = importlib.reload(api_main)
    runtime = module.runtime
    fake = FakeGoogle()
    runtime.google._post = fake
    try:
        yield SimpleNamespace(module=module, runtime=runtime, fake=fake)
    finally:
        runtime.stop()
        runtime.db.close()
        for key in list(_ENV) + ["GUARACI_OUTPUT_ROOT", "GUARACI_DB_PATH"]:
            monkeypatch.delenv(key, raising=False)
        importlib.reload(api_main)


def _start(client: TestClient, g) -> dict:
    response = client.post("/auth/google/start", headers={"Origin": ORIGIN})
    assert response.status_code == 200, response.text
    url = urlparse(response.json()["url"])
    assert url.netloc == "accounts.google.com"
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert query["redirect_uri"] == ORIGIN + "/auth/google/callback"
    assert query["code_challenge_method"] == "S256"
    g.fake.pending_nonce = query["nonce"]
    return query


def _google_login(g, *, sub: str, email: str, name: str = "Pessoa Google", client=None):
    client = client or TestClient(g.module.app)
    query = _start(client, g)
    g.fake.identity = {"sub": sub, "email": email, "name": name}
    response = client.get(
        "/auth/google/callback",
        params={"state": query["state"], "code": "codigo"},
        follow_redirects=False,
    )
    return client, response, query


def test_me_announces_google(g) -> None:
    me = TestClient(g.module.app).get("/auth/me").json()
    assert me["auth"] == {"google": True, "open": False}
    assert me["contact"] is None


def test_preapproved_enters_directly(g) -> None:
    client, response, _ = _google_login(g, sub="111", email="equipe@usp.br", name="Equipe")
    assert response.status_code == 303 and response.headers["location"] == "/"
    me = client.get("/auth/me").json()
    assert me["authenticated"] is True
    assert me["user"]["email"] == "equipe@usp.br" and me["user"]["status"] == "approved"
    assert g.fake.calls[0]["code_verifier"]  # PKCE
    stats = g.runtime.tracker.recent(kind="login_ok")
    assert json.loads(stats[0]["meta"]) == {"method": "google"}


def test_unknown_person_waits_for_approval(g) -> None:
    client, response, _ = _google_login(g, sub="222", email="desconhecido@gmail.com")
    assert response.headers["location"] == "/?entrada=pending"
    assert client.get("/auth/me").json()["authenticated"] is False
    user = g.runtime.accounts.get_by_email("desconhecido@gmail.com")
    assert user.status == "pending"
    kinds = [event["kind"] for event in g.runtime.tracker.recent()]
    assert "signup" in kinds and "login_fail" in kinds

    g.runtime.accounts.set_status(user.id, "approved")
    client, response, _ = _google_login(g, sub="222", email="desconhecido@gmail.com")
    assert response.headers["location"] == "/"
    assert client.get("/auth/me").json()["user"]["id"] == user.id


def test_disabled_account_is_refused(g) -> None:
    _google_login(g, sub="333", email="outra@usp.br")
    user = g.runtime.accounts.get_by_email("outra@usp.br")
    g.runtime.accounts.set_status(user.id, "disabled")
    _, response, _ = _google_login(g, sub="333", email="outra@usp.br")
    assert response.headers["location"] == "/?entrada=denied"


def test_state_is_single_use_and_bound_to_browser(g) -> None:
    client, response, query = _google_login(g, sub="111", email="equipe@usp.br")
    assert response.headers["location"] == "/"
    replay = client.get(
        "/auth/google/callback", params={"state": query["state"], "code": "c"}, follow_redirects=False
    )
    assert replay.headers["location"] == "/?entrada=expired"

    # Outro navegador (sem o cookie de vínculo) não completa o fluxo alheio.
    victim = TestClient(g.module.app)
    attacker = TestClient(g.module.app)
    query = _start(attacker, g)
    g.fake.identity = {"sub": "999", "email": "atacante@gmail.com", "name": "X"}
    forged = victim.get(
        "/auth/google/callback", params={"state": query["state"], "code": "c"}, follow_redirects=False
    )
    assert forged.headers["location"] == "/?entrada=expired"
    assert victim.get("/auth/me").json()["authenticated"] is False


def test_wrong_nonce_and_unverified_email_are_refused(g) -> None:
    g.fake.nonce_override = "outro"
    _, response, _ = _google_login(g, sub="111", email="equipe@usp.br")
    assert response.headers["location"] == "/?entrada=failed"
    g.fake.nonce_override = None

    client = TestClient(g.module.app)
    query = _start(client, g)
    g.fake.identity = {"sub": "444", "email": "equipe@usp.br", "email_verified": False}
    response = client.get(
        "/auth/google/callback", params={"state": query["state"], "code": "c"}, follow_redirects=False
    )
    assert response.headers["location"] == "/?entrada=unverified"


def test_google_cancel_returns_with_notice(g) -> None:
    client = TestClient(g.module.app)
    query = _start(client, g)
    response = client.get(
        "/auth/google/callback",
        params={"state": query["state"], "error": "access_denied"},
        follow_redirects=False,
    )
    assert response.headers["location"] == "/?entrada=cancelled"


def test_email_bound_to_other_google_account(g) -> None:
    _google_login(g, sub="111", email="equipe@usp.br")
    _, response, _ = _google_login(g, sub="555", email="equipe@usp.br")
    assert response.headers["location"] == "/?entrada=mismatch"


def test_password_only_for_admin_and_signup_closed(g) -> None:
    accounts = g.runtime.accounts
    for email, role in (("admin@usp.br", "admin"), ("comum@usp.br", "user")):
        accounts.register(
            email=email, name="Pessoa", institution="", purpose="", password=PASSWORD,
            consent_version="2026-11", role=role, status="approved",
        )
    client = TestClient(g.module.app)
    ok = client.post("/auth/login", json={"email": "admin@usp.br", "password": PASSWORD})
    assert ok.status_code == 200
    common = TestClient(g.module.app).post(
        "/auth/login", json={"email": "comum@usp.br", "password": PASSWORD}
    )
    assert common.status_code == 403
    signup = TestClient(g.module.app).post(
        "/auth/signup",
        json={"name": "Z", "email": "z@x.org", "password": PASSWORD, "consent": True},
    )
    assert signup.status_code == 403


def test_google_account_has_no_usable_password(g) -> None:
    _google_login(g, sub="111", email="equipe@usp.br")
    response = TestClient(g.module.app).post(
        "/auth/login", json={"email": "equipe@usp.br", "password": "!google"}
    )
    assert response.status_code == 401


def test_start_rejects_foreign_origin(g) -> None:
    response = TestClient(g.module.app).post(
        "/auth/google/start", headers={"Origin": "https://malicioso.example"}
    )
    assert response.status_code == 403


def test_anonymous_visit_is_counted(g) -> None:
    client = TestClient(g.module.app)
    assert client.get("/").status_code == 200
    client.get("/")
    stats = g.runtime.tracker.stats(days=1)
    assert stats["visits"] == 2 and stats["visitors"] == 1


def test_admin_sees_login_count(g) -> None:
    _google_login(g, sub="111", email="equipe@usp.br")
    _google_login(g, sub="111", email="equipe@usp.br")
    user = g.runtime.accounts.get_by_email("equipe@usp.br")
    g.runtime.accounts.set_role(user.id, "admin")
    client, _, _ = _google_login(g, sub="111", email="equipe@usp.br")
    csrf = client.get("/auth/me").json()["csrf"]
    assert csrf
    users = client.get("/admin/users").json()
    assert next(item for item in users if item["email"] == "equipe@usp.br")["logins"] == 3


def test_local_mode_is_back() -> None:
    assert api_main.HOSTED is False


def test_open_signup_lets_any_verified_google_account_in(g, monkeypatch) -> None:
    opened = dataclasses.replace(g.runtime.settings, google_open_signup=True, contact="guaraci@exemplo.org")
    monkeypatch.setattr(g.runtime, "settings", opened)
    me = TestClient(g.module.app).get("/auth/me").json()
    assert me["auth"] == {"google": True, "open": True}
    assert me["contact"] == "guaraci@exemplo.org"

    client, response, _ = _google_login(g, sub="444", email="pesquisadora@gmail.com")
    assert response.headers["location"] == "/"
    assert client.get("/auth/me").json()["user"]["status"] == "approved"

    # Bloqueio pelo painel continua valendo com a entrada aberta.
    user = g.runtime.accounts.get_by_email("pesquisadora@gmail.com")
    g.runtime.accounts.set_status(user.id, "disabled")
    _, response, _ = _google_login(g, sub="444", email="pesquisadora@gmail.com")
    assert response.headers["location"] == "/?entrada=denied"
