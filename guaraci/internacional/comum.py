"""Base comum das fontes internacionais: cliente JSON, janela de anos e saída em CSV."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

import polars as pl

from guaraci.core.datasource import DataSource
from guaraci.gestao_publica.rest import (
    JsonApiClient,
    RowSpool,
    finalize_export,
    normalize_format,
)

__all__ = ["CODE_PATTERN", "InternacionalBase", "ProgressCallback", "year_window"]

ProgressCallback = Callable[[Dict[str, object]], None]

#: Código de indicador/série aceito em URL e filtro (letras, dígitos, ponto, sublinhado, hífen).
CODE_PATTERN = re.compile(r"^[A-Za-z0-9_.\-]+$")


def year_window(start_year: Optional[int], end_year: Optional[int]) -> tuple:
    """Valida a janela de anos; ``None`` deixa o lado aberto."""
    start = int(start_year) if start_year not in (None, "") else None
    end = int(end_year) if end_year not in (None, "") else None
    if start is not None and end is not None and start > end:
        raise ValueError("start_year não pode ser maior que end_year.")
    return start, end


class InternacionalBase(DataSource):
    DATASET = ""
    DEFAULT_TIMEOUT = 120
    BASE_URL = ""
    LABEL = "API"

    def __init__(
        self,
        output_path: Optional[str] = None,
        *,
        client: Optional[JsonApiClient] = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(name=self.DATASET, output_path=output_path)
        self._client = client
        self._sleep = sleep

    def load_dataframe(self, *args, **kwargs) -> pl.DataFrame:  # pragma: no cover
        raise NotImplementedError("Use download(); the export is read with polars.scan_*.")

    def _make_client(self, timeout: int, api_base_url: Optional[str]) -> JsonApiClient:
        return self._client or JsonApiClient(
            api_base_url or self.BASE_URL, timeout_seconds=timeout, label=self.LABEL
        )

    def _prepare_dir(self, output_dir: Optional[str]) -> Path:
        base_dir = Path(output_dir) if output_dir else self.output_path
        base_dir.mkdir(parents=True, exist_ok=True)
        return base_dir

    def _finish(
        self,
        spool: RowSpool,
        *,
        base_dir: Path,
        output_format: Optional[str],
        documents: int,
        failures: List[str],
        warnings: List[str],
        source_url: str,
        extra: Optional[Dict[str, object]] = None,
    ) -> Dict[str, object]:
        fmt = normalize_format(output_format)
        rows = spool.rows
        csv_path = spool.write_csv(base_dir / f"{self.name}.csv")
        exported = finalize_export(csv_path, fmt, self.name)
        notes = list(warnings)
        if failures:
            notes.insert(0, f"{len(failures)} consulta(s) falharam: {'; '.join(failures[:3])}.")
        payload: Dict[str, object] = {
            "documents_found": documents,
            "downloaded_count": documents - len(failures),
            "skipped_count": 0,
            "failed_count": len(failures),
            "output_dir": str(base_dir),
            "source_url": source_url,
            "output_format": fmt,
            "exported_files": exported,
            "rows": rows,
            "export_warning": " ".join(notes) or None,
        }
        payload.update(extra or {})
        return payload
