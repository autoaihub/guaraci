"""OpenAQ: arquivo público de medições de qualidade do ar no S3 (CC BY 4.0), sem chave de API.

O arquivo guarda um CSV comprimido por estação (``locationid``) e dia, em
``records/csv.gz/locationid=<id>/year=<aaaa>/month=<mm>/location-<id>-<aaaammdd>.csv.gz``, e não
traz índice de locais nem país: a API v3 (que exige chave) é quem lista as estações. Por isso os
identificadores de estação são parâmetro obrigatório. Cada linha vem como publicada (estação,
sensor, data com fuso, coordenadas, parâmetro, unidade e valor).
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from typing import Dict, List, Optional
from urllib.parse import quote, urlencode

import polars as pl

from guaraci.clima.base import (
    ClimaSerieDataSource,
    Fetcher,
    NotFoundError,
    ProgressCallback,
    normalize_output_format,
    parse_iso_date,
)

BUCKET_URL = "https://openaq-data-archive.s3.amazonaws.com"
PREFIX = "records/csv.gz"
MAX_FILES = 2000
_S3_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"
_COLUMNS = ("location_id", "sensors_id", "location", "datetime", "lat", "lon", "parameter",
            "units", "value")


class OpenAqArquivoDataSource(ClimaSerieDataSource):
    """Medições OpenAQ de estações escolhidas por id, num intervalo de datas."""

    TABLE_NAME = "openaq_arquivo_records"
    MAX_LOCATIONS = 50

    def __init__(self, output_path: Optional[str] = None, *, fetcher: Optional[Fetcher] = None) -> None:
        super().__init__("openaq_arquivo", output_path, fetcher=fetcher)

    def download(
        self,
        *,
        location_ids: List[str],
        start_date: str,
        end_date: str,
        parameters: Optional[List[str]] = None,
        output_format: Optional[str] = None,
        keep_raw: bool = False,
        api_base_url: Optional[str] = None,
        timeout: int = ClimaSerieDataSource.DEFAULT_TIMEOUT,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> Dict[str, object]:
        ids = self._normalize_ids(location_ids)
        start = parse_iso_date(start_date, field_name="start_date")
        end = parse_iso_date(end_date, field_name="end_date")
        if start > end:
            raise ValueError("Parameter 'start_date' cannot be after 'end_date'.")
        wanted = {str(p).strip().lower() for p in (parameters or []) if str(p).strip()}
        fmt = normalize_output_format(output_format)
        base = (api_base_url or BUCKET_URL).rstrip("/")
        fetch = self._resolve_fetcher(timeout)
        days = (end - start).days + 1
        if days * len(ids) > MAX_FILES:
            raise ValueError(
                f"A janela pede até {days * len(ids)} arquivos diários (estações x dias); o "
                f"limite é {MAX_FILES}. Reduza o período ou o número de estações."
            )

        keys: List[str] = []
        for location in ids:
            keys.extend(self._list_keys(fetch, base, location, start, end))
        self._start(progress_callback, len(keys))

        rows: List[Dict[str, object]] = []
        raw_chunks: List[str] = []
        failed = 0
        for index, key in enumerate(keys):
            try:
                payload = fetch(f"{base}/{quote(key)}", None)
            except NotFoundError:
                failed += 1
                continue
            text = gzip.decompress(payload).decode("utf-8")
            if keep_raw:
                raw_chunks.append(f"# {key}\n{text}")
            for record in csv.DictReader(io.StringIO(text)):
                if wanted and record.get("parameter", "").lower() not in wanted:
                    continue
                rows.append(self._typed(record))
            self._tick(progress_callback, total=len(keys), index=index + 1, label=key)

        frame = (
            pl.from_dicts(rows, schema_overrides={"value": pl.Float64}, infer_schema_length=None)
            if rows
            else pl.DataFrame()
        )
        warnings: List[str] = []
        if not keys:
            warnings.append(
                "Nenhum arquivo do arquivo OpenAQ nas estações e datas pedidas (id errado ou "
                "estação sem dados no período)."
            )
        stem = self._artifact_stem("-".join(ids[:3]), start.strftime("%Y%m%d"), end.strftime("%Y%m%d"))
        raw_path = self._write_raw(stem, raw_chunks) if keep_raw and raw_chunks else None
        filters = {
            "location_ids": ids,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "parameters": sorted(wanted),
            "files_read": len(keys) - failed,
        }
        return self._finish(
            frame=frame, stem=stem, filters=filters, results_url=f"{base}/{PREFIX}/",
            output_format=fmt, keep_raw=keep_raw, raw_path=raw_path, warnings=warnings,
            failed_count=failed, progress_callback=progress_callback, total=len(keys),
        )

    # ------------------------------------------------------------------
    def _list_keys(self, fetch: Fetcher, base: str, location: str, start: date, end: date) -> List[str]:
        """Lista, mês a mês, os arquivos diários da estação dentro da janela."""
        window = [start + timedelta(days=i) for i in range((end - start).days + 1)]
        first = {f"{day:%Y%m%d}" for day in window}
        months = sorted({(day.year, day.month) for day in window})
        found: List[str] = []
        for year, month in months:
            prefix = f"{PREFIX}/locationid={location}/year={year}/month={month:02d}/"
            url = f"{base}/?{urlencode({'list-type': '2', 'prefix': prefix})}"
            token: Optional[str] = None
            while True:
                page_url = url if token is None else f"{url}&{urlencode({'continuation-token': token})}"
                root = ET.fromstring(fetch(page_url, None))
                for node in root.iter(f"{_S3_NS}Key"):
                    key = node.text or ""
                    stamp = key.rsplit("-", 1)[-1].split(".")[0]
                    if stamp in first:
                        found.append(key)
                truncated = root.findtext(f"{_S3_NS}IsTruncated") == "true"
                token = root.findtext(f"{_S3_NS}NextContinuationToken")
                if not (truncated and token):
                    break
        return sorted(found)

    @staticmethod
    def _typed(record: Dict[str, str]) -> Dict[str, object]:
        def number(value: Optional[str], cast):
            try:
                return cast(value) if value not in (None, "") else None
            except ValueError:
                return None

        return {
            "location_id": number(record.get("location_id"), int),
            "sensors_id": number(record.get("sensors_id"), int),
            "location": record.get("location"),
            "datetime": record.get("datetime"),
            "lat": number(record.get("lat"), float),
            "lon": number(record.get("lon"), float),
            "parameter": record.get("parameter"),
            "units": record.get("units"),
            "value": number(record.get("value"), float),
        }

    def _normalize_ids(self, location_ids: object) -> List[str]:
        if isinstance(location_ids, str):
            raw = [item for item in location_ids.replace(";", ",").split(",")]
        elif isinstance(location_ids, (list, tuple)):
            raw = [str(item) for item in location_ids]
        else:
            raw = []
        ids = [item.strip() for item in raw if item.strip()]
        if not ids:
            raise ValueError(
                "Parameter 'location_ids' is required: o arquivo OpenAQ não tem índice de "
                "estações, informe os ids (ex.: da página explore.openaq.org ou da API v3)."
            )
        for item in ids:
            if not item.isdigit():
                raise ValueError(f"Identificador de estação inválido: '{item}' (use só números).")
        ids = list(dict.fromkeys(ids))
        if len(ids) > self.MAX_LOCATIONS:
            raise ValueError(f"No máximo {self.MAX_LOCATIONS} estações por coleta.")
        return ids
