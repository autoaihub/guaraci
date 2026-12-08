"""Base comum das séries de clima: validação, HTTP com faixa de bytes, exportação e manifesto."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import polars as pl

from guaraci import __version__
from guaraci.core.contracts import DownloadManifest
from guaraci.core.datasource import DataSource
from guaraci.core.http import (
    ApiClientError,
    classify_http_status,
    is_timeout_reason,
    open_response,
    request_with_retry,
)

DEFAULT_TIMEOUT = 120
# (url, faixa de bytes inclusiva ou None) -> bytes. Injetável nos testes.
Fetcher = Callable[[str, Optional[Tuple[int, int]]], bytes]
ProgressCallback = Callable[[Dict[str, object]], None]


class ClimaClientError(ApiClientError):
    """Falha de rede ou de formato numa fonte de clima."""


class NotFoundError(ClimaClientError):
    """O servidor respondeu 404 (arquivo inexistente para aquela data)."""


class HttpFetcher:
    """GET com ``Range`` opcional, nova tentativa em 408/429/5xx e respeito ao ``Retry-After``."""

    def __init__(
        self, *, timeout: int = DEFAULT_TIMEOUT, max_attempts: int = 5, backoff_seconds: float = 2.0
    ) -> None:
        self.timeout = max(1, int(timeout))
        self.max_attempts = max_attempts
        self.backoff_seconds = backoff_seconds

    def __call__(self, url: str, byte_range: Optional[Tuple[int, int]] = None) -> bytes:
        headers = {"User-Agent": f"guaraci/{__version__}", "Accept": "*/*"}
        if byte_range is not None:
            headers["Range"] = f"bytes={byte_range[0]}-{byte_range[1]}"
        request = Request(url, headers=headers)

        def on_http_error(exc: HTTPError) -> ClimaClientError:
            category, retryable = classify_http_status(exc.code)
            cls = NotFoundError if exc.code == 404 else ClimaClientError
            return cls(
                f"Requisição falhou ({exc.code}) em {url}",
                category=category,
                retryable=retryable,
            )

        def on_url_error(exc: URLError) -> ClimaClientError:
            timeout = is_timeout_reason(exc.reason)
            return ClimaClientError(
                f"Sem conexão com {url}: {exc.reason}",
                category="timeout" if timeout else "network",
                retryable=True,
            )

        def on_timeout(exc: Exception) -> ClimaClientError:
            return ClimaClientError(
                f"Tempo esgotado ({self.timeout} s) em {url}",
                category="timeout",
                retryable=True,
            )

        def send() -> bytes:
            body, _ = open_response(
                lambda req, timeout: urlopen(req, timeout=timeout),
                request,
                timeout=self.timeout,
                on_http_error=on_http_error,
                on_url_error=on_url_error,
                on_timeout=on_timeout,
            )
            return body

        return request_with_retry(
            send,
            max_attempts=self.max_attempts,
            backoff_seconds=self.backoff_seconds,
            backoff_cap_seconds=30.0,
        )


def parse_coordinate(value: object, *, field_name: str, limit: float) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"Parameter '{field_name}' must be a number.")
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        cleaned = value.strip().replace(",", ".")
        if not cleaned:
            raise ValueError(f"Parameter '{field_name}' is required.")
        try:
            number = float(cleaned)
        except ValueError as exc:
            raise ValueError(f"Parameter '{field_name}' must be a decimal number.") from exc
    else:
        raise ValueError(f"Parameter '{field_name}' must be a number.")
    if number < -limit or number > limit:
        raise ValueError(f"Parameter '{field_name}' must be between -{limit} and {limit}.")
    return number


def parse_iso_date(value: object, *, field_name: str) -> date:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Parameter '{field_name}' is required (YYYY-MM-DD).")
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(f"Parameter '{field_name}' must use date format YYYY-MM-DD.") from exc


def normalize_output_format(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = str(value).strip().lower()
    if not cleaned:
        return None
    if cleaned not in {"csv", "parquet", "sqlite"}:
        raise ValueError(f"Unsupported output format '{value}'. Allowed: csv, parquet, sqlite")
    return cleaned


def normalize_clima_params(
    params: Mapping[str, object],
    *,
    lowercase: Sequence[str] = (),
    strip: Sequence[str] = (),
    list_keys: Sequence[str] = (),
) -> Dict[str, object]:
    """Limpeza comum dos parâmetros vindos de formulário (texto vazio vira ausente)."""
    normalized = dict(params)
    for key in ("output_format", *lowercase):
        value = normalized.get(key)
        if isinstance(value, str):
            cleaned = value.strip().lower()
            normalized[key] = cleaned if cleaned else None
    for key in ("latitude", "longitude", "start_date", "end_date", "api_base_url", *strip):
        value = normalized.get(key)
        if isinstance(value, str):
            cleaned = value.strip()
            normalized[key] = cleaned if cleaned else None
    for key in list_keys:
        value = normalized.get(key)
        if isinstance(value, str):
            normalized[key] = [item.strip() for item in value.split(",") if item.strip()]
        elif isinstance(value, list):
            normalized[key] = [str(item).strip() for item in value if str(item).strip()]
    timeout = normalized.get("timeout")
    if isinstance(timeout, str):
        stripped = timeout.strip()
        if stripped:
            normalized["timeout"] = int(stripped)
        else:
            normalized.pop("timeout", None)
    elif isinstance(timeout, bool):
        normalized.pop("timeout", None)
    elif isinstance(timeout, (int, float)):
        normalized["timeout"] = int(timeout)
    keep_raw = normalized.get("keep_raw")
    if isinstance(keep_raw, str):
        normalized["keep_raw"] = keep_raw.strip().lower() in {"1", "true", "yes", "on"}
    return normalized


class ClimaSerieDataSource(DataSource):
    """Esqueleto das fontes de série: guarda o quadro, exporta e escreve o manifesto."""

    TABLE_NAME = "clima_records"
    DEFAULT_TIMEOUT = DEFAULT_TIMEOUT

    def __init__(
        self,
        name: str,
        output_path: Optional[str] = None,
        *,
        fetcher: Optional[Fetcher] = None,
    ) -> None:
        super().__init__(name=name, output_path=output_path)
        self._fetcher = fetcher
        self._frame: pl.DataFrame = pl.DataFrame()

    def load_dataframe(self) -> pl.DataFrame:
        return self._frame

    def _resolve_fetcher(self, timeout: int) -> Fetcher:
        return self._fetcher if self._fetcher is not None else HttpFetcher(timeout=timeout)

    def export(self, df: pl.DataFrame, format: str, name: str) -> Path:  # noqa: A002
        normalized = format.strip().lower()
        if normalized == "csv":
            path = self.output_path / f"{name}.csv"
            df.write_csv(path)
            return path
        if normalized == "parquet":
            path = self.output_path / f"{name}.parquet"
            df.write_parquet(path)
            return path
        if normalized == "sqlite":
            path = self.output_path / f"{name}.sqlite"
            with sqlite3.connect(path) as connection:
                df.to_pandas().to_sql(self.TABLE_NAME, connection, if_exists="replace", index=False)
            return path
        raise ValueError(f"Unsupported export format '{format}'. Allowed: csv, parquet, sqlite")

    def _artifact_stem(self, *parts: object) -> str:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        tokens = [str(part).replace("-", "m").replace(".", "p") for part in parts if part != ""]
        return "_".join([self.name, *tokens, stamp])

    def _write_raw(self, stem: str, chunks: Sequence[str]) -> Path:
        raw_dir = self.output_path / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        path = raw_dir / f"{stem}.txt"
        path.write_text("\n".join(chunks), encoding="utf-8")
        return path

    def _finish(
        self,
        *,
        frame: pl.DataFrame,
        stem: str,
        filters: Dict[str, object],
        results_url: str,
        output_format: Optional[str],
        keep_raw: bool,
        raw_path: Optional[Path],
        warnings: List[str],
        failed_count: int = 0,
        progress_callback: Optional[ProgressCallback] = None,
        total: int = 0,
        extra_payload: Optional[Dict[str, object]] = None,
    ) -> Dict[str, object]:
        self._frame = frame
        exported: List[str] = []
        if frame.height == 0:
            warnings.append(f"{self.name}: nenhum dado devolvido para a janela pedida.")
        if output_format and frame.height > 0:
            try:
                exported.append(str(self.export(frame, format=output_format, name=stem)))
            except Exception as exc:  # noqa: BLE001 - vira aviso
                warnings.append(f"Exportação falhou depois do download: {exc}")
        elif not output_format and not keep_raw:
            warnings.append(
                "Nenhum arquivo gerado (keep_raw=false e output_format vazio). "
                "Informe output_format ou ative keep_raw."
            )
        manifest = DownloadManifest(
            source=self.name,
            results_url=results_url,
            filters={**filters, "output_format": output_format, "keep_raw": keep_raw},
            documents_found=frame.height,
            downloaded_files=[],
            materialized_paths=[str(raw_path)] if raw_path else [],
            exported_files=list(exported),
            warnings=list(warnings),
        )
        manifest_path = self.output_path / "manifest.json"
        manifest_path.write_text(
            json.dumps(manifest.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if progress_callback is not None:
            progress_callback(
                {
                    "event": "download_complete",
                    "source": self.name,
                    "documents_total": total,
                    "downloaded_count": frame.height,
                    "failed_count": failed_count,
                    "skipped_count": 0,
                    "output_dir": str(self.output_path),
                }
            )
        payload: Dict[str, object] = {
            "documents_found": frame.height,
            "downloaded_count": frame.height,
            "skipped_count": 0,
            "failed_count": failed_count,
            "manifest_path": str(manifest_path),
            "output_dir": str(self.output_path),
            "raw_file": str(raw_path) if raw_path else None,
            "keep_raw": keep_raw,
            "output_format": output_format,
            "exported_files": exported,
            **filters,
            **(extra_payload or {}),
        }
        cleaned = [w.strip() for w in warnings if str(w).strip()]
        if cleaned:
            payload["export_warning"] = " ".join(cleaned)
        return payload

    def _tick(
        self,
        callback: Optional[ProgressCallback],
        *,
        total: int,
        index: int,
        label: str,
    ) -> None:
        if callback is not None:
            callback(
                {
                    "event": "file_completed",
                    "source": self.name,
                    "documents_total": total,
                    "document_index": index,
                    "files_completed": index,
                    "file_path": label,
                }
            )

    def _start(self, callback: Optional[ProgressCallback], total: int) -> None:
        if callback is not None:
            callback({"event": "download_start", "source": self.name, "documents_total": total})
