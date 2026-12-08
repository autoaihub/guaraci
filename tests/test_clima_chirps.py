"""CHIRPS v3 por ponto (GeoTIFF em faixas lido por Range), sem rede.

O que vale teste aqui produziria número plausível e errado: LZW com a largura do código mudando
no meio da faixa, célula deslocada em uma linha ou coluna, valor de sem-dado (-9999) virando
precipitação, e data ainda não publicada derrubando a coleta inteira.
"""

from __future__ import annotations

import random
import struct
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np
import pytest

from guaraci.clima._tiff import StripGeoTiff, lzw_decode
from guaraci.clima.base import ClimaClientError, NotFoundError
from guaraci.clima.chirps import BASE_URL, ChirpsV3DiarioDataSource, ChirpsV3MensalDataSource


def lzw_encode(data: bytes) -> bytes:
    """Codificador LZW do TIFF (mudança antecipada), escrito aqui só para ida e volta."""
    table = {bytes((i,)): i for i in range(256)}
    nxt, size = 258, 9
    bits = ""
    out = bytearray()

    def emit(code: int) -> None:
        nonlocal bits
        bits += format(code, f"0{size}b")
        while len(bits) >= 8:
            out.append(int(bits[:8], 2))
            bits = bits[8:]

    emit(256)
    w = b""
    for byte in data:
        wc = w + bytes((byte,))
        if wc in table:
            w = wc
            continue
        emit(table[w])
        table[wc] = nxt
        nxt += 1
        if nxt > 4093:
            emit(256)
            table = {bytes((i,)): i for i in range(256)}
            nxt, size = 258, 9
        elif nxt > (1 << size) - 1:
            size += 1
        w = bytes((byte,))
    if w:
        emit(table[w])
    emit(257)
    if bits:
        out.append(int(bits.ljust(8, "0"), 2))
    return bytes(out)


def build_tiff(grid: np.ndarray, *, x0=-180.0, y0=60.0, res=0.05, compression=5) -> bytes:
    """TIFF clássico, float32, uma linha por faixa, vetores antes do IFD (que fica no fim)."""
    height, width = grid.shape
    body = bytearray(b"II*\x00\x00\x00\x00\x00")
    strips = []
    for row in grid.astype("<f4"):
        raw = row.tobytes()
        packed = lzw_encode(raw) if compression == 5 else raw
        strips.append((len(body), len(packed)))
        body += packed
    offsets_at = len(body)
    body += struct.pack(f"<{height}I", *[s[0] for s in strips])
    counts_at = len(body)
    body += struct.pack(f"<{height}I", *[s[1] for s in strips])
    scale_at = len(body)
    body += struct.pack("<3d", res, res, 0.0)
    tie_at = len(body)
    body += struct.pack("<6d", 0.0, 0.0, 0.0, x0, y0, 0.0)
    entries = [
        (256, 3, 1, width), (257, 3, 1, height), (258, 3, 1, 32), (259, 3, 1, compression),
        (273, 4, height, offsets_at), (278, 3, 1, 1), (279, 4, height, counts_at),
        (339, 3, 1, 3), (33550, 12, 3, scale_at), (33922, 12, 6, tie_at),
    ]
    ifd_at = len(body)
    body += struct.pack("<H", len(entries))
    for tag, typ, count, value in entries:
        body += struct.pack("<HHII", tag, typ, count, value)
    body += struct.pack("<I", 0)
    body[4:8] = struct.pack("<I", ifd_at)
    return bytes(body)


class FakeServer:
    """Serve bytes por URL com ``Range``; URL desconhecida dá 404."""

    def __init__(self, files: Dict[str, bytes]) -> None:
        self.files = files
        self.calls = []

    def __call__(self, url: str, byte_range: Optional[Tuple[int, int]] = None) -> bytes:
        self.calls.append((url, byte_range))
        if url not in self.files:
            raise NotFoundError("404", category="configuration", retryable=False)
        data = self.files[url]
        if byte_range is None:
            return data
        return data[byte_range[0] : byte_range[1] + 1]


def _grid(width=12, height=8) -> np.ndarray:
    return (np.arange(height * width, dtype="f4").reshape(height, width)) / 4.0


def test_lzw_ida_e_volta_atravessando_as_trocas_de_largura() -> None:
    rng = random.Random(7)
    texto = bytes(rng.choice(b"abcdefgh") for _ in range(9000))
    sem_repeticao = bytes(rng.randrange(256) for _ in range(6000))
    for dado in (texto, sem_repeticao, b"\x00" * 30000, b"a"):
        assert lzw_decode(lzw_encode(dado)) == dado


