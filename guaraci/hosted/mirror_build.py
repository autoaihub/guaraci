"""Montagem do espelho: baixa do FTP do DATASUS e grava Parquet (zstd) por partição.

Roda numa máquina que alcança o FTP (não no servidor hospedado) e produz a árvore
descrita em :mod:`guaraci.hosted.mirror`. É retomável: partição já gravada, com o
mesmo tamanho na origem, é pulada. Pode rodar uma fonte por processo, em paralelo,
porque o índice é atualizado sob trava.

Uso (ver ``scripts/espelho_montar.py``)::

    python scripts/espelho_montar.py --raiz C:/.../espelho --fontes painel_oncologia
"""

from __future__ import annotations

import asyncio
import codecs
import ftplib
import os
import re
import shutil
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, Sequence, Tuple

import polars as pl

from guaraci.hosted.mirror import (
    INDEX_NAME,
    NATIONAL,
    Partition,
    read_index_file,
    write_index_file,
)

FTP_HOST = "ftp.datasus.gov.br"
SISCAN_CSV_DIR = "/dissemin/publicos/SISCAN/SISCAN"
_CSV_NAME = re.compile(r"^SISCAN_(?P<table>[A-Z_]+)_(?P<year>\d{4})\.csv$")
_ZSTD_LEVEL = 6
_UF_CANDIDATES = ("SG_UF_RESIDENCIA", "SG_UF", "UF", "SG_UF_RES")
# Algumas tabelas do SISCAN (citopatológico de colo) trazem só o código IBGE da UF de residência.
_UF_CODE_COLUMN = "CO_UF_RESIDENCIA"
UF_BY_IBGE = {
    "11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO",
    "21": "MA", "22": "PI", "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL",
    "28": "SE", "29": "BA", "31": "MG", "32": "ES", "33": "RJ", "35": "SP", "41": "PR",
    "42": "SC", "43": "RS", "50": "MS", "51": "MT", "52": "GO", "53": "DF",
}

Log = Callable[[str], None]


def _print(message: str) -> None:
    print(time.strftime("%H:%M:%S"), message, flush=True)


# -- índice sob trava ---------------------------------------------------------


@contextmanager
def index_lock(root: Path, *, wait: float = 120.0) -> Iterator[None]:
    lock = Path(root) / (INDEX_NAME + ".lock")
    deadline = time.monotonic() + wait
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > 300:  # trava abandonada
                    lock.unlink()
                    continue
            except OSError:
                continue
            if time.monotonic() > deadline:
                raise TimeoutError("Trava do índice do espelho ocupada.")
            time.sleep(0.2)
    try:
        yield
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def register(root: Path, partitions: Sequence[Partition], *, replace_scope: bool = False) -> None:
    """Grava as partições no índice. Com ``replace_scope``, tira as outras UFs do mesmo
    (fonte, grupo, ano), que passam a ser as da nova leva (e apaga os arquivos delas)."""
    root = Path(root)
    with index_lock(root):
        current = {p.key: p for p in read_index_file(root / INDEX_NAME)}
        if replace_scope:
            scopes = {(p.source, p.group, p.year) for p in partitions}
            keep = {p.key for p in partitions}
            for key in [k for k in current if k[:3] in scopes and k not in keep]:
                (root / current[key].path).unlink(missing_ok=True)
                del current[key]
        for part in partitions:
            current[part.key] = part
        write_index_file(root / INDEX_NAME, current.values())


def existing(root: Path, source: str) -> Dict[Tuple[str, int, str], Partition]:
    return {
        (p.group, p.year, p.uf): p for p in read_index_file(Path(root) / INDEX_NAME) if p.source == source
    }


@contextmanager
def conversion_slot(root: Path, *, slots: int = 3, poll: float = 5.0) -> Iterator[None]:
    """Limita as conversões de CSV grande que rodam ao mesmo tempo (entre processos).

    Converter um CSV de 2 GB pesa vários GB de memória; com muitos processos baixando em
    paralelo, só ``slots`` convertem de cada vez, e os outros esperam com o arquivo já no disco.
    A trava é de arquivo e some sozinha se o processo morrer.
    """
    folder = Path(root) / ".tmp"
    folder.mkdir(parents=True, exist_ok=True)
    handle = None
    while handle is None:
        for number in range(slots):
            candidate = open(folder / f"_conversao_{number}.lock", "a+b")
            try:
                _try_lock(candidate)
            except OSError:
                candidate.close()
                continue
            handle = candidate
            break
        else:
            time.sleep(poll)
    try:
        yield
    finally:
        _unlock(handle)
        handle.close()


