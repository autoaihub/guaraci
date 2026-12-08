"""Saúde das origens HTTP, medida pelo próprio servidor.

De tempos em tempos o verificador faz uma chamada leve (HEAD, ou GET de um byte
quando o servidor recusa HEAD) numa URL canônica de cada host usado pelo
catálogo, uma por vez e com pausa entre elas, para não pesar na máquina nem
parecer varredura para o WAF da origem. O resultado de cada host entra num
histórico curto, em memória, e classifica a origem:

``ok``
    respondeu dentro do normal do próprio host.
``lenta``
    respondeu, mas com tempo acima do critério de lentidão (abaixo).
``fora``
    estourou o tempo, não conectou ou devolveu 5xx.
``bloqueada``
    devolveu 401, 403 ou 429, ou o desafio de um WAF (cabeçalho
    ``cf-mitigated``, ``x-amzn-waf-action`` e afins).

Critério de lentidão: o tempo da sonda passa de 3 vezes a mediana das últimas
sondas ``ok`` do mesmo host e fica pelo menos 1,5 s acima dela (com no mínimo 4
amostras de base), ou passa de 10 s em qualquer caso. Host sem base ainda não
é lento por comparação.

Diferente do FTP (``availability.py``), aqui o resultado só avisa: a coleta não
é bloqueada, porque um HEAD lento ou recusado não prova que o download falhe.
"""

from __future__ import annotations

import statistics
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Deque, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlsplit

from loguru import logger

OK = "ok"
SLOW = "lenta"
DOWN = "fora"
BLOCKED = "bloqueada"
STATUSES = (OK, SLOW, DOWN, BLOCKED)

HISTORY_SIZE = 12
MIN_BASELINE = 4
SLOW_FACTOR = 3.0
SLOW_MARGIN_SECONDS = 1.5
SLOW_ABSOLUTE_SECONDS = 10.0

# Cabeçalhos que só aparecem quando um WAF ou CDN respondeu com desafio.
_WAF_HEADERS = ("cf-mitigated", "x-amzn-waf-action", "x-sucuri-block", "x-iinfo")

# (código HTTP ou None se não houve resposta, cabeçalhos em minúsculas, erro)
ProbeResult = Tuple[Optional[int], Mapping[str, str], Optional[str]]
Fetcher = Callable[[str, float], ProbeResult]


def _httpx_fetch(url: str, timeout: float) -> ProbeResult:
    import httpx

    headers = {"User-Agent": "guaraci-origin-probe/1.0 (+saude das origens)"}
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
            response = client.head(url)
            if response.status_code in (400, 405, 501):
                # Servidor que não aceita HEAD: GET de um byte, sem ler o corpo.
                with client.stream("GET", url, headers={"Range": "bytes=0-0"}) as streamed:
                    return streamed.status_code, {k.lower(): v for k, v in streamed.headers.items()}, None
            return response.status_code, {k.lower(): v for k, v in response.headers.items()}, None
    except httpx.TimeoutException as exc:
        return None, {}, f"{type(exc).__name__}: tempo esgotado"
    except Exception as exc:  # noqa: BLE001 - qualquer falha de rede conta como origem fora
        return None, {}, f"{type(exc).__name__}: {exc}"[:200]


@dataclass(frozen=True)
class Sample:
    at: float
    status: str
    http: Optional[int]
    seconds: Optional[float]
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, object]:
        return {
            "at": int(self.at),
            "status": self.status,
            "http": self.http,
            "ms": None if self.seconds is None else int(round(self.seconds * 1000)),
            "error": self.error,
        }


def classify(
    http: Optional[int],
    headers: Mapping[str, str],
    seconds: float,
    baseline: List[float],
) -> str:
    """Classifica uma sonda; ``baseline`` são os tempos recentes ``ok`` do host."""
    if http is None:
        return DOWN
    if any(name in headers for name in _WAF_HEADERS) and http in (202, 401, 403, 429, 503):
        return BLOCKED
    if http in (401, 403, 429):
        return BLOCKED
    if http >= 500:
        return DOWN
    if seconds > SLOW_ABSOLUTE_SECONDS:
        return SLOW
    if len(baseline) >= MIN_BASELINE:
        median = statistics.median(baseline)
        if seconds > SLOW_FACTOR * median and seconds - median >= SLOW_MARGIN_SECONDS:
            return SLOW
    return OK


