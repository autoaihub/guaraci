"""Leitor mínimo de uma célula de GeoTIFF em faixas (strips), só com HTTP por faixa de bytes.

Os GeoTIFF do CHIRPS v3 são TIFF clássico, float32, uma linha por faixa, compressão LZW e o IFD no
fim do arquivo. Para um ponto bastam três leituras pequenas (cabeçalho de 8 bytes, o IFD com os
vetores de deslocamento e a faixa da linha), em vez dos 4 a 13 MB do arquivo. Sem GDAL, rasterio
ou tifffile. Arquivos em blocos (tiles), com predictor ou em outro formato falham com mensagem.
"""

from __future__ import annotations

import struct
import zlib
from typing import Callable, Dict, Optional, Tuple

from guaraci.clima.base import ClimaClientError

Fetch = Callable[[str, Optional[Tuple[int, int]]], bytes]

_TYPES = {1: ("B", 1), 2: ("c", 1), 3: ("H", 2), 4: ("I", 4), 6: ("b", 1), 8: ("h", 2),
          9: ("i", 4), 11: ("f", 4), 12: ("d", 8), 16: ("Q", 8)}
_TAIL_BYTES = 65536


def lzw_decode(data: bytes) -> bytes:
    """Descompressão LZW do TIFF (códigos MSB primeiro, mudança antecipada de largura)."""
    out = bytearray()
    table: list = []
    code_size = 9
    bitbuf = 0
    bits = 0
    pos = 0
    prev: Optional[bytes] = None
    total = len(data)

    def reset() -> None:
        nonlocal table, code_size
        table = [bytes((i,)) for i in range(256)] + [b"", b""]
        code_size = 9

    reset()
    while True:
        while bits < code_size:
            if pos >= total:
                return bytes(out)
            bitbuf = (bitbuf << 8) | data[pos]
            pos += 1
            bits += 8
        code = (bitbuf >> (bits - code_size)) & ((1 << code_size) - 1)
        bits -= code_size
        bitbuf &= (1 << bits) - 1
        if code == 257:
            return bytes(out)
        if code == 256:
            reset()
            prev = None
            continue
        if prev is None:
            entry = table[code]
        else:
            if code < len(table):
                entry = table[code]
            elif code == len(table):
                entry = prev + prev[:1]
            else:
                raise ClimaClientError(
                    "Faixa LZW corrompida no GeoTIFF.", category="parse", retryable=False
                )
            table.append(prev + entry[:1])
        out += entry
        prev = entry
        size = len(table)
        if size >= 2047:
            code_size = 12
        elif size >= 1023:
            code_size = 11
        elif size >= 511:
            code_size = 10


class StripGeoTiff:
    """Cabeçalho de um GeoTIFF em faixas, aberto por faixa de bytes."""

    def __init__(self, fetch: Fetch, url: str) -> None:
        self._fetch = fetch
        self.url = url
        head = fetch(url, (0, 7))
        if len(head) < 8 or head[:2] not in (b"II", b"MM"):
            raise ClimaClientError(f"{url} não é um TIFF.", category="parse", retryable=False)
        self._bo = "<" if head[:2] == b"II" else ">"
        if struct.unpack(self._bo + "H", head[2:4])[0] != 42:
            raise ClimaClientError(
                f"{url} é BigTIFF ou formato não suportado.", category="parse", retryable=False
            )
        ifd = struct.unpack(self._bo + "I", head[4:8])[0]
        self._win_start = ifd
        self._win = fetch(url, (ifd, ifd + _TAIL_BYTES - 1))
        self.tags = self._read_ifd()
        self._check()

    # -- leitura do IFD ------------------------------------------------
    def _read_at(self, offset: int, size: int) -> bytes:
        rel = offset - self._win_start
        if 0 <= rel and rel + size <= len(self._win):
            return self._win[rel : rel + size]
        return self._fetch(self.url, (offset, offset + size - 1))

    def _read_ifd(self) -> Dict[int, tuple]:
        bo = self._bo
        count = struct.unpack(bo + "H", self._win[:2])[0]
        tags: Dict[int, tuple] = {}
        for i in range(count):
            entry = self._win[2 + i * 12 : 14 + i * 12]
            tag, typ, n = struct.unpack(bo + "HHI", entry[:8])
            if typ == 5 or typ not in _TYPES:  # racionais e tipos raros não são usados aqui
                continue
            fmt, size = _TYPES[typ]
            if size * n <= 4:
                raw = entry[8 : 8 + size * n]
            else:
                raw = self._read_at(struct.unpack(bo + "I", entry[8:12])[0], size * n)
            if typ == 2:
                tags[tag] = (raw.rstrip(b"\x00").decode("latin-1"),)
            else:
                tags[tag] = struct.unpack(bo + fmt * n, raw)
        return tags

    def _check(self) -> None:
        t = self.tags
        problems = []
        if 324 in t:
            problems.append("blocos (tiles)")
        if t.get(258, (0,))[0] != 32 or t.get(339, (0,))[0] != 3:
            problems.append("amostra que não é float32")
        if t.get(259, (1,))[0] not in (1, 5, 8, 32946):
            problems.append(f"compressão {t.get(259)}")
        if t.get(317, (1,))[0] != 1:
            problems.append("predictor")
        if 273 not in t or 279 not in t or 33550 not in t or 33922 not in t:
            problems.append("tags de faixa ou georreferência ausentes")
        if problems:
            raise ClimaClientError(
                f"GeoTIFF fora do leiaute esperado ({', '.join(problems)}): {self.url}",
                category="parse",
                retryable=False,
            )
        self.width = t[256][0]
        self.height = t[257][0]
        self.rows_per_strip = t.get(278, (self.height,))[0]
        self.res_x, self.res_y = t[33550][0], t[33550][1]
        self.x0, self.y0 = t[33922][3], t[33922][4]

    # -- consulta de ponto ---------------------------------------------
    def cell(self, latitude: float, longitude: float) -> Tuple[int, int]:
        col = int((longitude - self.x0) // self.res_x)
        row = int((self.y0 - latitude) // self.res_y)
        if not (0 <= col < self.width and 0 <= row < self.height):
            raise ValueError(
                f"O ponto ({latitude}, {longitude}) está fora da grade do arquivo "
                f"(longitude {self.x0} a {self.x0 + self.width * self.res_x:.2f}, latitude "
                f"{self.y0 - self.height * self.res_y:.2f} a {self.y0})."
            )
        return row, col

    def center(self, row: int, col: int) -> Tuple[float, float]:
        return (
            round(self.y0 - (row + 0.5) * self.res_y, 6),
            round(self.x0 + (col + 0.5) * self.res_x, 6),
        )

    def value(self, row: int, col: int) -> float:
        import numpy as np

        strip = row // self.rows_per_strip
        offset = self.tags[273][strip]
        length = self.tags[279][strip]
        raw = self._fetch(self.url, (offset, offset + length - 1))
        method = self.tags.get(259, (1,))[0]
        if method == 5:
            raw = lzw_decode(raw)
        elif method in (8, 32946):
            raw = zlib.decompress(raw)
        expected = self.width * self.rows_per_strip * 4
        if len(raw) != expected:
            raise ClimaClientError(
                f"Faixa decodificada com {len(raw)} bytes; esperado {expected} ({self.url}).",
                category="parse",
                retryable=False,
            )
        rows = np.frombuffer(raw, dtype=np.dtype("f4").newbyteorder(self._bo))
        rows = rows.reshape(-1, self.width)
        return float(rows[row - strip * self.rows_per_strip, col])