def _try_lock(handle) -> None:  # type: ignore[no-untyped-def]
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(handle) -> None:  # type: ignore[no-untyped-def]
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


# -- gravação -----------------------------------------------------------------


def estimate_csv_bytes(parquet: Path, rows: int) -> int:
    """Tamanho aproximado do CSV equivalente, por amostra das primeiras linhas."""
    if rows <= 0:
        return 0
    sample = pl.read_parquet(parquet, n_rows=20_000)
    if sample.height == 0:
        return 0
    return int(len(sample.write_csv().encode("utf-8")) / sample.height * rows)


def _finish(
    root: Path,
    source: str,
    group: str,
    year: int,
    uf: str,
    produced: Path,
    *,
    src_bytes: int,
    src_name: str,
) -> Partition:
    rel = f"{source}/{group}/{year}/{uf}.parquet"
    final = Path(root) / rel
    final.parent.mkdir(parents=True, exist_ok=True)
    os.replace(produced, final)
    rows = int(pl.scan_parquet(final).select(pl.len()).collect().item())
    return Partition(
        source=source,
        group=group,
        year=year,
        uf=uf,
        path=rel,
        bytes=final.stat().st_size,
        rows=rows,
        csv_est=estimate_csv_bytes(final, rows),
        mirrored_at=date.today().isoformat(),
        src_bytes=src_bytes,
        src_name=src_name,
    )


def merge_to_parquet(files: Sequence[Path], dest: Path) -> None:
    lazy = (
        pl.scan_parquet(files[0])
        if len(files) == 1
        else pl.concat([pl.scan_parquet(f) for f in files], how="diagonal_relaxed")
    )
    lazy.sink_parquet(dest, compression="zstd", compression_level=_ZSTD_LEVEL)


# -- FTP ----------------------------------------------------------------------


def ftp_connect(host: str = FTP_HOST, timeout: float = 120.0) -> ftplib.FTP:
    ftp = ftplib.FTP(host, timeout=timeout)
    ftp.login()
    ftp.set_pasv(True)
    ftp.voidcmd("TYPE I")
    return ftp


