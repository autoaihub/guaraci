"""Disponibilidade das bases que dependem de FTP, testada pelo próprio servidor.

O verificador abre uma conexão TCP na porta 21 de cada servidor FTP usado pelo
catálogo, de tempos em tempos. Base cujo servidor não responde fica marcada
como indisponível: o catálogo mostra o aviso e as rotas de estimativa e de
coleta recusam o pedido antes de gastar a fila. Quando a porta volta a
responder, a base reabre sozinha, sem deploy.

Se todos os servidores FTP falham ao mesmo tempo, o problema provavelmente é a
rede do servidor do Guaraci (porta de saída fechada), e não as fontes; o
motivo ``network_blocked`` separa esse caso de ``source_down``.
"""

from __future__ import annotations

import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Dict, Optional

from loguru import logger

from guaraci.services.origins import FTP_PORT

Connector = Callable[[str, int, float], None]


def _tcp_connect(host: str, port: int, timeout: float) -> None:
    with socket.create_connection((host, port), timeout=timeout):
        pass


@dataclass
class HostState:
    ok: bool
    checked_at: float
    since: float
    error: Optional[str] = None


class SourceAvailability:
    def __init__(
        self,
        source_hosts: Dict[str, str],
        *,
        port: int = FTP_PORT,
        timeout: float = 6.0,
        connect: Connector = _tcp_connect,
    ) -> None:
        self.source_hosts = dict(source_hosts)
        self.port = port
        self.timeout = timeout
        self._connect = connect
        self._state: Dict[str, HostState] = {}
        self._lock = threading.Lock()

    @property
    def hosts(self) -> list:
        return sorted(set(self.source_hosts.values()))

    # -- estado -----------------------------------------------------------
    def set_state(self, host: str, ok: bool, error: Optional[str] = None) -> None:
        now = time.time()
        with self._lock:
            previous = self._state.get(host)
            since = previous.since if previous is not None and previous.ok == ok else now
            self._state[host] = HostState(ok=ok, checked_at=now, since=since, error=error)
        if previous is None or previous.ok != ok:
            if ok:
                logger.info(f"Origem {host}:{self.port} responde; bases reabertas.")
            else:
                logger.warning(f"Origem {host}:{self.port} sem resposta ({error}); bases bloqueadas.")

    def _probe_host(self, host: str) -> None:
        try:
            self._connect(host, self.port, self.timeout)
        except Exception as exc:  # noqa: BLE001 - qualquer falha de rede vale como fora do ar
            self.set_state(host, False, f"{type(exc).__name__}: {exc}"[:200])
        else:
            self.set_state(host, True)

    def probe_once(self) -> Dict[str, bool]:
        hosts = self.hosts
        if hosts:
            with ThreadPoolExecutor(max_workers=len(hosts)) as pool:
                list(pool.map(self._probe_host, hosts))
        with self._lock:
            return {host: self._state[host].ok for host in hosts if host in self._state}

    def _all_down(self) -> bool:
        with self._lock:
            states = [self._state.get(host) for host in self.hosts]
        return len(states) > 1 and all(state is not None and not state.ok for state in states)

    # -- consulta ---------------------------------------------------------
    def for_source(self, source: str) -> Optional[Dict[str, object]]:
        """Motivo da indisponibilidade, ou ``None`` se a base está liberada.

        Servidor ainda não testado conta como disponível: o bloqueio só vale
        depois de uma falha observada.
        """
        host = self.source_hosts.get((source or "").strip().lower())
        if host is None:
            return None
        with self._lock:
            state = self._state.get(host)
        if state is None or state.ok:
            return None
        return {
            "reason": "network_blocked" if self._all_down() else "source_down",
            "host": host,
            "port": self.port,
            "since": int(state.since),
        }

    def snapshot(self) -> Dict[str, Dict[str, object]]:
        with self._lock:
            return {
                host: {
                    "ok": state.ok,
                    "checked_at": int(state.checked_at),
                    "since": int(state.since),
                    "error": state.error,
                }
                for host, state in self._state.items()
            }


def unavailable_message(info: Dict[str, object]) -> str:
    host = info.get("host")
    if info.get("reason") == "network_blocked":
        return (
            f"Esta base está indisponível no momento: a rede do servidor do Guaraci ainda não "
            f"alcança o FTP de {host} (porta {info.get('port', FTP_PORT)}). A liberação já foi "
            "pedida, e a base volta sozinha quando a porta abrir."
        )
    return (
        f"Esta base está indisponível no momento: o servidor FTP {host} não está respondendo. "
        "O Guaraci testa de novo a cada poucos minutos, e a base volta sozinha."
    )