class OriginHealth:
    def __init__(
        self,
        source_urls: Mapping[str, str],
        *,
        timeout: float = 8.0,
        spacing: float = 2.0,
        fetch: Fetcher = _httpx_fetch,
        clock: Callable[[], float] = time.time,
        timer: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.source_urls = dict(source_urls)
        self.timeout = timeout
        self.spacing = spacing
        self._fetch = fetch
        self._clock = clock
        self._timer = timer
        self._sleep = sleep
        self.host_of: Dict[str, str] = {
            source: urlsplit(url).netloc.lower() for source, url in self.source_urls.items()
        }
        # Uma URL por host: a primeira em ordem alfabética de fonte, para ser estável.
        self.url_of_host: Dict[str, str] = {}
        for source in sorted(self.source_urls):
            self.url_of_host.setdefault(self.host_of[source], self.source_urls[source])
        self._history: Dict[str, Deque[Sample]] = {}
        self._since: Dict[str, Tuple[str, float]] = {}
        self._lock = threading.Lock()

    @property
    def hosts(self) -> List[str]:
        return sorted(self.url_of_host)

    # -- sonda ------------------------------------------------------------
    def probe_host(self, host: str) -> Sample:
        url = self.url_of_host[host]
        started = self._timer()
        http, headers, error = self._fetch(url, self.timeout)
        seconds = self._timer() - started
        with self._lock:
            baseline = [
                s.seconds for s in self._history.get(host, ()) if s.status == OK and s.seconds is not None
            ]
        status = classify(http, headers, seconds, baseline)
        sample = Sample(
            at=self._clock(),
            status=status,
            http=http,
            seconds=None if http is None else seconds,
            error=error,
        )
        with self._lock:
            self._history.setdefault(host, deque(maxlen=HISTORY_SIZE)).append(sample)
            previous = self._since.get(host)
            if previous is None or previous[0] != status:
                self._since[host] = (status, sample.at)
        if previous is not None and previous[0] != status:
            logger.warning(f"Origem {host}: {previous[0]} -> {status} (HTTP {http}, {seconds:.1f}s).")
        return sample

    def probe_once(self) -> Dict[str, str]:
        """Sonda cada host em sequência, com pausa entre eles."""
        result: Dict[str, str] = {}
        for index, host in enumerate(self.hosts):
            if index and self.spacing > 0:
                self._sleep(self.spacing)
            result[host] = self.probe_host(host).status
        return result

    # -- consulta ---------------------------------------------------------
    def for_source(self, source: str) -> Optional[Dict[str, object]]:
        """Estado da origem da fonte, ou ``None`` se ainda não foi sondada."""
        host = self.host_of.get((source or "").strip().lower())
        if host is None:
            return None
        with self._lock:
            history = self._history.get(host)
            since = self._since.get(host)
            last = history[-1] if history else None
        if last is None:
            return None
        return {
            "status": last.status,
            "host": host,
            "checked_at": int(last.at),
            "since": int(since[1]) if since else int(last.at),
            "ms": None if last.seconds is None else int(round(last.seconds * 1000)),
        }

    def snapshot(self) -> Dict[str, Dict[str, object]]:
        out: Dict[str, Dict[str, object]] = {}
        with self._lock:
            hosts = {host: list(samples) for host, samples in self._history.items()}
            since = dict(self._since)
        for host, samples in hosts.items():
            if not samples:
                continue
            ok_times = [s.seconds for s in samples if s.status == OK and s.seconds is not None]
            last = samples[-1]
            out[host] = {
                "status": last.status,
                "since": int(since[host][1]) if host in since else int(last.at),
                "checked_at": int(last.at),
                "url": self.url_of_host.get(host),
                "median_ms": int(round(statistics.median(ok_times) * 1000)) if ok_times else None,
                "sources": sorted(s for s, h in self.host_of.items() if h == host),
                "history": [s.to_dict() for s in samples],
            }
        return out