def ftp_download(
    remote: str,
    dest: Path,
    *,
    size: Optional[int] = None,
    attempts: int = 8,
    connect: Callable[[], ftplib.FTP] = ftp_connect,
    log: Log = _print,
) -> int:
    """Baixa com retomada (REST); falha só depois de várias quedas seguidas."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    last: Optional[BaseException] = None
    for attempt in range(1, attempts + 1):
        try:
            ftp = connect()
            try:
                total = size if size is not None else ftp.size(remote)
                offset = dest.stat().st_size if dest.exists() else 0
                if total is not None and offset > total:
                    offset = 0
                if total is not None and offset == total:
                    return total
                with open(dest, "ab" if offset else "wb") as handle:
                    ftp.retrbinary(f"RETR {remote}", handle.write, blocksize=1 << 20, rest=offset or None)
            finally:
                try:
                    ftp.close()
                except Exception:  # noqa: BLE001
                    pass
            final = dest.stat().st_size
            if total is not None and final != total:
                raise OSError(f"incompleto: {final} de {total} bytes")
            return final
        except ftplib.error_perm:
            raise
        except (OSError, EOFError, ftplib.Error) as exc:
            last = exc
            log(f"  queda na transferência de {Path(remote).name} (tentativa {attempt}/{attempts}): {exc!r}")
            time.sleep(min(60, 3 * attempt))
    raise OSError(f"Não foi possível baixar {remote}: {last!r}")


# -- siscan_csv ---------------------------------------------------------------


def _head_is_utf8(path: Path) -> bool:
    decoder = codecs.getincrementaldecoder("utf-8")()
    with open(path, "rb") as handle:
        head = handle.read(8 << 20)
    try:
        decoder.decode(head, final=False)
        return True
    except UnicodeDecodeError:
        return False


def _wide_encoding(path: Path) -> Optional[str]:
    """UTF-16 ou UTF-32, por BOM ou pelo padrão de bytes nulos; ``None`` para texto de 8 bits.

    O SISCAN_CITO_COLO_PACNT_2015.csv do DATASUS está em UTF-32 (little endian, sem BOM): cada
    caractere ocupa quatro bytes, e lido como cp1252 viraria lixo.
    """
    with open(path, "rb") as handle:
        head = handle.read(64)
    if head.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return "utf-32"
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    if len(head) >= 8 and head[1:4] == b"\x00\x00\x00" and head[5:8] == b"\x00\x00\x00":
        return "utf-32-le"
    if len(head) >= 8 and head[1] == 0 and head[3] == 0 and head[5] == 0 and head[0] != 0:
        return "utf-16-le"
    return None


def _transcode_to_utf8(path: Path, encoding: str, work: Path) -> Path:
    out = work / (path.stem + ".utf8.csv")
    decoder = codecs.getincrementaldecoder(encoding)(errors="replace")
    with open(path, "rb") as src, open(out, "wb") as dst:
        while True:
            chunk = src.read(16 << 20)
            text = decoder.decode(chunk, final=not chunk)
            if text:
                dst.write(text.encode("utf-8"))
            if not chunk:
                break
    return out


def _uf_column(columns: Sequence[str]) -> Optional[str]:
    for name in _UF_CANDIDATES:
        if name in columns:
            return name
    for name in columns:
        if name.startswith("SG_UF"):
            return name
    return None


def _sniff_delimiter(header_line: str) -> str:
    """Separador do cabeçalho: o candidato que mais aparece fora de aspas.

    O SISCAN publica em ``;``, mas o SISCAN_MAMOGRAFIA_2013.csv vem separado por vírgula.
    """

    def outside_quotes(char: str) -> int:
        inside, count = False, 0
        for current in header_line:
            if current == '"':
                inside = not inside
            elif current == char and not inside:
                count += 1
        return count

    best = max(";,\t|", key=outside_quotes)
    return best if outside_quotes(best) > 0 else ";"


class _UfWriters:
    """Um ParquetWriter por UF, com buffer pequeno: a memória não cresce com o tamanho do CSV."""

    FLUSH_BYTES = 32 << 20

    def __init__(self, schema, work: Path, tag: str) -> None:  # type: ignore[no-untyped-def]
        self.schema, self.work, self.tag = schema, work, tag
        self._writers: Dict[str, object] = {}
        self._buffers: Dict[str, list] = {}
        self._sizes: Dict[str, int] = {}

    def path(self, uf: str) -> Path:
        return self.work / f"{self.tag}_{uf}.parquet"

    def add(self, uf: str, batch) -> None:  # type: ignore[no-untyped-def]
        self._buffers.setdefault(uf, []).append(batch)
        self._sizes[uf] = self._sizes.get(uf, 0) + batch.nbytes
        if self._sizes[uf] >= self.FLUSH_BYTES:
            self._flush(uf)

    def _flush(self, uf: str) -> None:
        import pyarrow as pa
        import pyarrow.parquet as pq

        batches = self._buffers.pop(uf, [])
        self._sizes[uf] = 0
        if not batches:
            return
        if uf not in self._writers:
            self._writers[uf] = pq.ParquetWriter(
                self.path(uf), self.schema, compression="zstd", compression_level=_ZSTD_LEVEL
            )
        self._writers[uf].write_table(pa.Table.from_batches(batches, schema=self.schema))  # type: ignore[attr-defined]

    def close(self) -> List[str]:
        for uf in list(self._buffers):
            self._flush(uf)
        for writer in self._writers.values():
            writer.close()  # type: ignore[attr-defined]
        return sorted(self._writers)


def _convert_csv(csv_path: Path, work: Path, tag: str, encoding: str, log: Log) -> Tuple[List[str], "_UfWriters", Optional[str]]:
    """Lê o CSV em blocos e grava um Parquet por UF. Todas as colunas ficam como texto."""
    import csv as _csv

    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.csv as pcsv

    with open(csv_path, "r", encoding="utf-8" if encoding == "utf8" else encoding, errors="replace", newline="") as handle:
        first_line = handle.readline()
    delimiter = _sniff_delimiter(first_line)
    if delimiter != ";":
        log(f"  {csv_path.name}: separador '{delimiter}' (o padrão do SISCAN é ';')")
    header = next(_csv.reader([first_line], delimiter=delimiter, quotechar='"'))
    names = [name.lstrip("﻿") for name in header]
    schema = pa.schema([(name, pa.string()) for name in names])
    ufcol = _uf_column(names)
    by_code = ufcol is None and _UF_CODE_COLUMN in names
    if by_code:
        ufcol = _UF_CODE_COLUMN
    skipped = {"rows": 0}

    def on_invalid(row):  # type: ignore[no-untyped-def]
        skipped["rows"] += 1
        return "skip"

    reader = pcsv.open_csv(
        csv_path,
        read_options=pcsv.ReadOptions(block_size=32 << 20, encoding=encoding),
        parse_options=pcsv.ParseOptions(
            delimiter=delimiter,
            quote_char='"',
            invalid_row_handler=on_invalid,
            newlines_in_values=True,  # há campo de texto com quebra de linha entre aspas
        ),
        convert_options=pcsv.ConvertOptions(
            column_types={name: pa.string() for name in names},
            null_values=[""],
            strings_can_be_null=True,
            quoted_strings_can_be_null=False,  # "" entre aspas segue texto vazio, como na leitura do polars
        ),
    )
    writers = _UfWriters(schema, work, tag)
    codes = pa.array(list(UF_BY_IBGE))
    siglas = pa.array(list(UF_BY_IBGE.values()))
    for batch in reader:
        if batch.num_rows == 0:
            continue
        if ufcol is None:
            writers.add(NATIONAL, batch)
            continue
        key = pc.utf8_upper(pc.utf8_trim_whitespace(batch.column(ufcol)))
        if by_code:
            key = pc.replace_substring_regex(key, r"\.0+$", "")
            position = pc.index_in(key, value_set=codes)
            key = pc.take(siglas, position)  # código desconhecido ou vazio vira nulo
        else:
            key = pc.if_else(pc.match_substring_regex(key, r"^[A-Z]{2}$"), key, pa.scalar(None, pa.string()))
        key = pc.fill_null(key, "XX")
        for uf in pc.unique(key).to_pylist():
            writers.add(uf, batch.filter(pc.equal(key, uf)))
    note = None
    if skipped["rows"]:
        note = f"{skipped['rows']} linhas fora do formato (colunas a mais ou a menos) foram descartadas"
        log("  aviso: " + note)
    return writers.close(), writers, note


def csv_to_partitions(
    csv_path: Path, root: Path, source: str, group: str, year: int, work: Path, *, src_bytes: int, log: Log = _print
) -> List[Partition]:
    """CSV de uma tabela e ano -> um Parquet por UF de residência (todas as colunas como texto).

    A leitura é em blocos (pyarrow), por isso a memória não depende do tamanho do arquivo:
    um CSV de 2 GB não passa de algumas centenas de MB. UF vem da sigla da coluna
    ``SG_UF_RESIDENCIA`` ou, nas tabelas que só trazem o código, do código IBGE
    ``CO_UF_RESIDENCIA``; valor vazio ou desconhecido vai para ``XX``. Sem coluna de UF,
    a partição é única (``BR``).
    """
    work.mkdir(parents=True, exist_ok=True)
    for leftover in work.glob("*.parquet"):  # sobra de uma tentativa que caiu
        leftover.unlink(missing_ok=True)
    tag = f"{group}_{year}"
    wide = _wide_encoding(csv_path)
    if wide is not None:
        log(f"  {csv_path.name}: o arquivo está em {wide.upper()}; convertendo para UTF-8 antes de ler")
        csv_path = _transcode_to_utf8(csv_path, wide, work)
    try:
        ufs, _, _ = _convert_csv(csv_path, work, tag, "utf8" if _head_is_utf8(csv_path) else "cp1252", log)
    except (UnicodeDecodeError, OSError, ValueError) as exc:
        if not _head_is_utf8(csv_path) or not ("utf" in str(exc).lower() or isinstance(exc, UnicodeDecodeError)):
            raise
        # O começo era UTF-8, mas o resto não: recomeça lendo como cp1252.
        log(f"  {csv_path.name}: UTF-8 falhou no meio do arquivo ({exc!r}); lendo como cp1252")
        for leftover in work.glob("*.parquet"):
            leftover.unlink(missing_ok=True)
        ufs, _, _ = _convert_csv(csv_path, work, tag, "cp1252", log)
    parts: List[Partition] = []
    for uf in ufs:
        parts.append(
            _finish(
                root,
                source,
                group,
                year,
                uf,
                work / f"{tag}_{uf}.parquet",
                src_bytes=src_bytes,
                src_name=csv_path.name.replace(".utf8.csv", ".csv"),
            )
        )
    return parts


def list_siscan_csv(connect: Callable[[], ftplib.FTP] = ftp_connect) -> List[Tuple[str, int, str, int]]:
    """(tabela, ano, nome, bytes) de cada CSV publicado."""
    ftp = connect()
    try:
        names = [Path(n).name for n in ftp.nlst(SISCAN_CSV_DIR)]
        found: List[Tuple[str, int, str, int]] = []
        for name in sorted(names):
            match = _CSV_NAME.match(name)
            if match:
                found.append((match["table"], int(match["year"]), name, int(ftp.size(f"{SISCAN_CSV_DIR}/{name}") or 0)))
        return found
    finally:
        ftp.close()


def build_siscan_csv(
    root: Path,
    *,
    tables: Optional[Sequence[str]] = None,
    years: Optional[Sequence[int]] = None,
    force: bool = False,
    connect: Callable[[], ftplib.FTP] = ftp_connect,
    log: Log = _print,
) -> None:
    root = Path(root)
    done = existing(root, "siscan_csv")
    wanted_tables = {t.upper() for t in tables} if tables else None
    wanted_years = set(years) if years else None
    items = [
        item
        for item in list_siscan_csv(connect)
        if (wanted_tables is None or item[0] in wanted_tables) and (wanted_years is None or item[1] in wanted_years)
    ]
    log(f"siscan_csv: {len(items)} arquivos na origem, {sum(i[3] for i in items) / 1e9:.1f} GB em CSV")
    for table, year, name, size in items:
        current = [p for (g, y, _), p in done.items() if g == table and y == year]
        if current and not force and all(p.src_bytes == size for p in current):
            log(f"  {name}: já na cópia, pulando")
            continue
        # O CSV baixado fica no disco até a conversão dar certo: uma queda na conversão
        # não obriga a baixar de novo (ftp_download retoma ou reconhece o arquivo inteiro).
        work = root / ".tmp" / f"siscan_csv_{table}_{year}"
        work.mkdir(parents=True, exist_ok=True)
        try:
            log(f"  {name}: baixando {size / 1e6:.0f} MB")
            csv_path = work / name
            ftp_download(f"{SISCAN_CSV_DIR}/{name}", csv_path, size=size, connect=connect, log=log)
            with conversion_slot(root):
                log(f"  {name}: convertendo")
                parts = csv_to_partitions(csv_path, root, "siscan_csv", table, year, work, src_bytes=size, log=log)
            register(root, parts, replace_scope=True)
            log(
                f"  {name}: {len(parts)} UFs, {sum(p.rows for p in parts)} linhas, "
                f"{sum(p.bytes for p in parts) / 1e6:.1f} MB em Parquet"
            )
            shutil.rmtree(work, ignore_errors=True)
        except Exception as exc:  # noqa: BLE001 - um arquivo ruim não derruba o resto
            log(f"  {name}: FALHOU ({exc!r}); o CSV fica no disco e a próxima rodada retoma daqui")


# -- fontes em DBC (siscan, painel_oncologia, sim) ----------------------------


def _partition_key(record) -> Tuple[str, int, str]:  # type: ignore[no-untyped-def]
    return (record.group, record.year, (record.state or NATIONAL).upper())


async def _build_dbc(
    root: Path,
    source: str,
    *,
    years: Sequence[int],
    groups: Optional[Sequence[str]],
    states: Optional[Sequence[str]],
    force: bool,
    log: Log,
) -> None:
    from guaraci.datasus.ftp import dbc
    from guaraci.datasus.ftp import specs as ftp_specs
    from guaraci.datasus.ftp.client import DatasusFtpClient
    from guaraci.datasus.ftp.discovery import discover_sim, discover_spec

    dbc.ensure_available()
    done = existing(root, source)
    async with DatasusFtpClient() as client:
        if source == "sim":
            records = await discover_sim(client, years=years, groups=groups, states=states, fetch_sizes=True)
        else:
            records = await discover_spec(
                client, ftp_specs.get_spec(source), years=years, groups=groups, states=states, fetch_sizes=True
            )
        buckets: Dict[Tuple[str, int, str], list] = {}
        for record in records:
            buckets.setdefault(_partition_key(record), []).append(record)
        log(
            f"{source}: {len(records)} arquivos DBC em {len(buckets)} partições, "
            f"{sum(r.size or 0 for r in records) / 1e9:.2f} GB na origem"
        )
        for number, key in enumerate(sorted(buckets), start=1):
            group, year, uf = key
            recs = sorted(buckets[key], key=lambda r: (r.month or 0, r.basename))
            src_bytes = sum(int(r.size or 0) for r in recs)
            prior = done.get(key)
            if prior is not None and not force and prior.src_bytes == src_bytes:
                continue
            work = root / ".tmp" / f"{source}_{group}_{year}_{uf}"
            shutil.rmtree(work, ignore_errors=True)
            work.mkdir(parents=True)
            try:
                parquet_parts: List[Path] = []
                for rec in recs:
                    dbc_path = work / rec.basename
                    await client.download(rec.path, dbc_path)
                    part = work / f"{Path(rec.basename).stem}.parquet"
                    await asyncio.to_thread(dbc.decode_to_parquet, dbc_path, part)
                    dbc_path.unlink(missing_ok=True)
                    parquet_parts.append(part)
                produced = work / "final.parquet"
                await asyncio.to_thread(merge_to_parquet, parquet_parts, produced)
                prelim = "[prelim] " if any(getattr(r, "preliminary", False) for r in recs) else ""
                part_info = await asyncio.to_thread(
                    _finish,
                    root,
                    source,
                    group,
                    year,
                    uf,
                    produced,
                    src_bytes=src_bytes,
                    src_name=prelim + ",".join(r.basename for r in recs)[:300],
                )
                await asyncio.to_thread(register, root, [part_info])
                log(
                    f"  [{number}/{len(buckets)}] {group} {year} {uf}: {part_info.rows} linhas, "
                    f"{part_info.bytes / 1e6:.1f} MB (origem {src_bytes / 1e6:.1f} MB)"
                )
            except Exception as exc:  # noqa: BLE001 - uma partição ruim não para as outras
                log(f"  [{number}/{len(buckets)}] {group} {year} {uf}: FALHOU ({exc!r}); fica para a próxima rodada")
            finally:
                shutil.rmtree(work, ignore_errors=True)


def build_dbc_source(
    root: Path,
    source: str,
    *,
    years: Sequence[int],
    groups: Optional[Sequence[str]] = None,
    states: Optional[Sequence[str]] = None,
    force: bool = False,
    log: Log = _print,
) -> None:
    asyncio.run(_build_dbc(Path(root), source, years=years, groups=groups, states=states, force=force, log=log))


# -- relatório ----------------------------------------------------------------


def size_report(root: Path) -> Dict[str, Dict[str, object]]:
    """Tamanhos por fonte, lidos do índice (sem varrer a árvore)."""
    report: Dict[str, Dict[str, object]] = {}
    seen_origin: set = set()
    for part in read_index_file(Path(root) / INDEX_NAME):
        block = report.setdefault(
            part.source,
            {"partitions": 0, "parquet_bytes": 0, "csv_est_bytes": 0, "src_bytes": 0, "rows": 0, "years": set()},
        )
        block["partitions"] += 1  # type: ignore[operator]
        block["parquet_bytes"] += part.bytes  # type: ignore[operator]
        block["csv_est_bytes"] += part.csv_est  # type: ignore[operator]
        # Um CSV da origem vira várias UFs: o tamanho dele conta uma vez só.
        origin = (part.source, part.group, part.year, part.src_name if part.source == "siscan_csv" else part.path)
        if origin not in seen_origin:
            seen_origin.add(origin)
            block["src_bytes"] += part.src_bytes  # type: ignore[operator]
        block["rows"] += part.rows  # type: ignore[operator]
        block["years"].add(part.year)  # type: ignore[union-attr]
    for block in report.values():
        years = sorted(block.pop("years"))  # type: ignore[arg-type]
        block["years"] = f"{years[0]}-{years[-1]}" if years else ""
    return report


README = """Espelho do Guaraci (dados de cancer)

Arvore: <fonte>/<grupo>/<ano>/<UF>.parquet  (Parquet, zstd). UF = BR quando a origem e nacional.
  siscan_csv        grupo = tabela (MAMOGRAFIA, CITO_COLO, ...), colunas todas como texto, como no CSV.
  siscan            grupo = CC (colo) ou CM (mama), 2006-2015, meses juntos por UF e ano.
  painel_oncologia  grupo = PO, UF = BR.
  sim               grupo = CID10, DORES por UF de residencia.
_indice.json lista as particoes (bytes, linhas, data da copia, tamanho na origem).
Documentacao: docs/hospedado-espelho.md do repositorio guaraci.
"""


def write_readme(root: Path) -> None:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    (root / "LEIA-ME.txt").write_text(README, encoding="utf-8")
