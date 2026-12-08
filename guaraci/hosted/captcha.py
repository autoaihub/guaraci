"""Desafio próprio para o cadastro por senha: prova de trabalho no estilo ALTCHA.

Sem serviço externo, sem conta de terceiro e sem estado em disco. O servidor
sorteia um número ``n`` em ``[0, max_number)``, guarda só ``sha256(sal + n)``
(o ``desafio``) e assina o conjunto com HMAC. O navegador procura o ``n`` por
força bruta e devolve o token com a resposta; o servidor confere a assinatura,
o prazo, o tempo mínimo desde a emissão, o hash e o uso único (a memória do
processo basta: o serviço roda com um worker só).

O custo médio para o navegador é ``max_number / 2`` hashes, e para quem cadastra
em massa multiplica por cada conta. O campo-armadilha (``website``, escondido
na tela) pega quem preenche todos os campos de um formulário por script.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from typing import Any, Dict, Optional

# Uma pessoa leva alguns segundos para preencher o formulário; resposta mais
# rápida que isto, contada da emissão do desafio, é script.
MIN_SOLVE_SECONDS = 2.0
TOKEN_TTL_SECONDS = 15 * 60


class CaptchaError(Exception):
    """Desafio ausente, vencido, repetido ou resolvido errado."""


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class CaptchaService:
    def __init__(self, secret_key: str, *, max_number: int = 20_000, clock=time.time) -> None:
        # Chave derivada: o segredo da sessão nunca assina outra coisa.
        self._key = hashlib.sha256(b"guaraci-captcha|" + secret_key.encode("utf-8")).digest()
        self.max_number = max(1_000, int(max_number))
        self._clock = clock
        self._used: Dict[str, float] = {}
        self._lock = threading.Lock()

    def _sign(self, body: str) -> str:
        return _b64(hmac.new(self._key, body.encode("ascii"), hashlib.sha256).digest())

    def issue(self) -> Dict[str, Any]:
        salt = secrets.token_hex(12)
        number = secrets.randbelow(self.max_number)
        challenge = hashlib.sha256(f"{salt}{number}".encode("ascii")).hexdigest()
        now = self._clock()
        body = _b64(
            json.dumps(
                {"s": salt, "c": challenge, "i": round(now, 3), "x": round(now + TOKEN_TTL_SECONDS, 3)},
                separators=(",", ":"),
            ).encode("ascii")
        )
        return {
            "enabled": True,
            "algorithm": "SHA-256",
            "salt": salt,
            "challenge": challenge,
            "max_number": self.max_number,
            "token": f"{body}.{self._sign(body)}",
        }

    def verify(self, token: Optional[str], number: Optional[int]) -> None:
        """Levanta :class:`CaptchaError` se a prova não vale; consome o desafio."""
        if not token or number is None or "." not in token:
            raise CaptchaError("Confirme que você não é um robô e tente de novo.")
        body, _, signature = token.partition(".")
        if not hmac.compare_digest(signature, self._sign(body)):
            raise CaptchaError("Verificação inválida. Recarregue a página e tente de novo.")
        try:
            data = json.loads(_unb64(body))
            salt, challenge = str(data["s"]), str(data["c"])
            issued, expires = float(data["i"]), float(data["x"])
        except (ValueError, KeyError, TypeError) as exc:
            raise CaptchaError("Verificação inválida. Recarregue a página e tente de novo.") from exc
        now = self._clock()
        if now > expires:
            raise CaptchaError("A verificação venceu. Recarregue a página e tente de novo.")
        if now - issued < MIN_SOLVE_SECONDS:
            raise CaptchaError("Resposta rápida demais. Aguarde um instante e tente de novo.")
        if not 0 <= int(number) < self.max_number:
            raise CaptchaError("Verificação inválida. Recarregue a página e tente de novo.")
        digest = hashlib.sha256(f"{salt}{int(number)}".encode("ascii")).hexdigest()
        if not hmac.compare_digest(digest, challenge):
            raise CaptchaError("Verificação incorreta. Tente de novo.")
        with self._lock:
            self._purge(now)
            if challenge in self._used:
                raise CaptchaError("Verificação já usada. Recarregue a página e tente de novo.")
            self._used[challenge] = expires

    def _purge(self, now: float) -> None:
        for key in [k for k, exp in self._used.items() if exp < now]:
            self._used.pop(key, None)
