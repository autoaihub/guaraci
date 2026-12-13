"""Envio do espelho para o servidor hospedado, por SSH (sem rsync).

O Windows do notebook não traz rsync, então o envio usa só ``ssh``: lê o índice do
servidor, calcula o que falta ou mudou, manda os Parquet em lotes por um fluxo
``tar`` (sem compressão, o Parquet já vem comprimido), move cada lote para o lugar e
só então atualiza o ``_indice.json`` remoto. O servidor nunca anuncia partição que
ainda não chegou inteira, e uma queda no meio retoma do lote seguinte.
"""

from __future__ import annotations

import re
import subprocess
import tarfile
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from guaraci.hosted.mirror import INDEX_NAME, Partition, dump_index, parse_index, read_index_file

_GB = 1024**3
_SAFE_REMOTE = re.compile(r"^[\w./~-]+$")
Log = Callable[[str], None]


class SendError(RuntimeError):
    pass


def diff_partitions(local: Iterable[Partition], remote: Iterable[Partition]) -> List[Partition]:
    """Partições locais que o servidor não tem ou tem diferentes (tamanho ou data da cópia)."""
    have = {p.key: p for p in remote}
    return [
        p
        for p in sorted(local, key=lambda p: p.key)
        if p.key not in have or (have[p.key].bytes, have[p.key].mirrored_at) != (p.bytes, p.mirrored_at)
    ]


def make_batches(parts: Sequence[Partition], max_bytes: int) -> List[List[Partition]]:
    batches: List[List[Partition]] = []
    current: List[Partition] = []
    size = 0
    for part in parts:
        if current and size + part.bytes > max_bytes:
            batches.append(current)
            current, size = [], 0
        current.append(part)
        size += part.bytes
    if current:
        batches.append(current)
    return batches


class Remote:
    """Comandos no servidor por ``ssh -p``; ``runner`` é injetável nos testes."""

    def __init__(
        self,
        target: str,
        port: int,
        folder: str,
        *,
        runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        popen: Callable[..., subprocess.Popen] = subprocess.Popen,
    ) -> None:
        if not _SAFE_REMOTE.match(folder):
            raise SendError(f"Pasta remota com caracteres não aceitos: {folder!r}")
        self.target, self.port, self.folder = target, port, folder
        self._run, self._popen = runner, popen

    @property
    def _ssh(self) -> List[str]:
        return ["ssh", "-p", str(self.port), "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", self.target]

    def run(self, command: str, *, data: Optional[bytes] = None, timeout: float = 600) -> str:
        done = self._run(
            [*self._ssh, command], input=data, capture_output=True, timeout=timeout
        )
        if done.returncode != 0:
            raise SendError(f"ssh falhou ({done.returncode}): {done.stderr.decode('utf-8', 'replace').strip()[:300]}")
        return done.stdout.decode("utf-8", "replace")

    def check(self) -> None:
        self.run("true", timeout=30)

    def free_bytes(self) -> int:
        out = self.run(f"mkdir -p {self.folder} && df -B1 --output=avail {self.folder} | tail -n 1")
        return int(out.strip().split()[-1])

    def read_index(self) -> List[Partition]:
        text = self.run(f"cat {self.folder}/{INDEX_NAME} 2>/dev/null || true").strip()
        if not text:
            return []
        return parse_index(text)

    def send_batch(self, root: Path, parts: Sequence[Partition]) -> None:
        """Manda o lote para ``.envio`` por tar e move cada arquivo ao seu lugar."""
        self.run(f"rm -rf {self.folder}/.envio && mkdir -p {self.folder}/.envio")
        proc = self._popen(
            [*self._ssh, f"tar -xf - -C {self.folder}/.envio"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            with tarfile.open(fileobj=proc.stdin, mode="w|") as archive:
                for part in parts:
                    archive.add(root / part.path, arcname=part.path)
            proc.stdin.close()
            _, err = proc.communicate(timeout=3600)
        except Exception:
            proc.kill()
            raise
        if proc.returncode != 0:
            raise SendError(f"tar remoto falhou: {err.decode('utf-8', 'replace')[:300]}")
        self.run(
            f"cd {self.folder}/.envio && find . -type f -print | while read f; do "
            'mkdir -p "../$(dirname "$f")" && mv -f "$f" "../$f"; done; '
            f"cd .. && rm -rf .envio"
        )

    def write_index(self, parts: Iterable[Partition]) -> None:
        data = dump_index(parts).encode("utf-8")
        tmp = f"{self.folder}/.{INDEX_NAME}.novo"
        self.run(f"cat > {tmp} && mv -f {tmp} {self.folder}/{INDEX_NAME}", data=data)


def send(
    root: Path,
    remote: Remote,
    *,
    sources: Optional[Sequence[str]] = None,
    reserve_bytes: int = 20 * _GB,
    batch_bytes: int = 2 * _GB,
    dry_run: bool = False,
    log: Log = print,
) -> Dict[str, object]:
    root = Path(root)
    local = [p for p in read_index_file(root / INDEX_NAME) if not sources or p.source in sources]
    if not local:
        raise SendError("O índice local está vazio (nada para enviar).")
    remote.check()
    remote_parts = remote.read_index()
    todo = diff_partitions(local, remote_parts)
    total = sum(p.bytes for p in todo)
    free = remote.free_bytes()
    log(
        f"{len(todo)} partições a enviar ({total / 1e9:.2f} GB); servidor com {free / 1e9:.1f} GB livres, "
        f"reserva de {reserve_bytes / 1e9:.0f} GB"
    )
    summary: Dict[str, object] = {"to_send": len(todo), "bytes": total, "free": free, "sent": 0}
    if dry_run or not todo:
        return summary
    if free - total < reserve_bytes:
        raise SendError(
            f"Não cabe: o envio de {total / 1e9:.2f} GB deixaria {(free - total) / 1e9:.1f} GB livres, "
            f"abaixo da reserva de {reserve_bytes / 1e9:.0f} GB. Envie menos fontes (--fontes) ou anos."
        )
    current: Dict[Tuple[str, str, int, str], Partition] = {p.key: p for p in remote_parts}
    for number, batch in enumerate(make_batches(todo, batch_bytes), start=1):
        remote.send_batch(root, batch)
        for part in batch:
            current[part.key] = part
        remote.write_index(current.values())
        summary["sent"] = int(summary["sent"]) + len(batch)  # type: ignore[call-overload]
        log(f"  lote {number}: {len(batch)} partições, {sum(p.bytes for p in batch) / 1e6:.0f} MB, índice remoto atualizado")
    return summary
