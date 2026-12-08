"""ERA5 horário de um ponto, lido do ARCO-ERA5 público do Google Cloud (Zarr, sem conta).

O ARCO-ERA5 (Copernicus C3S/ECMWF) guarda cada variável como ``[tempo, latitude, longitude]`` com
um bloco por hora cobrindo o globo inteiro (721 x 1440 valores, cerca de 2 MB comprimidos). Não há
bloco por série temporal, então um ponto custa um bloco por hora e por variável: um dia de uma
variável baixa uns 50 MB. Por isso a janela é limitada (``MAX_CHUNKS``) e há ``step_hours`` para
amostrar a cada 3, 6, 12 ou 24 horas. Leitura direta do Zarr consolidado v2 por HTTP, sem xarray:
só ``numcodecs`` (extra ``guaraci[clima]``) para o blosc.

Valores nas unidades do arquivo (K, m, Pa, m/s); a precipitação é o acumulado da hora anterior.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

import polars as pl

from guaraci.clima.base import (
    ClimaClientError,
    ClimaSerieDataSource,
    Fetcher,
    ProgressCallback,
    normalize_output_format,
    parse_coordinate,
    parse_iso_date,
)

STORE_URL = (
    "https://storage.googleapis.com/gcp-public-data-arco-era5/ar/"
    "full_37-1h-0p25deg-chunk-1.zarr-v3"
)
EPOCH = datetime(1900, 1, 1, tzinfo=timezone.utc)
MAX_CHUNKS = 480  # blocos de ~2 MB; 480 blocos são cerca de 1 GB lido
# variável do ARCO-ERA5 -> (coluna de saída, unidade)
VARIABLES: Dict[str, str] = {
    "2m_temperature": "K",
    "2m_dewpoint_temperature": "K",
    "total_precipitation": "m",
    "10m_u_component_of_wind": "m s-1",
    "10m_v_component_of_wind": "m s-1",
    "surface_pressure": "Pa",
    "mean_sea_level_pressure": "Pa",
    "total_cloud_cover": "(0 - 1)",
    "surface_solar_radiation_downwards": "J m-2",
}
CODEC_HINT = (
    "A leitura do ERA5 precisa do pacote numcodecs. Instale com: pip install guaraci[clima]"
)


def _codec_from(config: Optional[dict]):
    """Monta o descompressor da ``.zarray`` (blosc). Falha com instrução se o extra faltar."""
    if config is None:
        return None
    try:
        import numcodecs
    except ImportError as exc:
        raise ClimaClientError(CODEC_HINT, category="configuration", retryable=False) from exc
    return numcodecs.get_codec(dict(config))


def _decode(raw: bytes, array_meta: dict) -> "object":
    import numpy as np

    codec = _codec_from(array_meta.get("compressor"))
    payload = codec.decode(raw) if codec is not None else raw
    return np.frombuffer(bytes(payload), dtype=np.dtype(array_meta["dtype"]))


class Era5PontoDataSource(ClimaSerieDataSource):
    """Série horária ERA5 (superfície) para o ponto de grade mais próximo."""

    TABLE_NAME = "era5_ponto_records"
    DEFAULT_VARIABLES = ("2m_temperature", "total_precipitation")
    SUPPORTED_VARIABLES = tuple(VARIABLES)
    VALID_STEPS = (1, 3, 6, 12, 24)
    DEFAULT_STEP = 6
    DEFAULT_WORKERS = 4

    def __init__(
        self,
        output_path: Optional[str] = None,
        *,
        fetcher: Optional[Fetcher] = None,
    ) -> None:
        super().__init__("era5_ponto", output_path, fetcher=fetcher)

    def download(
        self,
        *,
        latitude: object,
        longitude: object,
        start_date: str,
        end_date: str,
        variables: Optional[List[str]] = None,
        step_hours: int = DEFAULT_STEP,
        output_format: Optional[str] = None,
        keep_raw: bool = False,
        api_base_url: Optional[str] = None,
        timeout: int = ClimaSerieDataSource.DEFAULT_TIMEOUT,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> Dict[str, object]:
        lat = parse_coordinate(latitude, field_name="latitude", limit=90.0)
        lon = parse_coordinate(longitude, field_name="longitude", limit=180.0)
        start = parse_iso_date(start_date, field_name="start_date")
        end = parse_iso_date(end_date, field_name="end_date")
        if start > end:
            raise ValueError("Parameter 'start_date' cannot be after 'end_date'.")
        names = self._normalize_variables(variables)
        step = self._normalize_step(step_hours)
        fmt = normalize_output_format(output_format)

        hours = [
            datetime(start.year, start.month, start.day, tzinfo=timezone.utc) + timedelta(hours=h)
            for h in range(0, ((end - start).days + 1) * 24, step)
        ]
        total_chunks = len(hours) * len(names)
        if total_chunks > MAX_CHUNKS:
            raise ValueError(
                f"A janela pede {total_chunks} blocos do ERA5 (cerca de "
                f"{total_chunks * 2} MB); o limite é {MAX_CHUNKS}. Reduza o período, as "
                f"variáveis ou aumente step_hours (válidos: "
                f"{', '.join(str(s) for s in self.VALID_STEPS)})."
            )
        base = (api_base_url or STORE_URL).rstrip("/")
        fetch = self._resolve_fetcher(timeout)

        meta = self._read_metadata(fetch, base, names)
        lat_axis = _decode(fetch(f"{base}/latitude/0", None), meta["latitude"])
        lon_axis = _decode(fetch(f"{base}/longitude/0", None), meta["longitude"])
        lat_idx = int(abs(lat_axis - lat).argmin())
        lon_idx = int(abs(lon_axis - (lon % 360.0)).argmin())
        grid_lat = float(lat_axis[lat_idx])
        grid_lon = float(lon_axis[lon_idx])
        grid_lon = grid_lon - 360.0 if grid_lon > 180.0 else grid_lon

        time_meta = meta["time"]
        time_chunk = int(time_meta["chunks"][0])
        time_cache: Dict[int, object] = {}

        def time_index(moment: datetime) -> int:
            idx = int((moment - EPOCH).total_seconds() // 3600)
            block = idx // time_chunk
            if block not in time_cache:
                time_cache[block] = _decode(fetch(f"{base}/time/{block}", None), time_meta)
            stored = time_cache[block]
            if int(stored[idx - block * time_chunk]) != idx:
                raise ClimaClientError(
                    "O eixo de tempo do ARCO-ERA5 mudou: o índice calculado não bate com "
                    "o valor gravado.",
                    category="configuration",
                    retryable=False,
                )
            return idx

        self._start(progress_callback, total_chunks)
        indices = [time_index(moment) for moment in hours]
        jobs = [(var, i) for i in range(len(hours)) for var in names]

        def read_cell(job: Tuple[str, int]) -> Optional[float]:
            var, position = job
            array_meta = meta[var]
            sep = array_meta.get("dimension_separator") or "."
            key = sep.join([str(indices[position]), "0", "0"])
            raw = fetch(f"{base}/{var}/{key}", None)
            grid = _decode(raw, array_meta).reshape(array_meta["chunks"][1:])
            value = float(grid[lat_idx, lon_idx])
            return None if value != value else value

        values: Dict[Tuple[str, int], Optional[float]] = {}
        done = 0
        with ThreadPoolExecutor(max_workers=self.DEFAULT_WORKERS) as pool:
            for job, value in zip(jobs, pool.map(read_cell, jobs)):
                values[job] = value
                done += 1
                self._tick(
                    progress_callback, total=total_chunks, index=done, label=f"{job[0]}@{job[1]}"
                )

        records = []
        for position, moment in enumerate(hours):
            row: Dict[str, object] = {
                "time": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "year": moment.year,
                "month": moment.month,
                "day": moment.day,
                "hour": moment.hour,
                "latitude": grid_lat,
                "longitude": grid_lon,
            }
            for var in names:
                row[var] = values[(var, position)]
            records.append(row)
        frame = pl.from_dicts(records) if records else pl.DataFrame()
        warnings: List[str] = []
        empty = [v for v in names if frame.height and frame[v].null_count() == frame.height]
        if empty:
            warnings.append(
                "ERA5 sem valores (fora da cobertura do arquivo, que costuma atrasar alguns "
                f"meses) para: {', '.join(empty)}."
            )
        stem = self._artifact_stem(lat, lon, start.strftime("%Y%m%d"), end.strftime("%Y%m%d"))
        raw_path = None
        if keep_raw:
            raw_path = self._write_raw(stem, [json.dumps(r, ensure_ascii=False) for r in records])
        filters = {
            "latitude": lat,
            "longitude": lon,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "variables": list(names),
            "step_hours": step,
            "grid_latitude": grid_lat,
            "grid_longitude": grid_lon,
            "grid_index": [lat_idx, lon_idx],
            "units": {v: VARIABLES[v] for v in names},
        }
        return self._finish(
            frame=frame,
            stem=stem,
            filters=filters,
            results_url=base,
            output_format=fmt,
            keep_raw=keep_raw,
            raw_path=raw_path,
            warnings=warnings,
            progress_callback=progress_callback,
            total=total_chunks,
        )

    # ------------------------------------------------------------------
    def _read_metadata(self, fetch: Fetcher, base: str, names: List[str]) -> Dict[str, dict]:
        """Lê o ``.zmetadata`` e devolve a ``.zarray`` de cada array usado, já validada."""
        try:
            consolidated = json.loads(fetch(f"{base}/.zmetadata", None).decode("utf-8"))
            arrays = consolidated["metadata"]
        except (ValueError, KeyError) as exc:
            raise ClimaClientError(
                f"O .zmetadata do ERA5 em {base} não está no formato Zarr v2 consolidado.",
                category="configuration",
                retryable=False,
            ) from exc
        meta: Dict[str, dict] = {}
        for name in ("latitude", "longitude", "time", *names):
            key = f"{name}/.zarray"
            if key not in arrays:
                raise ClimaClientError(
                    f"Variável '{name}' ausente no ARCO-ERA5 (.zmetadata sem {key}).",
                    category="configuration",
                    retryable=False,
                )
            meta[name] = arrays[key]
        for name in names:
            chunks = meta[name]["chunks"]
            if len(chunks) != 3 or chunks[0] != 1:
                raise ClimaClientError(
                    f"Leiaute inesperado para '{name}' (blocos {chunks}); esperado um bloco "
                    "por hora com o globo inteiro.",
                    category="configuration",
                    retryable=False,
                )
        units = arrays.get("time/.zattrs", {}).get("units", "")
        if units != "hours since 1900-01-01 00:00:00":
            raise ClimaClientError(
                f"Unidade de tempo inesperada no ARCO-ERA5: '{units}'.",
                category="configuration",
                retryable=False,
            )
        return meta

    def _normalize_variables(self, variables: Optional[List[str]]) -> List[str]:
        chosen = [str(v).strip() for v in (variables or self.DEFAULT_VARIABLES) if str(v).strip()]
        if not chosen:
            chosen = list(self.DEFAULT_VARIABLES)
        for name in chosen:
            if name not in VARIABLES:
                raise ValueError(
                    f"Variável ERA5 '{name}' não suportada. Permitidas: {', '.join(VARIABLES)}"
                )
        return list(dict.fromkeys(chosen))

    def _normalize_step(self, value: object) -> int:
        try:
            step = int(str(value).strip())
        except ValueError as exc:
            raise ValueError("Parameter 'step_hours' must be an integer.") from exc
        if step not in self.VALID_STEPS:
            raise ValueError(
                f"Parameter 'step_hours' must be one of {', '.join(str(s) for s in self.VALID_STEPS)}."
            )
        return step