def test_ponto_cai_na_linha_e_coluna_certas_e_o_centro_da_celula_e_devolvido() -> None:
    grid = _grid()
    url = "http://x/a.tif"
    tiff = StripGeoTiff(FakeServer({url: build_tiff(grid, x0=-50.0, y0=-20.0)}), url)
    # latitude -20.12 fica na linha 2 (0,10 a 0,15 abaixo do topo), longitude -49.62 na coluna 7
    row, col = tiff.cell(-20.12, -49.62)
    assert (row, col) == (2, 7)
    assert tiff.value(row, col) == pytest.approx(grid[2, 7])
    assert tiff.center(row, col) == (pytest.approx(-20.125), pytest.approx(-49.625))
    with pytest.raises(ValueError, match="fora da grade"):
        tiff.cell(-21.0, -49.62)


def test_a_leitura_nao_baixa_o_arquivo_inteiro() -> None:
    grid = _grid(width=400, height=40)
    data = build_tiff(grid)
    url = "http://x/a.tif"
    server = FakeServer({url: data})
    tiff = StripGeoTiff(server, url)
    tiff.value(*tiff.cell(59.9, -179.9))
    assert all(rng is not None for _, rng in server.calls)
    lido = sum(fim - ini + 1 for _, (ini, fim) in server.calls)
    assert lido < len(data) // 2 + 70000  # cabeçalho, janela do IFD (até 64 KB) e uma faixa


def test_tiff_em_blocos_ou_bigtiff_falha_com_mensagem() -> None:
    url = "http://x/a.tif"
    big = b"II+\x00\x08\x00\x00\x00" + b"\x00" * 100
    with pytest.raises(ClimaClientError, match="BigTIFF"):
        StripGeoTiff(FakeServer({url: big}), url)
    with pytest.raises(ClimaClientError, match="não é um TIFF"):
        StripGeoTiff(FakeServer({url: b"<html>429</html>"}), url)


def _diario(tmp_path: Path, files: Dict[str, bytes]) -> ChirpsV3DiarioDataSource:
    return ChirpsV3DiarioDataSource(
        str(tmp_path), fetcher=FakeServer(files), sleep=lambda _s: None
    )


def _url_dia(kind: str, ano: int, mes: int, dia: int) -> str:
    return f"{BASE_URL}/daily/final/{kind}/{ano}/chirps-v3.0.{kind}.{ano}.{mes:02d}.{dia:02d}.tif"


def test_diario_le_o_ponto_converte_sem_dado_em_nulo_e_conta_dia_ausente(tmp_path: Path) -> None:
    g1 = np.full((6, 10), 1.5, dtype="f4")
    g1[3, 4] = 7.25  # -22,x e -45,x conforme a origem
    g2 = g1.copy()
    g2[3, 4] = -9999.0
    files = {
        _url_dia("rnl", 2024, 1, 1): build_tiff(g1, x0=-46.0, y0=-22.0),
        _url_dia("rnl", 2024, 1, 2): build_tiff(g2, x0=-46.0, y0=-22.0),
        # 2024-01-03 não existe: ainda não publicado
    }
    src = _diario(tmp_path, files)
    r = src.download(
        latitude="-22.17", longitude="-45.78", start_date="2024-01-01", end_date="2024-01-03",
        output_format="csv",
    )
    frame = src.load_dataframe()
    assert frame["date"].to_list() == ["2024-01-01", "2024-01-02"]
    assert frame["precipitation"].to_list() == [7.25, None]
    assert r["failed_count"] == 1
    assert "2024-01-03" in str(r["export_warning"])
    assert Path(r["exported_files"][0]).exists()


def test_diario_valida_janela_latitude_e_versao(tmp_path: Path) -> None:
    src = _diario(tmp_path, {})
    base = dict(latitude="-22", longitude="-45")
    with pytest.raises(ValueError, match="60"):
        src.download(latitude="-75", longitude="-45", start_date="2024-01-01", end_date="2024-01-02")
    with pytest.raises(ValueError, match="1998"):
        src.download(**base, start_date="1990-01-01", end_date="1990-01-02", disaggregation="sat")
    with pytest.raises(ValueError, match="366"):
        src.download(**base, start_date="2020-01-01", end_date="2021-06-01")
    with pytest.raises(ValueError, match="disaggregation"):
        src.download(**base, start_date="2024-01-01", end_date="2024-01-02", disaggregation="x")


def test_mensal_percorre_os_meses_e_vira_o_ano(tmp_path: Path) -> None:
    g = np.full((6, 10), 3.0, dtype="f4")
    files = {
        f"{BASE_URL}/monthly/global/tifs/chirps-v3.0.{a}.{m:02d}.tif": build_tiff(
            g + m, x0=-46.0, y0=-22.0
        )
        for a, m in ((2023, 12), (2024, 1))
    }
    src = ChirpsV3MensalDataSource(str(tmp_path), fetcher=FakeServer(files), sleep=lambda _s: None)
    src.download(latitude="-22.17", longitude="-45.78", start_date="2023-12-15", end_date="2024-01-02")
    frame = src.load_dataframe()
    assert frame.select("year", "month", "days_in_month", "precipitation").rows() == [
        (2023, 12, 31, 15.0),
        (2024, 1, 31, 4.0),
    ]
