"""Espelho local dos dados de câncer servidos pelo Guaraci hospedado.

O servidor hospedado não alcança o FTP do DATASUS (porta 21 fechada), então
as fontes ``siscan_csv``, ``siscan``, ``painel_oncologia`` e ``sim`` ficam
"Indisponíveis agora". O espelho é uma cópia em Parquet (zstd), montada fora do
servidor por ``scripts/espelho_montar.py`` e enviada por ``scripts/espelho_enviar.py``,
da qual o job copia as partições pedidas sem ir à origem.

Árvore (estável, também lida por outros projetos)::

    <raiz>/<fonte>/<grupo>/<ano>/<UF>.parquet
    <raiz>/_indice.json

``grupo`` é a tabela (``siscan_csv``: ``MAMOGRAFIA``), o grupo de arquivos do
DATASUS (``siscan``: ``CC`` e ``CM``; ``sim``: ``CID10``) ou ``PO`` (painel de
oncologia). ``UF`` é a sigla, ``BR`` para o que a origem publica nacional.

A consulta de disponibilidade lê só o índice (um arquivo JSON, relido quando
muda), nunca varre a árvore. A partição é a menor unidade servida: filtro mais
fino que fonte, grupo, ano e UF não é aplicado na cópia.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import polars as pl

from guaraci.core.results import JobResult

INDEX_NAME = "_indice.json"
INDEX_VERSION = 1
NATIONAL = "BR"
FORMATS = ("csv", "parquet")


class MirrorRefused(ValueError):
    """O espelho não atende este pedido (filtro mais fino que a partição, formato, nada coberto)."""


@dataclass(frozen=True)
class Partition:
    source: str
    group: str
    year: int
    uf: str
    path: str  # relativo à raiz do espelho, com "/"
    bytes: int
    rows: int
    csv_est: int  # tamanho estimado do CSV equivalente
    mirrored_at: str  # AAAA-MM-DD
    src_bytes: int = 0  # tamanho do(s) arquivo(s) de origem, para saber se mudou
    src_name: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, item: Dict[str, Any]) -> "Partition":
        fields = cls.__dataclass_fields__
        return cls(**{key: item[key] for key in fields if key in item})

    @property
    def key(self) -> Tuple[str, str, int, str]:
        return (self.source, self.group, self.year, self.uf)


# -- índice -------------------------------------------------------------------


def parse_index(text: str) -> List[Partition]:
    raw = json.loads(text)
    items: List[Partition] = []
    for source, block in (raw.get("sources") or {}).items():
        for entry in block.get("partitions") or []:
            items.append(Partition.from_dict({"source": source, **entry}))
    return items


def read_index_file(path: Path) -> List[Partition]:
    if not path.is_file():
        return []
    return parse_index(path.read_text(encoding="utf-8"))


def dump_index(partitions: Iterable[Partition]) -> str:
    sources: Dict[str, Dict[str, Any]] = {}
    for part in sorted(partitions, key=lambda p: (p.source, p.group, p.year, p.uf)):
        entry = part.to_dict()
        entry.pop("source")
        sources.setdefault(part.source, {"partitions": []})["partitions"].append(entry)
    payload = {
        "version": INDEX_VERSION,
        "format": "parquet-zstd",
        "generated_at": date.today().isoformat(),
        "sources": sources,
    }
    return json.dumps(payload, ensure_ascii=False, indent=0, separators=(",", ":"))


def write_index_file(path: Path, partitions: Iterable[Partition]) -> None:
    """Grava o índice de forma atômica (temporário + troca)."""
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(dump_index(partitions), encoding="utf-8")
    os.replace(tmp, path)


class MirrorIndex:
    """Índice em memória, relido só quando o arquivo muda."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self._path = self.root / INDEX_NAME
        self._stamp: Optional[Tuple[int, int]] = None
        self._by_source: Dict[str, List[Partition]] = {}
        self._lock = threading.Lock()

    def _refresh(self) -> None:
        try:
            stat = self._path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            stamp = None
        with self._lock:
            if stamp == self._stamp:
                return
            by_source: Dict[str, List[Partition]] = {}
            if stamp is not None:
                try:
                    for part in read_index_file(self._path):
                        by_source.setdefault(part.source, []).append(part)
                except (OSError, ValueError, KeyError, TypeError):
                    # Índice em escrita ou corrompido: mantém o que já estava carregado.
                    return
            self._by_source = by_source
            self._stamp = stamp

    def partitions(self, source: str) -> List[Partition]:
        self._refresh()
        return list(self._by_source.get(source, ()))

    def sources(self) -> List[str]:
        self._refresh()
        return sorted(self._by_source)


