"""Módulo de specs ``clima_grade``: schema, validação de parâmetros e degradação sem o extra."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from guaraci.clima.base import ClimaClientError, HttpFetcher, NotFoundError
from guaraci.clima.era5 import Era5PontoDataSource
from guaraci.services.downloads import DownloadService
from guaraci.services.sources import clima_grade

KEYS = ["era5_ponto", "chirps_v3_diario", "chirps_v3_mensal", "openaq_arquivo"]


def _sources():
    return {s.descriptor.source: s for s in clima_grade.build_sources()}


def test_chaves_e_campos_obrigatorios() -> None:
    sources = _sources()
    assert list(sources) == KEYS
    for key in ("era5_ponto", "chirps_v3_diario", "chirps_v3_mensal"):
        required = {p.name for p in sources[key].params_schema() if p.required}
        assert required == {"latitude", "longitude", "start_date", "end_date"}
    required = {p.name for p in sources["openaq_arquivo"].params_schema() if p.required}
    assert required == {"location_ids", "start_date", "end_date"}


def test_validacao_aceita_texto_de_formulario_e_recusa_parametro_desconhecido() -> None:
    sources = _sources()
    sources["era5_ponto"].validate_params(
        {"latitude": " -23.55 ", "longitude": "-46.63", "start_date": "2024-06-01",
         "end_date": "2024-06-02", "variables": "2m_temperature, total_precipitation",
         "step_hours": "6", "timeout": "", "output_format": ""}
    )
    sources["openaq_arquivo"].validate_params(
        {"location_ids": "5243,5277", "start_date": "2017-07-01", "end_date": "2017-07-02"}
    )
    with pytest.raises(Exception, match="nao_existe"):
        sources["chirps_v3_mensal"].validate_params(
            {"latitude": "-23", "longitude": "-46", "start_date": "2024-01-01",
             "end_date": "2024-02-01", "nao_existe": "x"}
        )
    with pytest.raises(Exception):
        sources["era5_ponto"].validate_params(
            {"latitude": "-23", "longitude": "-46", "start_date": "2024-06-01",
             "end_date": "2024-06-02", "variables": ["temperatura"]}
        )


def test_as_quatro_chaves_estao_no_catalogo() -> None:
    existentes = [d.source for d in DownloadService().list_sources()]
    assert set(KEYS) <= set(existentes)
    assert len(existentes) == len(set(existentes))


def test_sem_numcodecs_a_mensagem_pede_o_extra(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "numcodecs", None)  # import vira ImportError
    zarray = {"chunks": [1, 2, 2], "compressor": {"id": "blosc"}, "dtype": "<f4", "shape": [5, 2, 2]}
    meta = {f"{k}/.zarray": {**zarray, "chunks": [2], "shape": [2]} for k in ("latitude", "longitude")}
    meta["time/.zarray"] = {**zarray, "chunks": [5], "shape": [5], "dtype": "<i8"}
    meta["time/.zattrs"] = {"units": "hours since 1900-01-01 00:00:00"}
    for var in ("2m_temperature", "total_precipitation"):
        meta[f"{var}/.zarray"] = zarray
    zmetadata = json.dumps({"metadata": meta}).encode()

    def fetcher(url, byte_range=None):
        return zmetadata if url.endswith(".zmetadata") else b"\x00"

    src = Era5PontoDataSource(str(tmp_path), fetcher=fetcher)
    with pytest.raises(ClimaClientError, match=r"pip install guaraci\[clima\]"):
        src.download(latitude=-22, longitude=-47, start_date="2024-06-01", end_date="2024-06-01")


class _Resposta:
    def __init__(self, body: bytes = b"ok") -> None:
        self._body = body
        self.headers = {}

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None


def _http_error(code: int):
    from urllib.error import HTTPError

    return HTTPError("http://x", code, "erro", {}, None)


def test_http_tenta_de_novo_em_429_e_nao_insiste_em_404(monkeypatch) -> None:
    respostas = [_http_error(429), _http_error(503), _Resposta(b"dados")]
    chamadas = []

    def urlopen(request, timeout):
        chamadas.append(request.get_header("Range"))
        item = respostas.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr("guaraci.clima.base.urlopen", urlopen)
    fetch = HttpFetcher(backoff_seconds=0.0)
    assert fetch("http://x/a", (0, 7)) == b"dados"
    assert chamadas == ["bytes=0-7"] * 3

    respostas.append(_http_error(404))
    with pytest.raises(NotFoundError):
        fetch("http://x/b", None)
    assert len(chamadas) == 4  # 404 não é repetido
