"""OpenAQ (arquivo público no S3), sem rede: listagem XML paginada, CSV por estação e dia.

O que vale teste: o arquivo não tem índice de estações (id obrigatório), a janela de datas é
aplicada sobre os nomes dos arquivos, a listagem paginada não perde página, e o filtro de
parâmetro não derruba as demais linhas por engano.
"""

from __future__ import annotations

import gzip
from pathlib import Path
from typing import Dict, Optional, Tuple

import pytest

from guaraci.clima.base import NotFoundError
from guaraci.clima.openaq import BUCKET_URL, OpenAqArquivoDataSource

HEADER = '"location_id","sensors_id","location","datetime","lat","lon","parameter","units","value"\n'


def _csv(location: int, day: str, rows) -> bytes:
    lines = "".join(
        f'{location},{sensor},"Pinheiros-{location}","{day}T{hour:02d}:00:00-03:00",-23.56,-46.70,'
        f'"{param}","µg/m³",{value}\n'
        for sensor, param, hour, value in rows
    )
    return gzip.compress((HEADER + lines).encode("utf-8"))


def _key(location: int, day: str) -> str:
    y, m, d = day.split("-")
    return f"records/csv.gz/locationid={location}/year={y}/month={m}/location-{location}-{y}{m}{d}.csv.gz"


class Bucket:
    def __init__(self, files: Dict[str, bytes], page_size: int = 1000) -> None:
        self.files = files
        self.page_size = page_size
        self.listings = 0

    def __call__(self, url: str, byte_range: Optional[Tuple[int, int]] = None) -> bytes:
        from urllib.parse import parse_qs, unquote, urlparse

        parsed = urlparse(url)
        if parsed.query:
            q = parse_qs(parsed.query)
            self.listings += 1
            keys = sorted(k for k in self.files if k.startswith(q["prefix"][0]))
            start = int(q["continuation-token"][0]) if "continuation-token" in q else 0
            page = keys[start : start + self.page_size]
            more = start + self.page_size < len(keys)
            body = "".join(f"<Contents><Key>{k}</Key></Contents>" for k in page)
            token = f"<NextContinuationToken>{start + self.page_size}</NextContinuationToken>" if more else ""
            return (
                '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                f"<IsTruncated>{'true' if more else 'false'}</IsTruncated>{token}{body}"
                "</ListBucketResult>"
            ).encode()
        key = unquote(parsed.path.lstrip("/"))
        if key not in self.files:
            raise NotFoundError("404", category="configuration", retryable=False)
        return self.files[key]


def _files() -> Dict[str, bytes]:
    return {
        _key(5243, "2017-07-01"): _csv(5243, "2017-07-01", [(1, "pm10", 1, 83.0), (2, "o3", 1, 12.5)]),
        _key(5243, "2017-07-02"): _csv(5243, "2017-07-02", [(1, "pm10", 1, 70.0)]),
        _key(5243, "2017-07-05"): _csv(5243, "2017-07-05", [(1, "pm10", 1, 99.0)]),
        _key(5277, "2017-07-01"): _csv(5277, "2017-07-01", [(3, "pm25", 1, 20.0)]),
        _key(5243, "2017-08-01"): _csv(5243, "2017-08-01", [(1, "pm10", 1, 55.0)]),
    }


def test_janela_de_datas_vale_sobre_os_arquivos_e_atravessa_meses(tmp_path: Path) -> None:
    src = OpenAqArquivoDataSource(str(tmp_path), fetcher=Bucket(_files()))
    r = src.download(location_ids=["5243"], start_date="2017-07-02", end_date="2017-08-01")
    frame = src.load_dataframe()
    assert sorted(frame["value"].to_list()) == [55.0, 70.0, 99.0]
    assert r["files_read"] == 3
    assert frame["location_id"].dtype.is_integer() and frame["lat"].dtype.is_float()


def test_varias_estacoes_e_filtro_de_parametro(tmp_path: Path) -> None:
    src = OpenAqArquivoDataSource(str(tmp_path), fetcher=Bucket(_files()))
    src.download(location_ids="5243, 5277", start_date="2017-07-01", end_date="2017-07-01",
                 parameters=["PM25", "o3"])
    frame = src.load_dataframe()
    assert sorted(frame["parameter"].to_list()) == ["o3", "pm25"]
    assert set(frame["location_id"].to_list()) == {5243, 5277}


def test_listagem_paginada_nao_perde_arquivo(tmp_path: Path) -> None:
    bucket = Bucket(_files(), page_size=1)
    src = OpenAqArquivoDataSource(str(tmp_path), fetcher=bucket)
    src.download(location_ids=["5243"], start_date="2017-07-01", end_date="2017-07-31")
    assert src.load_dataframe().height == 4
    assert bucket.listings == 3  # 3 arquivos de julho, uma página cada, mais a página vazia final


def test_sem_estacao_ou_estacao_sem_dado(tmp_path: Path) -> None:
    src = OpenAqArquivoDataSource(str(tmp_path), fetcher=Bucket(_files()))
    with pytest.raises(ValueError, match="location_ids"):
        src.download(location_ids=[], start_date="2017-07-01", end_date="2017-07-02")
    with pytest.raises(ValueError, match="inválido"):
        src.download(location_ids=["Pinheiros"], start_date="2017-07-01", end_date="2017-07-02")
    r = src.download(location_ids=["999"], start_date="2017-07-01", end_date="2017-07-02")
    assert r["documents_found"] == 0
    assert "Nenhum arquivo" in str(r["export_warning"])


def test_limite_de_arquivos(tmp_path: Path) -> None:
    src = OpenAqArquivoDataSource(str(tmp_path), fetcher=Bucket({}))
    with pytest.raises(ValueError, match="limite"):
        src.download(location_ids=[str(i) for i in range(30)], start_date="2017-01-01",
                     end_date="2017-12-31")


def test_url_base_padrao() -> None:
    assert BUCKET_URL.startswith("https://openaq-data-archive")