# -- pedido -> partições ------------------------------------------------------


@dataclass(frozen=True)
class SourceRule:
    """Como os parâmetros do formulário de uma fonte viram partições."""

    groups_param: str  # parâmetro que lista os grupos ("tabelas", "groups"); "" = grupo fixo
    default_groups: Tuple[str, ...]
    years: str  # "list:anos" ou "range:start_year:end_year"
    states_param: str = ""  # "" = a fonte não tem UF (partição BR)
    # Parâmetros que a cópia ignora sem mudar o resultado (transporte, destino).
    ignored: Tuple[str, ...] = ("output_dir", "output_format", "keep_raw", "timeout")


RULES: Dict[str, SourceRule] = {
    "siscan_csv": SourceRule("tabelas", (), "list:anos"),
    "siscan": SourceRule("groups", ("CC", "CM"), "range:start_year:end_year", states_param="states"),
    "painel_oncologia": SourceRule("", ("PO",), "range:start_year:end_year"),
    "sim": SourceRule("groups", ("CID10",), "range:start_year:end_year", states_param="states"),
}


def _as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [item.strip() for item in value.replace(";", ",").split(",") if item.strip()]
    return [str(item).strip() for item in value if str(item).strip()]


def _parse_years(rule: SourceRule, params: Dict[str, Any]) -> List[int]:
    kind, *names = rule.years.split(":")
    try:
        if kind == "list":
            return sorted({int(item) for item in _as_list(params.get(names[0]))})
        start, end = params.get(names[0]), params.get(names[1])
        if start in (None, "") or end in (None, ""):
            return []
        first, last = int(start), int(end)
    except (TypeError, ValueError) as exc:
        raise MirrorRefused("Os anos do pedido não são números válidos.") from exc
    return list(range(first, last + 1))


@dataclass
class Plan:
    source: str
    fmt: str
    # (grupo, ano) -> partições escolhidas
    selected: Dict[Tuple[str, int], List[Partition]] = field(default_factory=dict)
    missing: List[str] = field(default_factory=list)

    @property
    def partitions(self) -> List[Partition]:
        return [part for key in sorted(self.selected) for part in self.selected[key]]

    @property
    def total_bytes(self) -> int:
        return sum(p.bytes for p in self.partitions)

    @property
    def csv_bytes(self) -> int:
        return sum(p.csv_est for p in self.partitions)

    def dates(self) -> Tuple[str, str]:
        days = sorted(p.mirrored_at for p in self.partitions)
        return (days[0], days[-1]) if days else ("", "")


def _format_day(iso: str) -> str:
    try:
        return date.fromisoformat(iso).strftime("%d/%m/%Y")
    except ValueError:
        return iso


def copy_notice(first: str, last: str) -> str:
    if first and first == last:
        when = f"cópia de {_format_day(first)}"
    elif first:
        when = f"cópias de {_format_day(first)} a {_format_day(last)}"
    else:
        when = "cópia local"
    return (
        f"Dados servidos da {when} guardada no servidor do Guaraci, porque a origem (FTP do "
        "DATASUS) não é alcançada daqui. Podem faltar publicações mais novas que a cópia."
    )


