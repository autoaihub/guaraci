"""CHIRPS v3.0 (Climate Hazards Center, UCSB): precipitação em grade de 0,05° para um ponto.

Os GeoTIFF globais (60°N a 60°S, desde 1981) são lidos por faixa de bytes: só a linha da grade que
contém o ponto, sem baixar o arquivo de 4 a 13 MB (ver ``_tiff``). O diário do CHIRPS v3 não é um
produto independente: deriva do total por pêntada, repartido pelos dias com o ERA5 (``rnl``, desde
1981) ou o IMERG (``sat``, desde 1998). O CHC recomenda pêntada ou mês quando a ciência permitir.
"""

from __future__ import annotations

import json
import time
from calendar import monthrange
from datetime import date, timedelta
from typing import Callable, Dict, List, Optional

import polars as pl

from guaraci.clima._tiff import StripGeoTiff
from guaraci.clima.base import (
    ClimaSerieDataSource,
    Fetcher,
    NotFoundError,
    ProgressCallback,
    normalize_output_format,
    parse_coordinate,
    parse_iso_date,
)

BASE_URL = "https://data.chc.ucsb.edu/products/CHIRPS/v3.0"
_FILL_THRESHOLD = -9000.0  # CHIRPS usa -9999 como sem dado


class _ChirpsBase(ClimaSerieDataSource):
    PAUSE_SECONDS = 0.25  # o servidor do CHC responde 429 a rajadas
    MAX_STEPS = 366
    UNIT = "mm"

    def __init__(
        self,
        name: str,
        output_path: Optional[str] = None,
        *,
        fetcher: Optional[Fetcher] = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(name, output_path, fetcher=fetcher)
        self._sleep = sleep

    def _collect(
        self,
        *,
        latitude: object,
        longitude: object,
        steps: List[date],
        url_for: Callable[[date], str],
        row_for: Callable[[date], Dict[str, object]],
        filters: Dict[str, object],
        output_format: Optional[str],
        keep_raw: bool,
        api_base_url: Optional[str],
        timeout: int,
        progress_callback: Optional[ProgressCallback],
        lat: float,
        lon: float,
    ) -> Dict[str, object]:
        fetch = self._resolve_fetcher(timeout)
        self._start(progress_callback, len(steps))
        records: List[Dict[str, object]] = []
        missing: List[str] = []
        grid: Optional[tuple] = None
        for index, step in enumerate(steps):
            url = url_for(step)
            try:
                tiff = StripGeoTiff(fetch, url)
                row, col = tiff.cell(lat, lon)
                value = tiff.value(row, col)
            except NotFoundError:
                missing.append(step.isoformat())
                continue
            grid = tiff.center(row, col)
            records.append(
                {
                    **row_for(step),
                    "latitude": grid[0],
                    "longitude": grid[1],
                    "precipitation": None if value <= _FILL_THRESHOLD else value,
                }
            )
            self._tick(progress_callback, total=len(steps), index=index + 1, label=url)
            if self.PAUSE_SECONDS and index + 1 < len(steps):
                self._sleep(self.PAUSE_SECONDS)
        frame = pl.from_dicts(records) if records else pl.DataFrame()
        warnings: List[str] = []
        if missing:
            shown = ", ".join(missing[:5]) + ("..." if len(missing) > 5 else "")
            warnings.append(
                f"{len(missing)} arquivo(s) inexistentes no CHC (data ainda não publicada?): {shown}."
            )
        stem = self._artifact_stem(lat, lon, str(filters["start_date"]).replace("-", ""),
                                   str(filters["end_date"]).replace("-", ""))
        raw_path = None
        if keep_raw:
            raw_path = self._write_raw(stem, [json.dumps(r, ensure_ascii=False) for r in records])
        filters = {**filters, "latitude": lat, "longitude": lon, "unit": self.UNIT}
        if grid is not None:
            filters["grid_latitude"], filters["grid_longitude"] = grid
        return self._finish(
            frame=frame,
            stem=stem,
            filters=filters,
            results_url=(api_base_url or BASE_URL).rstrip("/"),
            output_format=output_format,
            keep_raw=keep_raw,
            raw_path=raw_path,
            warnings=warnings,
            failed_count=len(missing),
            progress_callback=progress_callback,
            total=len(steps),
        )

    @staticmethod
    def _check_latitude(lat: float) -> None:
        if lat < -60.0 or lat > 60.0:
            raise ValueError("O CHIRPS v3 cobre apenas 60°S a 60°N; 'latitude' fora da faixa.")


class ChirpsV3DiarioDataSource(_ChirpsBase):
    """CHIRPS v3 diário (mm/dia) de um ponto, versão final."""

    TABLE_NAME = "chirps_v3_diario_records"
    UNIT = "mm/day"
    DEFAULT_DISAGGREGATION = "rnl"
    VALID_DISAGGREGATIONS = ("rnl", "sat")
    FIRST_YEAR = {"rnl": 1981, "sat": 1998}

    def __init__(self, output_path: Optional[str] = None, *, fetcher: Optional[Fetcher] = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        super().__init__("chirps_v3_diario", output_path, fetcher=fetcher, sleep=sleep)

    def download(
        self,
        *,
        latitude: object,
        longitude: object,
        start_date: str,
        end_date: str,
        disaggregation: str = DEFAULT_DISAGGREGATION,
        output_format: Optional[str] = None,
        keep_raw: bool = False,
        api_base_url: Optional[str] = None,
        timeout: int = ClimaSerieDataSource.DEFAULT_TIMEOUT,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> Dict[str, object]:
        lat = parse_coordinate(latitude, field_name="latitude", limit=90.0)
        lon = parse_coordinate(longitude, field_name="longitude", limit=180.0)
        self._check_latitude(lat)
        start = parse_iso_date(start_date, field_name="start_date")
        end = parse_iso_date(end_date, field_name="end_date")
        if start > end:
            raise ValueError("Parameter 'start_date' cannot be after 'end_date'.")
        kind = str(disaggregation).strip().lower()
        if kind not in self.VALID_DISAGGREGATIONS:
            raise ValueError(
                f"Parameter 'disaggregation' must be one of {', '.join(self.VALID_DISAGGREGATIONS)}."
            )
        if start.year < self.FIRST_YEAR[kind]:
            raise ValueError(
                f"CHIRPS v3 diário '{kind}' começa em {self.FIRST_YEAR[kind]}."
            )
        days = (end - start).days + 1
        if days > self.MAX_STEPS:
            raise ValueError(
                f"A janela tem {days} dias; o diário lê um arquivo por dia e o limite é "
                f"{self.MAX_STEPS}. Use uma janela menor."
            )
        base = (api_base_url or BASE_URL).rstrip("/")
        steps = [start + timedelta(days=i) for i in range(days)]

        def url_for(day: date) -> str:
            return (
                f"{base}/daily/final/{kind}/{day.year}/"
                f"chirps-v3.0.{kind}.{day.year}.{day.month:02d}.{day.day:02d}.tif"
            )

        def row_for(day: date) -> Dict[str, object]:
            return {"date": day.isoformat(), "year": day.year, "month": day.month, "day": day.day}

        return self._collect(
            latitude=latitude, longitude=longitude, steps=steps, url_for=url_for, row_for=row_for,
            filters={"start_date": start.isoformat(), "end_date": end.isoformat(),
                     "disaggregation": kind, "product": "daily/final"},
            output_format=normalize_output_format(output_format), keep_raw=keep_raw,
            api_base_url=api_base_url, timeout=timeout, progress_callback=progress_callback,
            lat=lat, lon=lon,
        )


class ChirpsV3MensalDataSource(_ChirpsBase):
    """CHIRPS v3 mensal (mm/mês) de um ponto."""

    TABLE_NAME = "chirps_v3_mensal_records"
    UNIT = "mm/month"
    MAX_STEPS = 600

    def __init__(self, output_path: Optional[str] = None, *, fetcher: Optional[Fetcher] = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        super().__init__("chirps_v3_mensal", output_path, fetcher=fetcher, sleep=sleep)

    def download(
        self,
        *,
        latitude: object,
        longitude: object,
        start_date: str,
        end_date: str,
        output_format: Optional[str] = None,
        keep_raw: bool = False,
        api_base_url: Optional[str] = None,
        timeout: int = ClimaSerieDataSource.DEFAULT_TIMEOUT,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> Dict[str, object]:
        lat = parse_coordinate(latitude, field_name="latitude", limit=90.0)
        lon = parse_coordinate(longitude, field_name="longitude", limit=180.0)
        self._check_latitude(lat)
        start = parse_iso_date(start_date, field_name="start_date")
        end = parse_iso_date(end_date, field_name="end_date")
        if start > end:
            raise ValueError("Parameter 'start_date' cannot be after 'end_date'.")
        if start.year < 1981:
            raise ValueError("CHIRPS v3 mensal começa em 1981.")
        steps: List[date] = []
        year, month = start.year, start.month
        while (year, month) <= (end.year, end.month):
            steps.append(date(year, month, 1))
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        if len(steps) > self.MAX_STEPS:
            raise ValueError(
                f"A janela tem {len(steps)} meses; o limite é {self.MAX_STEPS}."
            )
        base = (api_base_url or BASE_URL).rstrip("/")

        def url_for(day: date) -> str:
            return f"{base}/monthly/global/tifs/chirps-v3.0.{day.year}.{day.month:02d}.tif"

        def row_for(day: date) -> Dict[str, object]:
            return {
                "year": day.year,
                "month": day.month,
                "days_in_month": monthrange(day.year, day.month)[1],
            }

        return self._collect(
            latitude=latitude, longitude=longitude, steps=steps, url_for=url_for, row_for=row_for,
            filters={"start_date": start.isoformat(), "end_date": end.isoformat(),
                     "product": "monthly/global"},
            output_format=normalize_output_format(output_format), keep_raw=keep_raw,
            api_base_url=api_base_url, timeout=timeout, progress_callback=progress_callback,
            lat=lat, lon=lon,
        )
