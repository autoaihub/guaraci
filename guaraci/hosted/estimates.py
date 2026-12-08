"""Estimativa pré-calculada de cada fonte do catálogo.

Uma tarefa de fundo roda a estimativa (discovery) de cada fonte com os
parâmetros padrão do formulário, uma por vez e com pausa entre elas, só dentro
de uma janela de horas do servidor (de madrugada, por padrão) e só quando não
há coleta rodando. O resultado, com a data, fica num JSON ao lado do banco; o
catálogo mostra "cerca de X arquivos e Y MB, estimado em DD/MM" sem o usuário
esperar o botão "Estimar volume".

Ficam de fora as fontes sem discovery, as indisponíveis (FTP bloqueado) e as
que têm parâmetro obrigatório sem valor padrão. O arquivo é descartável: se
sumir, a tarefa refaz.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from loguru import logger

RETRY_AFTER_ERROR_SECONDS = 24 * 3600
_IGNORED_REQUIRED = {"output_dir"}


def parse_window(text: str) -> Optional[Tuple[int, int]]:
    """``"2-6"`` vira ``(2, 6)`` (fim exclusivo); vazio ou ``0-24`` vira ``None`` (dia todo)."""
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        start_text, end_text = raw.split("-", 1)
        start, end = int(start_text), int(end_text)
    except ValueError as exc:
        raise ValueError(f"Janela inválida: {text!r} (use horas como 2-6).") from exc
    if not (0 <= start <= 24 and 0 <= end <= 24):
        raise ValueError(f"Janela inválida: {text!r} (horas de 0 a 24).")
    if start == 0 and end == 24:
        return None
    return start, end


def in_window(hour: int, window: Optional[Tuple[int, int]]) -> bool:
    if window is None:
        return True
    start, end = window
    if start <= end:
        return start <= hour < end
    return hour >= start or hour < end  # janela que cruza a meia-noite


class EstimateStore:
    """Estimativas por fonte, em memória e num JSON gravado de forma atômica."""

    def __init__(self, path: Optional[Path], *, clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path) if path else None
        self._clock = clock
        self._lock = threading.Lock()
        self._items: Dict[str, Dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._items = {str(k): v for k, v in data.items() if isinstance(v, dict)}
        except (OSError, ValueError) as exc:
            logger.warning(f"Estimativas ilegíveis em {self.path}: {exc}; recomeçando.")

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(self._items, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            logger.warning(f"Não consegui gravar as estimativas: {exc}")

    def put(self, source: str, files: int, size_bytes: int) -> None:
        with self._lock:
            self._items[source] = {
                "files": int(files),
                "bytes": int(size_bytes),
                "at": int(self._clock()),
            }
            self._save()

    def put_error(self, source: str, message: str) -> None:
        with self._lock:
            previous = self._items.get(source, {})
            kept = {k: v for k, v in previous.items() if k in {"files", "bytes", "at"}}
            kept["error"] = message[:200]
            kept["error_at"] = int(self._clock())
            self._items[source] = kept
            self._save()

    def get(self, source: str) -> Optional[Dict[str, Any]]:
        """Estimativa válida da fonte (``files``, ``bytes``, ``estimated_at``), ou ``None``."""
        with self._lock:
            item = self._items.get(source)
        if not item or "files" not in item:
            return None
        return {"files": item["files"], "bytes": item.get("bytes", 0), "estimated_at": item["at"]}

    def entry(self, source: str) -> Dict[str, Any]:
        with self._lock:
            return dict(self._items.get(source, {}))

    def snapshot(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            return {key: dict(value) for key, value in self._items.items()}


def _discovery_numbers(result: Mapping[str, Any]) -> Tuple[int, int]:
    files = result.get("documents_found", result.get("files_found", result.get("total_files")))
    return int(files or 0), int(result.get("total_size_bytes") or 0)


class EstimateRefresher:
    def __init__(
        self,
        store: EstimateStore,
        *,
        list_sources: Callable[[], Iterable[str]],
        schema_of: Callable[[str], Mapping[str, Any]],
        supports_discovery: Callable[[str], bool],
        discover: Callable[..., Mapping[str, Any]],
        is_unavailable: Callable[[str], bool] = lambda source: False,
        is_busy: Callable[[], bool] = lambda: False,
        window: Optional[Tuple[int, int]] = (2, 6),
        max_age_seconds: float = 7 * 86400,
        spacing: float = 30.0,
        clock: Callable[[], float] = time.time,
        hour_now: Callable[[], int] = lambda: time.localtime().tm_hour,
        sleep: Callable[[float], None] = time.sleep,
        stopped: Callable[[], bool] = lambda: False,
    ) -> None:
        self.store = store
        self._list = list_sources
        self._schema_of = schema_of
        self._supports = supports_discovery
        self._discover = discover
        self._unavailable = is_unavailable
        self._busy = is_busy
        self.window = window
        self.max_age = max_age_seconds
        self.spacing = spacing
        self._clock = clock
        self._hour_now = hour_now
        self._sleep = sleep
        self._stopped = stopped

    def eligible(self, source: str) -> bool:
        """Fonte com discovery, liberada e sem parâmetro obrigatório sem padrão."""
        try:
            if not self._supports(source) or self._unavailable(source):
                return False
            params = self._schema_of(source).get("params", [])
        except Exception:  # noqa: BLE001
            return False
        for spec in params:
            if (
                spec.get("required")
                and spec.get("default") is None
                and spec.get("name") not in _IGNORED_REQUIRED
            ):
                return False
        return True

    def due(self, source: str) -> bool:
        entry = self.store.entry(source)
        now = self._clock()
        if entry.get("error_at") and now - entry["error_at"] < RETRY_AFTER_ERROR_SECONDS:
            return False
        if "at" in entry and now - entry["at"] < self.max_age:
            return False
        return True

    def pending(self) -> List[str]:
        return [s for s in self._list() if self.due(s) and self.eligible(s)]

    def estimate_one(self, source: str) -> bool:
        try:
            result = self._discover(source, fetch_sizes=True)
            files, size = _discovery_numbers(result)
        except Exception as exc:  # noqa: BLE001 - uma fonte ruim não para as outras
            self.store.put_error(source, f"{type(exc).__name__}: {exc}")
            logger.info(f"Estimativa pré-calculada de {source} falhou: {type(exc).__name__}")
            return False
        self.store.put(source, files, size)
        return True

    def run_once(self) -> int:
        """Uma rodada: estima o que está vencido, parando se a janela fecha ou a fila enche."""
        done = 0
        for index, source in enumerate(self.pending()):
            if self._stopped() or not in_window(self._hour_now(), self.window) or self._busy():
                break
            if index and self.spacing > 0:
                self._sleep(self.spacing)
            if self.estimate_one(source):
                done += 1
        return done