class Mirror:
    """Consulta e serve o espelho. Todas as consultas leem só o índice em memória."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.index = MirrorIndex(self.root)

    # -- consulta barata ------------------------------------------------
    def available(self, source: str) -> bool:
        return source in RULES and bool(self.index.partitions(source))

    def describe(self, source: str) -> Optional[Dict[str, Any]]:
        parts = self.index.partitions(source) if source in RULES else []
        if not parts:
            return None
        days = sorted(p.mirrored_at for p in parts)
        return {
            "mirrored_at": days[-1],
            "oldest_at": days[0],
            "years": sorted({p.year for p in parts}),
            "groups": sorted({p.group for p in parts}),
            "partitions": len(parts),
            "bytes": sum(p.bytes for p in parts),
        }

    # -- pedido ---------------------------------------------------------
    def plan(self, source: str, params: Dict[str, Any]) -> Plan:
        rule = RULES.get(source)
        if rule is None:
            raise MirrorRefused(f"A cópia local não tem a base '{source}'.")
        params = {k: v for k, v in params.items() if v not in (None, "", [], ())}
        fmt = str(params.get("output_format") or "parquet").lower()
        if fmt not in FORMATS:
            raise MirrorRefused(
                f"A cópia local entrega só CSV e Parquet; o formato '{fmt}' não está disponível enquanto a origem estiver fora."
            )
        known = {rule.groups_param, rule.states_param, *rule.ignored}
        known.update(rule.years.split(":")[1:])
        extra = sorted(name for name in params if name not in known and name)
        if extra:
            raise MirrorRefused(
                "A cópia local atende o pedido por fonte, grupo, ano e UF, sem filtro mais fino. "
                f"Tire o filtro ({', '.join(extra)}) e filtre depois no arquivo, ou espere a origem voltar."
            )
        years = _parse_years(rule, params)
        if not years:
            raise MirrorRefused("Informe os anos do pedido.")
        groups = [g.upper() for g in _as_list(params.get(rule.groups_param))] if rule.groups_param else []
        groups = groups or list(rule.default_groups)
        if not groups:
            raise MirrorRefused("Informe ao menos uma tabela ou grupo.")
        states = [s.upper() for s in _as_list(params.get(rule.states_param))] if rule.states_param else []

        available: Dict[Tuple[str, int], List[Partition]] = {}
        for part in self.index.partitions(source):
            available.setdefault((part.group, part.year), []).append(part)

        plan = Plan(source=source, fmt=fmt)
        for group in groups:
            for year in years:
                found = available.get((group, year), [])
                if states:
                    chosen = [p for p in found if p.uf in states]
                    gone = sorted(set(states) - {p.uf for p in chosen})
                    if found and gone:
                        plan.missing.append(f"{group} {year}: UF {', '.join(gone)}")
                else:
                    chosen = found
                    national = [p for p in found if p.uf == NATIONAL]
                    if national and len(found) > len(national):
                        # O SIM publica o consolidado nacional (DOBR) além dos arquivos por UF, e
                        # o BR é a união exata das UFs: juntar os dois duplicaria cada linha.
                        chosen = national
                if chosen:
                    plan.selected[(group, year)] = sorted(chosen, key=lambda p: p.uf)
                elif not (found and states):
                    plan.missing.append(f"{group} {year}")
        if not plan.selected:
            raise MirrorRefused(
                "A cópia local não tem nenhuma das partições pedidas (" + "; ".join(plan.missing[:6])
                + (" ..." if len(plan.missing) > 6 else "") + ")."
            )
        return plan

    def refusal(self, source: str, params: Dict[str, Any]) -> Optional[str]:
        try:
            self.plan(source, params)
        except MirrorRefused as exc:
            return str(exc)
        return None

    def discover(self, source: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """Estimativa no mesmo formato do ``discover`` das fontes FTP."""
        plan = self.plan(source, params)
        parts = plan.partitions
        by_group: Dict[str, int] = {}
        by_state: Dict[str, int] = {}
        for part in parts:
            by_group[part.group] = by_group.get(part.group, 0) + 1
            if part.uf != NATIONAL:
                by_state[part.uf] = by_state.get(part.uf, 0) + 1
        first, last = plan.dates()
        warnings = [copy_notice(first, last)]
        if plan.missing:
            warnings.append("A cópia não tem: " + "; ".join(plan.missing[:12]) + (" ..." if len(plan.missing) > 12 else "") + ".")
        files = len(plan.selected)
        return {
            "source": source,
            "documents_found": files,
            "total_size_bytes": plan.csv_bytes if plan.fmt == "csv" else plan.total_bytes,
            "by_group": dict(sorted(by_group.items())),
            "by_state": dict(sorted(by_state.items())),
            "sample": [
                {
                    "name": _output_name(source, group, year, plan.fmt),
                    "group": group,
                    "state": None,
                    "year": year,
                    "month": None,
                    "size_bytes": sum(p.csv_est if plan.fmt == "csv" else p.bytes for p in chosen),
                    "preliminary": False,
                }
                for (group, year), chosen in list(sorted(plan.selected.items()))[:10]
            ],
            "filters": {"served_from": "mirror"},
            "preliminary_files": [],
            "warnings": warnings,
        }

    # -- entrega --------------------------------------------------------
    def run(
        self,
        source: str,
        params: Dict[str, Any],
        progress_callback: Optional[Callable[[Dict[str, object]], None]] = None,
    ) -> JobResult:
        plan = self.plan(source, params)
        output_dir = params.get("output_dir")
        if not output_dir:
            raise MirrorRefused("A cópia local precisa de uma pasta de saída.")
        out = Path(str(output_dir))
        out.mkdir(parents=True, exist_ok=True)
        emit = progress_callback or (lambda payload: None)
        total = len(plan.selected)
        emit({"event": "download_start", "documents_total": total})

        written: List[str] = []
        failed: List[str] = []
        for index, ((group, year), chosen) in enumerate(sorted(plan.selected.items()), start=1):
            name = _output_name(source, group, year, plan.fmt)
            target = out / name
            emit({"event": "file_start", "file_path": str(target), "document_index": index, "documents_total": total})
            try:
                size = self._deliver(chosen, target, plan.fmt)
            except Exception as exc:  # noqa: BLE001 - uma partição ruim não derruba as outras
                failed.append(f"{name}: {exc}")
                emit({"event": "file_failed", "file_path": str(target), "error": str(exc), "files_completed": index})
                continue
            written.append(str(target))
            emit(
                {
                    "event": "file_completed",
                    "file_path": str(target),
                    "file_bytes_downloaded": size,
                    "file_total_bytes": size,
                    "files_completed": index,
                    "document_index": index,
                    "documents_total": total,
                }
            )

        first, last = plan.dates()
        warnings = [copy_notice(first, last)]
        if plan.missing:
            warnings.append("A cópia não tem: " + "; ".join(plan.missing[:12]) + (" ..." if len(plan.missing) > 12 else "") + ".")
        warnings.extend(failed)
        manifest = out / "copia_local.json"
        manifest.write_text(
            json.dumps(
                {
                    "source": source,
                    "served_from": "mirror",
                    "format": plan.fmt,
                    "mirrored_at": {"first": first, "last": last},
                    "files": [Path(item).name for item in written],
                    "missing": plan.missing,
                    "partitions": [p.path for p in plan.partitions],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        emit({"event": "download_complete", "output_dir": str(out), "downloaded_count": len(written)})
        return JobResult(
            source=source,
            documents_found=total + len(plan.missing),
            downloaded_count=len(written),
            failed_count=len(failed) + len(plan.missing),
            manifest_path=str(manifest),
            metadata={
                "output_dir": str(out),
                "exported_files": written,
                "served_from": "mirror",
                "mirrored_at": {"first": first, "last": last},
                "warnings": warnings,
            },
        )

    def _deliver(self, chosen: Sequence[Partition], target: Path, fmt: str) -> int:
        files = [self.root / part.path for part in chosen]
        for file in files:
            if not file.is_file():
                raise FileNotFoundError(f"partição ausente na cópia: {file.name}")
        if fmt == "parquet" and len(files) == 1:
            link_or_copy(files[0], target)
        else:
            lazy = (
                pl.scan_parquet(files[0])
                if len(files) == 1
                else pl.concat([pl.scan_parquet(f) for f in files], how="diagonal_relaxed")
            )
            if fmt == "parquet":
                lazy.sink_parquet(target, compression="zstd")
            else:
                lazy.sink_csv(target)
        return target.stat().st_size


def _output_name(source: str, group: str, year: int, fmt: str) -> str:
    if source == "siscan_csv":
        return f"SISCAN_{group}_{year}.{fmt}"
    if source == "painel_oncologia":
        return f"painel_oncologia_{year}.{fmt}"
    return f"{source}_{group}_{year}.{fmt}"


def link_or_copy(src: Path, dst: Path) -> None:
    """Link duro quando espelho e saídas dividem o volume; cópia quando não.

    Nunca link simbólico: ``artifacts.list_files`` ignora link simbólico de propósito.
    """
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


class MirrorRoute:
    """Liga o espelho à fila: só atende fonte cuja origem está bloqueada."""

    def __init__(self, mirror: Mirror, origin_blocked: Callable[[str], bool]) -> None:
        self.mirror = mirror
        self._origin_blocked = origin_blocked

    def handles(self, source: str) -> bool:
        return self.mirror.available(source) and bool(self._origin_blocked(source))

    def refusal(self, source: str, params: Dict[str, Any]) -> Optional[str]:
        return self.mirror.refusal(source, params)

    def discover(self, source: str, **params: Any) -> Dict[str, Any]:
        return self.mirror.discover(source, params)

    def run(self, source: str, *, progress_callback: Optional[Callable] = None, **params: Any) -> JobResult:
        return self.mirror.run(source, params, progress_callback)
