"""ERA5 por ponto (ARCO-ERA5, Zarr v2 consolidado lido por HTTP), sem rede.

O store simulado tem a grade pequena, mas o mesmo leiaute do real (um bloco por hora, eixo de
tempo em horas desde 1900). O que vale teste: o ponto de grade escolhido (longitude negativa vira
0-360), o bloco certo para cada hora, o limite de blocos que protege contra um download de GB, e a
mensagem pedindo ``guaraci[clima]`` quando o numcodecs não está instalado.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np
import pytest

from guaraci.clima.base import ClimaClientError
from guaraci.clima.era5 import EPOCH, MAX_CHUNKS, STORE_URL, Era5PontoDataSource

numcodecs = pytest.importorskip("numcodecs")

COMPRESSOR = {"id": "blosc", "cname": "lz4", "clevel": 5, "shuffle": 1, "blocksize": 0}
TIME_CHUNK = 67706
LATS = np.array([-22.0, -22.25, -22.5, -22.75], dtype="<f4")
LONS = np.array([312.5, 312.75, 313.0, 313.25, 313.5], dtype="<f4")  # -47.5 a -46.5


def _pack(array: np.ndarray) -> bytes:
    return numcodecs.Blosc(cname="lz4", clevel=5, shuffle=1).encode(np.ascontiguousarray(array))


def _zarray(shape, chunks, dtype) -> dict:
    return {"chunks": chunks, "compressor": COMPRESSOR, "dtype": dtype, "fill_value": "NaN",
            "filters": None, "order": "C", "shape": shape, "zarr_format": 2}


def _value(var: str, hour_index: int) -> np.ndarray:
    base = {"2m_temperature": 280.0, "total_precipitation": 0.0}[var]
    cells = np.arange(LATS.size * LONS.size, dtype="<f4").reshape(LATS.size, LONS.size)
    return base + hour_index % 1000 + cells / 100.0


def make_store(*, units="hours since 1900-01-01 00:00:00", skew_time=False) -> Dict[str, bytes]:
    total = 1323648
    meta = {
        "latitude/.zarray": _zarray([LATS.size], [LATS.size], "<f4"),
        "longitude/.zarray": _zarray([LONS.size], [LONS.size], "<f4"),
        "time/.zarray": _zarray([total], [TIME_CHUNK], "<i8"),
        "time/.zattrs": {"units": units},
    }
    for var in ("2m_temperature", "total_precipitation"):
        meta[f"{var}/.zarray"] = _zarray([total, LATS.size, LONS.size], [1, LATS.size, LONS.size], "<f4")
    files = {
        ".zmetadata": json.dumps({"zarr_consolidated_format": 1, "metadata": meta}).encode(),
        "latitude/0": _pack(LATS),
        "longitude/0": _pack(LONS),
    }
    for block in range(total // TIME_CHUNK + 1):
        values = np.arange(block * TIME_CHUNK, min((block + 1) * TIME_CHUNK, total), dtype="<i8")
        files[f"time/{block}"] = _pack(values + (1 if skew_time else 0))
    return files


class Store:
    def __init__(self, files: Dict[str, bytes]) -> None:
        self.files = files
        self.requested = []

    def __call__(self, url: str, byte_range: Optional[Tuple[int, int]] = None) -> bytes:
        assert url.startswith(STORE_URL + "/")
        key = url[len(STORE_URL) + 1 :]
        self.requested.append(key)
        if key in self.files:
            return self.files[key]
        var, _, chunk = key.partition("/")
        hour_index = int(chunk.split(".")[0])
        return _pack(_value(var, hour_index))


def _hour(year, month, day, hour=0) -> int:
    return int((datetime(year, month, day, hour, tzinfo=timezone.utc) - EPOCH).total_seconds() // 3600)


def test_serie_do_ponto_mais_proximo_e_bloco_certo_por_hora(tmp_path: Path) -> None:
    store = Store(make_store())
    src = Era5PontoDataSource(str(tmp_path), fetcher=store)
    r = src.download(
        latitude=-22.6, longitude=-46.9, start_date="2024-06-01", end_date="2024-06-01",
        step_hours=12, output_format="csv",
    )
    # -22.6 fica mais perto de -22.5 (índice 2); -46.9 mais perto de -47.0 (360-47 = 313.0, índice 2)
    assert (r["grid_latitude"], r["grid_longitude"]) == (-22.5, -47.0)
    frame = src.load_dataframe()
    assert frame["time"].to_list() == ["2024-06-01T00:00:00Z", "2024-06-01T12:00:00Z"]
    h0, h12 = _hour(2024, 6, 1), _hour(2024, 6, 1, 12)
    assert frame["2m_temperature"].to_list() == [
        pytest.approx(float(_value("2m_temperature", h0)[2, 2])),
        pytest.approx(float(_value("2m_temperature", h12)[2, 2])),
    ]
    assert f"2m_temperature/{h0}.0.0" in store.requested
    assert r["units"] == {"2m_temperature": "K", "total_precipitation": "m"}
    assert Path(r["exported_files"][0]).exists()


def test_limite_de_blocos_protege_contra_download_enorme(tmp_path: Path) -> None:
    store = Store(make_store())
    src = Era5PontoDataSource(str(tmp_path), fetcher=store)
    with pytest.raises(ValueError, match=str(MAX_CHUNKS)):
        src.download(latitude=-22, longitude=-47, start_date="2024-01-01", end_date="2024-03-01",
                     step_hours=1)
    assert store.requested == []  # recusou antes de tocar a rede


@pytest.mark.parametrize(
    "kwargs, trecho",
    [
        ({"variables": ["nao_existe"]}, "não suportada"),
        ({"step_hours": 5}, "step_hours"),
        ({"latitude": 95}, "latitude"),
    ],
)
def test_parametros_invalidos(tmp_path: Path, kwargs, trecho) -> None:
    src = Era5PontoDataSource(str(tmp_path), fetcher=Store(make_store()))
    base = dict(latitude=-22, longitude=-47, start_date="2024-06-01", end_date="2024-06-01")
    with pytest.raises(ValueError, match=trecho):
        src.download(**{**base, **kwargs})


def test_eixo_de_tempo_diferente_do_esperado_para_em_vez_de_devolver_outra_hora(tmp_path: Path) -> None:
    src = Era5PontoDataSource(str(tmp_path), fetcher=Store(make_store(skew_time=True)))
    with pytest.raises(ClimaClientError, match="eixo de tempo"):
        src.download(latitude=-22, longitude=-47, start_date="2024-06-01", end_date="2024-06-01",
                     step_hours=24)
    src = Era5PontoDataSource(str(tmp_path), fetcher=Store(make_store(units="days since 1900-01-01")))
    with pytest.raises(ClimaClientError, match="Unidade de tempo"):
        src.download(latitude=-22, longitude=-47, start_date="2024-06-01", end_date="2024-06-01")
