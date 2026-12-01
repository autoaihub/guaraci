"""Classifica a falha de uma coleta ou estimativa pelo lado em que ela aconteceu.

A pessoa que usa o Guaraci precisa saber se o problema foi da fonte (fora do ar,
lenta, respondendo com erro), do recorte que ela pediu ou do próprio Guaraci.
A exceção original quase sempre chega embrulhada por camadas da fonte, então a
classificação percorre a cadeia (``__cause__`` e ``__context__``) e usa a
primeira pista forte que encontrar.

Categorias:

``unreachable``  a origem não respondeu à conexão (tempo esgotado, recusa,
                 rede, DNS). Pode ser a fonte fora do ar ou bloqueio de rede
                 entre o servidor do Guaraci e ela.
``upstream``     a origem respondeu, mas com erro ou resposta quebrada.
``not_found``    a origem não tem o que foi pedido nesse recorte.
``invalid``      filtros ou parâmetros que não valem para a fonte.
``limit``        a coleta passou do teto de volume ou de tempo do servidor.
``no_files``     a coleta terminou sem nenhum arquivo baixado com sucesso.
``internal``     falha do próprio Guaraci.
"""

from __future__ import annotations

import errno
import ftplib
import http.client
import socket
from dataclasses import dataclass
from typing import Iterator, Optional

CATEGORIES = (
    "unreachable",
    "upstream",
    "not_found",
    "invalid",
    "limit",
    "no_files",
    "internal",
)

# Categorias da taxonomia dos clientes HTTP (``ApiClientError.category``).
_API_CATEGORY = {
    "connectivity": "unreachable",
    "network": "unreachable",
    "timeout": "unreachable",
    "not_found": "not_found",
    "configuration": "invalid",
    "auth": "upstream",
    "api_error": "upstream",
    "bad_response": "upstream",
    "http_error": "upstream",
    "incomplete": "upstream",
    "parse": "upstream",
    "response_format": "upstream",
    "upstream": "upstream",
    "upstream_api": "upstream",
    "upstream_error": "upstream",
}

_UNREACHABLE_ERRNOS = {
    errno.ETIMEDOUT,
    errno.ECONNREFUSED,
    errno.ENETUNREACH,
    errno.EHOSTUNREACH,
    errno.ENETDOWN,
    errno.EHOSTDOWN,
}

_RETRYABLE = {"unreachable", "upstream"}


@dataclass(frozen=True)
class ErrorInfo:
    category: str
    technical: str
    retryable: bool

    def to_dict(self) -> dict:
        return {"category": self.category, "technical": self.technical, "retryable": self.retryable}


def _chain(exc: BaseException, depth: int = 10) -> Iterator[BaseException]:
    seen = set()
    current: Optional[BaseException] = exc
    while current is not None and id(current) not in seen and len(seen) < depth:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def _category_of(exc: BaseException) -> Optional[str]:
    api_category = getattr(exc, "category", None)
    if isinstance(api_category, str) and api_category in _API_CATEGORY:
        return _API_CATEGORY[api_category]
    if isinstance(exc, (TimeoutError, socket.timeout, ConnectionRefusedError, socket.gaierror)):
        return "unreachable"
    try:
        import httpx

        if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.PoolTimeout)):
            return "unreachable"
        if isinstance(exc, httpx.HTTPStatusError):
            return "not_found" if exc.response.status_code == 404 else "upstream"
        if isinstance(exc, httpx.TransportError):
            return "upstream"
    except ImportError:  # pragma: no cover - httpx é dependência da API
        pass
    if isinstance(exc, ftplib.error_perm):
        return "not_found" if str(exc).startswith("550") else "upstream"
    if isinstance(exc, (ftplib.error_temp, ftplib.error_reply, ftplib.error_proto, EOFError)):
        return "upstream"
    if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, http.client.HTTPException)):
        return "upstream"
    if isinstance(exc, OSError) and exc.errno in _UNREACHABLE_ERRNOS:
        return "unreachable"
    text = str(exc).lower()
    if "timed out" in text or "timeout" in text:
        return "unreachable"
    return None


def classify(exc: BaseException) -> ErrorInfo:
    """Devolve a categoria e o texto técnico curto da falha."""
    technical = f"{type(exc).__name__}: {exc}".strip()[:500]
    if type(exc).__name__ == "JobLimitExceeded":
        return ErrorInfo("limit", technical, False)
    for item in _chain(exc):
        category = _category_of(item)
        if category is not None:
            return ErrorInfo(category, technical, category in _RETRYABLE)
    if isinstance(exc, (ValueError, KeyError)):
        return ErrorInfo("invalid", technical, False)
    return ErrorInfo("internal", technical, True)
