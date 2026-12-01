"""Login com Google (OpenID Connect, fluxo de código com PKCE).

O Google confere a senha e o segundo fator; o Guaraci só recebe a identidade
(``sub``, e-mail verificado e nome). O ``id_token`` chega direto do endpoint de
token do Google, por TLS e com o segredo do cliente, e por isso dispensa a
conferência da assinatura (OpenID Connect Core, 3.1.3.7, item 6). Emissor,
audiência, validade e ``nonce`` são conferidos assim mesmo.

O ``state`` é de uso único, vale dez minutos e fica preso ao navegador que
começou o fluxo por um cookie próprio: sem ele, uma página de fora poderia
completar o login da vítima na conta de outra pessoa.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import urlencode

from guaraci.hosted.db import Database

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = {"accounts.google.com", "https://accounts.google.com"}
STATE_TTL_SECONDS = 600
CLOCK_SKEW_SECONDS = 120

HttpPost = Callable[[str, Dict[str, str]], Dict[str, Any]]


class GoogleError(Exception):
    """Falha no fluxo. ``code`` vira o motivo mostrado na tela de entrada."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class GoogleIdentity:
    sub: str
    email: str
    name: str


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _jwt_claims(token: str) -> Dict[str, Any]:
    try:
        payload = token.split(".")[1]
        padded = payload + "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (IndexError, ValueError) as exc:
        raise GoogleError("failed", "id_token ilegível") from exc
    if not isinstance(claims, dict):
        raise GoogleError("failed", "id_token ilegível")
    return claims


def _httpx_post(url: str, data: Dict[str, str]) -> Dict[str, Any]:
    import httpx

    response = httpx.post(url, data=data, timeout=10.0)
    if response.status_code != 200:
        raise GoogleError("failed", f"Google recusou a troca do código (HTTP {response.status_code})")
    return response.json()


class GoogleAuth:
    def __init__(
        self,
        db: Database,
        *,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        http_post: Optional[HttpPost] = None,
    ):
        self.db = db
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self._post = http_post or _httpx_post

    def start(self) -> Tuple[str, str]:
        """Devolve a URL do Google e o vínculo que vai no cookie do navegador."""
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(24)
        verifier = secrets.token_urlsafe(64)
        binder = secrets.token_urlsafe(32)
        self.db.execute(
            """INSERT INTO oauth_states (state_hash, binder_hash, nonce, verifier, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (_sha(state), _sha(binder), nonce, verifier, time.time()),
        )
        query = urlencode(
            {
                "client_id": self.client_id,
                "redirect_uri": self.redirect_uri,
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
                "nonce": nonce,
                "code_challenge": _b64url(hashlib.sha256(verifier.encode("ascii")).digest()),
                "code_challenge_method": "S256",
                "prompt": "select_account",
            }
        )
        return f"{AUTH_URL}?{query}", binder

    def _take_state(self, state: str, binder: Optional[str]) -> Tuple[str, str]:
        state_hash = _sha(state or "")
        row = self.db.one("SELECT * FROM oauth_states WHERE state_hash = ?", (state_hash,))
        if row is None:
            raise GoogleError("expired", "state desconhecido ou já usado")
        # Uso único: só quem apagar a linha segue adiante.
        if self.db.execute("DELETE FROM oauth_states WHERE state_hash = ?", (state_hash,)).rowcount != 1:
            raise GoogleError("expired", "state já usado")
        if time.time() - float(row["created_at"]) > STATE_TTL_SECONDS:
            raise GoogleError("expired", "state vencido")
        if not binder or not hmac.compare_digest(_sha(binder), row["binder_hash"]):
            raise GoogleError("expired", "state de outro navegador")
        return row["nonce"], row["verifier"]

    def finish(self, *, state: str, code: str, binder: Optional[str]) -> GoogleIdentity:
        nonce, verifier = self._take_state(state, binder)
        if not code:
            raise GoogleError("failed", "callback sem código")
        tokens = self._post(
            TOKEN_URL,
            {
                "code": code,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "redirect_uri": self.redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            },
        )
        id_token = tokens.get("id_token") if isinstance(tokens, dict) else None
        if not isinstance(id_token, str):
            raise GoogleError("failed", "resposta do Google sem id_token")
        claims = _jwt_claims(id_token)
        now = time.time()
        if claims.get("iss") not in ISSUERS:
            raise GoogleError("failed", "emissor inesperado")
        audience = claims.get("aud")
        audiences = audience if isinstance(audience, list) else [audience]
        if self.client_id not in audiences:
            raise GoogleError("failed", "audiência inesperada")
        if float(claims.get("exp") or 0) + CLOCK_SKEW_SECONDS < now:
            raise GoogleError("failed", "id_token vencido")
        if not hmac.compare_digest(str(claims.get("nonce") or ""), nonce):
            raise GoogleError("failed", "nonce não confere")
        email = str(claims.get("email") or "").strip().lower()
        if not email or claims.get("email_verified") not in (True, "true"):
            raise GoogleError("unverified", "e-mail não verificado pelo Google")
        sub = str(claims.get("sub") or "")
        if not sub:
            raise GoogleError("failed", "id_token sem sub")
        name = str(claims.get("name") or "").strip() or email.split("@", 1)[0]
        return GoogleIdentity(sub=sub, email=email, name=name[:120])

    def purge(self) -> None:
        self.db.execute(
            "DELETE FROM oauth_states WHERE created_at < ?", (time.time() - STATE_TTL_SECONDS,)
        )
