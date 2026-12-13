"""Espelho local das bases de FTP de câncer: índice, pedido, entrega, rota e montagem."""

from __future__ import annotations

import ftplib
import importlib
import os
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List

import polars as pl
import pytest
from fastapi.testclient import TestClient

from guaraci.api import main as api_main
from guaraci.hosted import mirror_build as build
from guaraci.hosted.artifacts import list_files
from guaraci.hosted.mirror import (
    INDEX_NAME,
    Mirror,
    MirrorRefused,
    MirrorRoute,
    Partition,
    write_index_file,
)
from tests.test_hosted_api import _ENV_KEYS, _FakeDownloads, _login, _user, _wait

TODAY = date.today().isoformat()


def _frame(rows: int, start: int = 0) -> pl.DataFrame:
    return pl.DataFrame({"id": list(range(start, start + rows)), "valor": [f"v{i}" for i in range(rows)]})


def make_mirror(root: Path, layout: Dict[tuple, int]) -> Mirror:
    """``layout``: (fonte, grupo, ano, uf) -> linhas. Grava os Parquet e o índice."""
    parts: List[Partition] = []
    start = 0
    for (source, group, year, uf), rows in layout.items():
        rel = f"{source}/{group}/{year}/{uf}.parquet"
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        _frame(rows, start).write_parquet(path)
        start += rows
        parts.append(
            Partition(
                source=source, group=group, year=year, uf=uf, path=rel, bytes=path.stat().st_size,
                rows=rows, csv_est=rows * 10, mirrored_at="2026-12-10",
            )
        )
    write_index_file(root / INDEX_NAME, parts)
    return Mirror(root)


@pytest.fixture
def mirror(tmp_path: Path) -> Mirror:
    return make_mirror(
        tmp_path / "espelho",
        {
            ("siscan_csv", "MAMOGRAFIA", 2023, "PR"): 5,
            ("siscan_csv", "MAMOGRAFIA", 2023, "SP"): 7,
            ("siscan_csv", "MAMOGRAFIA", 2024, "PR"): 3,
            ("painel_oncologia", "PO", 2022, "BR"): 4,
            ("sim", "CID10", 2022, "PR"): 6,
            ("sim", "CID10", 2022, "SC"): 2,
        },
    )


# -- consulta e pedido ----------------------------------------------------------


def test_availability_reads_only_the_index(mirror: Mirror, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("a consulta não pode varrer o disco")

    monkeypatch.setattr(Path, "rglob", boom)
    monkeypatch.setattr(Path, "glob", boom)
    monkeypatch.setattr(os, "walk", boom)
    monkeypatch.setattr(os, "scandir", boom)
    assert mirror.available("siscan_csv") and mirror.available("sim")
    assert not mirror.available("sih")
    info = mirror.describe("siscan_csv")
    assert info["years"] == [2023, 2024] and info["groups"] == ["MAMOGRAFIA"]
    assert info["mirrored_at"] == "2026-12-10" and info["partitions"] == 3
    assert mirror.describe("sih") is None


def test_index_reloads_when_file_changes(tmp_path: Path) -> None:
    root = tmp_path / "e"
    first = make_mirror(root, {("sim", "CID10", 2022, "PR"): 1})
    assert first.describe("sim")["years"] == [2022]
    make_mirror(root, {("sim", "CID10", 2022, "PR"): 1, ("sim", "CID10", 2023, "PR"): 1})
    os.utime(root / INDEX_NAME, ns=(10**18, 10**18))
    assert first.describe("sim")["years"] == [2022, 2023]


def test_missing_index_means_empty_mirror(tmp_path: Path) -> None:
    empty = Mirror(tmp_path / "nada")
    assert not empty.available("sim") and empty.describe("sim") is None


def test_plan_picks_partitions_and_reports_missing(mirror: Mirror) -> None:
    plan = mirror.plan("siscan_csv", {"tabelas": ["MAMOGRAFIA", "CITO_MAMA"], "anos": ["2023", "2024", "2025"]})
    assert sorted(plan.selected) == [("MAMOGRAFIA", 2023), ("MAMOGRAFIA", 2024)]
    assert [p.uf for p in plan.selected[("MAMOGRAFIA", 2023)]] == ["PR", "SP"]
    assert "MAMOGRAFIA 2025" in plan.missing and "CITO_MAMA 2023" in plan.missing

    sim = mirror.plan("sim", {"start_year": 2022, "end_year": 2022, "states": ["PR", "RS"]})
    assert [p.uf for p in sim.partitions] == ["PR"]
    assert sim.missing == ["CID10 2022: UF RS"]

    painel = mirror.plan("painel_oncologia", {"start_year": "2022", "end_year": "2022"})
    assert painel.partitions[0].uf == "BR"


@pytest.mark.parametrize(
    "source, params, fragment",
    [
        ("sim", {"start_year": 2022, "end_year": 2022, "municipio": "410690"}, "sem filtro mais fino"),
        ("sim", {"start_year": 2022, "end_year": 2022, "sexo": "F", "causa_basica": "C50"}, "causa_basica"),
        ("siscan_csv", {"tabelas": ["MAMOGRAFIA"], "anos": [2023], "output_format": "sqlite"}, "CSV e Parquet"),
        ("siscan_csv", {"tabelas": ["MAMOGRAFIA"], "anos": [1999]}, "nenhuma das partições"),
        ("siscan_csv", {"tabelas": ["MAMOGRAFIA"]}, "anos"),
        ("sih", {"start_year": 2022, "end_year": 2022}, "não tem a base"),
    ],
)
def test_plan_refuses_what_the_copy_cannot_serve(mirror: Mirror, source: str, params: dict, fragment: str) -> None:
    with pytest.raises(MirrorRefused) as info:
        mirror.plan(source, params)
    assert fragment in str(info.value)
    assert fragment in (mirror.refusal(source, params) or "")


def test_transport_params_do_not_count_as_filters(mirror: Mirror) -> None:
    params = {"tabelas": ["MAMOGRAFIA"], "anos": [2023], "output_dir": "x", "output_format": "csv", "keep_raw": False, "timeout": 600}
    assert mirror.refusal("siscan_csv", params) is None
    # Parâmetros vazios que o formulário manda não viram filtro.
    assert mirror.refusal("sim", {"start_year": 2022, "end_year": 2022, "municipio": "", "sexo": None, "uf": ""}) is None


def test_discover_shape_and_notice(mirror: Mirror) -> None:
    found = mirror.discover("siscan_csv", {"tabelas": ["MAMOGRAFIA"], "anos": [2023, 2025], "output_format": "csv"})
    assert found["documents_found"] == 1
    assert found["total_size_bytes"] == (5 + 7) * 10  # estimativa de CSV
    assert found["by_group"] == {"MAMOGRAFIA": 2} and found["by_state"] == {"PR": 1, "SP": 1}
    assert "cópia de 10/12/2026" in found["warnings"][0]
    assert any("MAMOGRAFIA 2025" in w for w in found["warnings"])
    parquet = mirror.discover("siscan_csv", {"tabelas": ["MAMOGRAFIA"], "anos": [2023]})
    assert parquet["total_size_bytes"] == sum(p.bytes for p in mirror.index.partitions("siscan_csv") if p.year == 2023)


# -- entrega --------------------------------------------------------------------


def _events() -> tuple[list, callable]:
    seen: list = []
    return seen, seen.append


def test_run_parquet_merges_ufs_and_skips_links(mirror: Mirror, tmp_path: Path) -> None:
    out = tmp_path / "saida"
    seen, callback = _events()
    result = mirror.run(
        "siscan_csv", {"tabelas": ["MAMOGRAFIA"], "anos": [2023], "output_dir": str(out), "output_format": "parquet"}, callback
    )
    assert result.status == "success" and result.downloaded_count == 1
    assert sorted(item["name"] for item in list_files(out)) == ["SISCAN_MAMOGRAFIA_2023.parquet", "copia_local.json"]
    assert pl.read_parquet(out / "SISCAN_MAMOGRAFIA_2023.parquet").height == 12
    assert any("cópia de 10/12/2026" in w for w in result.warnings)
    events = [e["event"] for e in seen]
    assert events[0] == "download_start" and events[-1] == "download_complete" and "file_completed" in events
    assert not any(p.is_symlink() for p in out.rglob("*"))


def test_run_single_partition_is_linked_not_symlinked(mirror: Mirror, tmp_path: Path) -> None:
    out = tmp_path / "saida"
    mirror.run("painel_oncologia", {"start_year": 2022, "end_year": 2022, "output_dir": str(out)}, None)
    target = out / "painel_oncologia_2022.parquet"
    assert target.is_file() and not target.is_symlink()
    source = mirror.root / "painel_oncologia" / "PO" / "2022" / "BR.parquet"
    assert pl.read_parquet(target).equals(pl.read_parquet(source))
    # Apagar a saída (prazo de 48 h) não pode tocar o espelho.
    target.unlink()
    assert source.is_file()


def test_run_csv_counts_rows(mirror: Mirror, tmp_path: Path) -> None:
    out = tmp_path / "saida"
    result = mirror.run(
        "sim", {"start_year": 2022, "end_year": 2022, "output_dir": str(out), "output_format": "csv"}, None
    )
    frame = pl.read_csv(out / "sim_CID10_2022.csv")
    assert frame.height == 8 and result.metadata["served_from"] == "mirror"


def test_run_reports_missing_as_partial(mirror: Mirror, tmp_path: Path) -> None:
    result = mirror.run(
        "siscan_csv", {"tabelas": ["MAMOGRAFIA"], "anos": [2023, 2025], "output_dir": str(tmp_path / "s")}, None
    )
    assert result.status == "partial_success"
    assert any("MAMOGRAFIA 2025" in w for w in result.warnings)


def test_run_needs_output_dir(mirror: Mirror) -> None:
    with pytest.raises(MirrorRefused):
        mirror.run("sim", {"start_year": 2022, "end_year": 2022}, None)


def test_route_serves_only_when_origin_is_blocked(mirror: Mirror) -> None:
    blocked = {"sim": True, "siscan_csv": False}
    route = MirrorRoute(mirror, lambda source: blocked.get(source, False))
    assert route.handles("sim")
    assert not route.handles("siscan_csv")  # origem alcançável: vai à origem
    assert not route.handles("sih")  # sem cópia


# -- integração com a API hospedada ----------------------------------------------


class _FakeWithMirrorSources(_FakeDownloads):
    def validate_source_params(self, source: str, params):  # noqa: ANN001
        if source not in {"snis", "siscan_csv", "sim"}:
            raise ValueError("Fonte desconhecida")


@pytest.fixture
def hosted_mirror(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "espelho"
    make_mirror(
        root,
        {
            ("siscan_csv", "MAMOGRAFIA", 2023, "PR"): 5,
            ("siscan_csv", "MAMOGRAFIA", 2023, "SP"): 7,
            ("sim", "CID10", 2022, "PR"): 6,
        },
    )
    env = {
        "GUARACI_MODE": "hosted",
        "GUARACI_SECRET_KEY": "x" * 48,
        "GUARACI_OUTPUT_ROOT": str(tmp_path / "saidas"),
        "GUARACI_DB_PATH": str(tmp_path / "estado" / "guaraci.db"),
        "GUARACI_COOKIE_SECURE": "false",
        "GUARACI_MIN_FREE_DISK_GB": "0",
        "GUARACI_JANITOR_SECONDS": "3600",
        "GUARACI_ORIGIN_PROBE_SECONDS": "0",
        "GUARACI_CAPTCHA": "false",
        "GUARACI_MIRROR_ROOT": str(root),
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    module = importlib.reload(api_main)
    module.job_service._download_service = _FakeWithMirrorSources()
    runtime = module.runtime
    assert runtime is not None and runtime.mirror is not None
    try:
        yield SimpleNamespace(module=module, runtime=runtime, tmp=tmp_path)
    finally:
        runtime.stop()
        runtime.db.close()
        for key in (*_ENV_KEYS, "GUARACI_MIRROR_ROOT"):
            monkeypatch.delenv(key, raising=False)
        importlib.reload(api_main)


def _block(runtime, *sources: str) -> None:
    for source in sources:
        runtime.availability.source_hosts[source] = "ftp.datasus.gov.br"
    runtime.availability.set_state("ftp.datasus.gov.br", False, "TimeoutError: timed out")


def test_blocked_source_with_copy_is_served_from_mirror(hosted_mirror) -> None:
    rt = hosted_mirror.runtime
    _user(rt, "ana@exemplo.org")
    client, csrf = _login(hosted_mirror.module, "ana@exemplo.org")
    headers = {"X-CSRF-Token": csrf}
    _block(rt, "siscan_csv", "sim", "sih")

    listed = {item["source"]: item for item in client.get("/sources").json()}
    assert listed["siscan_csv"]["unavailable"] is None  # tem cópia
    assert listed["siscan_csv"]["mirror"]["mirrored_at"] == "2026-12-10"
    assert listed["siscan_csv"]["mirror"]["years"] == [2023]

    params = {"tabelas": ["MAMOGRAFIA"], "anos": [2023], "output_format": "csv"}
    estimate = client.post("/sources/siscan_csv/discovery", json={"params": params}, headers=headers)
    assert estimate.status_code == 200, estimate.text
    assert estimate.json()["documents_found"] == 1
    assert "cópia de 10/12/2026" in estimate.json()["warnings"][0]

    created = client.post("/jobs", json={"source": "siscan_csv", "params": params}, headers=headers)
    assert created.status_code == 202, created.text
    job_id = created.json()["job_id"]
    _wait(hosted_mirror.module, job_id)
    job = client.get(f"/jobs/{job_id}").json()
    assert job["status"] == "completed", job
    assert any("cópia de 10/12/2026" in w for w in job["warnings"])
    listing = client.get(f"/jobs/{job_id}/files").json()
    names = sorted(item["name"] for item in listing["files"])
    assert names == ["SISCAN_MAMOGRAFIA_2023.csv", "copia_local.json"]
    item = next(i for i in listing["files"] if i["name"].endswith(".csv"))
    body = TestClient(hosted_mirror.module.app).get(item["url"]).text
    assert len(body.strip().splitlines()) == 1 + 12

    # Sem cópia, segue bloqueada com o aviso de sempre.
    other = client.post("/jobs", json={"source": "sih", "params": {}}, headers=headers)
    assert other.status_code == 503 and "indisponível" in other.json()["detail"]


def test_blocked_source_refuses_finer_filters_with_explanation(hosted_mirror) -> None:
    rt = hosted_mirror.runtime
    _user(rt, "bia@exemplo.org")
    client, csrf = _login(hosted_mirror.module, "bia@exemplo.org")
    headers = {"X-CSRF-Token": csrf}
    _block(rt, "sim")
    body = {"source": "sim", "params": {"start_year": 2022, "end_year": 2022, "municipio": "410690"}}
    refused = client.post("/jobs", json=body, headers=headers)
    assert refused.status_code == 503 and "sem filtro mais fino" in refused.json()["detail"]
    assert client.post("/sources/sim/discovery", json={"params": body["params"]}, headers=headers).status_code == 503


def test_reachable_origin_is_not_replaced_by_the_copy(hosted_mirror) -> None:
    rt = hosted_mirror.runtime
    route = rt.mirror_route
    assert route is not None and not route.handles("siscan_csv")  # nenhum teste falhou ainda
    _block(rt, "siscan_csv")
    assert route.handles("siscan_csv")
    rt.availability.set_state("ftp.datasus.gov.br", True)
    assert not route.handles("siscan_csv")


def test_admin_origins_lists_mirror(hosted_mirror) -> None:
    rt = hosted_mirror.runtime
    _user(rt, "adm@exemplo.org", role="admin")
    client, _ = _login(hosted_mirror.module, "adm@exemplo.org")
    _block(rt, "siscan_csv", "sih")
    body = client.get("/admin/origins").json()
    assert "sih" in body["blocked_sources"] and "siscan_csv" not in body["blocked_sources"]
    assert body["mirror"]["siscan_csv"]["years"] == [2023]


# -- montagem -------------------------------------------------------------------


def test_csv_to_partitions_splits_by_uf_and_maps_ibge_codes(tmp_path: Path) -> None:
    csv = tmp_path / "SISCAN_CITO_COLO_2023.csv"
    csv.write_bytes(
        (
            '"ID";"CO_UF_RESIDENCIA";"NOME"\n'
            '1;"41";"a"\n2;"41";"b"\n3;"35";"c"\n4;"";"d"\n5;"99";"e"\n'
        ).encode("utf-8")
    )
    root = tmp_path / "espelho"
    parts = build.csv_to_partitions(csv, root, "siscan_csv", "CITO_COLO", 2023, tmp_path / "w", src_bytes=csv.stat().st_size)
    by_uf = {p.uf: p.rows for p in parts}
    assert by_uf == {"PR": 2, "SP": 1, "XX": 2}
    assert (root / "siscan_csv/CITO_COLO/2023/PR.parquet").is_file()
    assert pl.read_parquet(root / "siscan_csv/CITO_COLO/2023/PR.parquet")["ID"].to_list() == ["1", "2"]  # texto, sem perder zeros


def test_csv_to_partitions_prefers_sigla_and_reads_cp1252(tmp_path: Path) -> None:
    csv = tmp_path / "SISCAN_X_2023.csv"
    csv.write_bytes('"ID";"SG_UF_RESIDENCIA";"NOME"\n001;"pr";"Jo\xe3o"\n002;"SP";"Ana"\n'.encode("cp1252"))
    root = tmp_path / "espelho"
    parts = build.csv_to_partitions(csv, root, "siscan_csv", "X", 2023, tmp_path / "w", src_bytes=1)
    assert {p.uf for p in parts} == {"PR", "SP"}
    frame = pl.read_parquet(root / "siscan_csv/X/2023/PR.parquet")
    assert frame["ID"].to_list() == ["001"] and frame["NOME"].to_list() == ["João"]


def test_register_replaces_scope_and_size_report(tmp_path: Path) -> None:
    root = tmp_path / "e"
    old = make_mirror(root, {("siscan_csv", "T", 2023, "BR"): 3})
    assert old.available("siscan_csv")
    new = Partition("siscan_csv", "T", 2023, "PR", "siscan_csv/T/2023/PR.parquet", 10, 2, 20, TODAY, 5, "x")
    build.register(root, [new], replace_scope=True)
    assert [p.uf for p in build.existing(root, "siscan_csv").values()] == ["PR"]
    assert not (root / "siscan_csv/T/2023/BR.parquet").exists()
    report = build.size_report(root)
    assert report["siscan_csv"]["partitions"] == 1 and report["siscan_csv"]["years"] == "2023-2023"


def test_index_lock_is_exclusive(tmp_path: Path) -> None:
    with build.index_lock(tmp_path):
        with pytest.raises(TimeoutError):
            with build.index_lock(tmp_path, wait=0.3):
                pass
    with build.index_lock(tmp_path, wait=0.3):
        pass


class _FlakyFtp:
    """FTP de mentira que cai no meio da primeira transferência e retoma na segunda."""

    data = b"0123456789" * 1000
    calls: List[int] = []

    def size(self, remote: str) -> int:  # noqa: ARG002
        return len(self.data)

    def retrbinary(self, cmd: str, callback, blocksize: int = 0, rest: int | None = None) -> None:  # noqa: ANN001, ARG002
        self.calls.append(rest or 0)
        start = rest or 0
        if not start:
            callback(self.data[:4000])
            raise EOFError("conexão caiu")
        callback(self.data[start:])

    def close(self) -> None:
        pass


def test_ftp_download_resumes_after_drop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build.time, "sleep", lambda s: None)
    _FlakyFtp.calls = []
    dest = tmp_path / "arquivo.csv"
    size = build.ftp_download("/x/arquivo.csv", dest, connect=_FlakyFtp, log=lambda m: None)
    assert size == len(_FlakyFtp.data) and dest.read_bytes() == _FlakyFtp.data
    assert _FlakyFtp.calls == [0, 4000]


def test_ftp_download_does_not_retry_missing_file(tmp_path: Path) -> None:
    class Gone(_FlakyFtp):
        def size(self, remote: str) -> int:
            raise ftplib.error_perm("550 não existe")

    with pytest.raises(ftplib.error_perm):
        build.ftp_download("/x/y.csv", tmp_path / "y.csv", connect=Gone, log=lambda m: None)


# -- envio ----------------------------------------------------------------------

import io  # noqa: E402

from guaraci.hosted import mirror_send as send_mod  # noqa: E402
from guaraci.hosted.mirror import dump_index  # noqa: E402


def _part(group: str, year: int, size: int = 100, day: str = "2026-12-10") -> Partition:
    return Partition("sim", group, year, "PR", f"sim/{group}/{year}/PR.parquet", size, 1, 1, day)


def test_diff_and_batches() -> None:
    local = [_part("CID10", 2020), _part("CID10", 2021), _part("CID10", 2022, size=300)]
    remote = [_part("CID10", 2020), _part("CID10", 2022, size=250)]
    todo = send_mod.diff_partitions(local, remote)
    assert [p.year for p in todo] == [2021, 2022]  # 2022 mudou de tamanho
    assert [len(b) for b in send_mod.make_batches(todo, 350)] == [1, 1]
    assert [len(b) for b in send_mod.make_batches(todo, 1000)] == [2]
    assert send_mod.make_batches([], 10) == []


class _FakeSsh:
    """Guarda os comandos e responde o mínimo que o envio pergunta."""

    def __init__(self, free: int, index_text: str = "") -> None:
        self.free, self.index_text = free, index_text
        self.commands: List[str] = []
        self.index_writes: List[bytes] = []
        self.tars = 0

    def run(self, argv, input=None, capture_output=True, timeout=None):  # noqa: A002, ANN001
        command = argv[-1]
        self.commands.append(command)
        out = b""
        if "df -B1" in command:
            out = f"      Avail\n{self.free}\n".encode()
        elif command.startswith("cat ") and "_indice.json" in command and "2>/dev/null" in command:
            out = self.index_text.encode()
        elif command.startswith("cat > "):
            self.index_writes.append(input or b"")
        return SimpleNamespace(returncode=0, stdout=out, stderr=b"")

    def popen(self, argv, stdin=None, stdout=None, stderr=None):  # noqa: ANN001
        outer = self

        class Proc:
            returncode = 0

            def __init__(self) -> None:
                self.stdin = io.BytesIO()
                self.stdin.close = lambda: None  # type: ignore[method-assign]

            def communicate(self, timeout=None):  # noqa: ANN001
                outer.tars += 1
                return b"", b""

            def kill(self) -> None:
                pass

        return Proc()


def _remote(fake: _FakeSsh) -> send_mod.Remote:
    return send_mod.Remote("sabia@servidor", 9000, "~/guaraci-dados/espelho", runner=fake.run, popen=fake.popen)


def test_send_uploads_in_batches_and_updates_remote_index(mirror: Mirror) -> None:
    fake = _FakeSsh(free=100 * 1024**3)
    summary = send_mod.send(mirror.root, _remote(fake), batch_bytes=1, reserve_bytes=1024, log=lambda m: None)
    assert summary["to_send"] == 6 and summary["sent"] == 6
    assert fake.tars == 6 and len(fake.index_writes) == 6  # um lote por partição, índice atualizado a cada lote
    last = send_mod.parse_index(fake.index_writes[-1].decode("utf-8"))
    assert len(last) == 6
    # O índice só é gravado depois de os arquivos do lote chegarem ao lugar.
    order = [c.split()[0] for c in fake.commands if c.startswith(("cd ", "cat > "))]
    assert order[:2] == ["cd", "cat"]


def test_send_skips_what_the_server_already_has(mirror: Mirror) -> None:
    have = dump_index(mirror.index.partitions("sim") + mirror.index.partitions("painel_oncologia"))
    fake = _FakeSsh(free=100 * 1024**3, index_text=have)
    summary = send_mod.send(mirror.root, _remote(fake), sources=["sim", "painel_oncologia"], log=lambda m: None)
    assert summary["to_send"] == 0 and fake.tars == 0 and not fake.index_writes


def test_send_refuses_when_reserve_would_be_broken(mirror: Mirror) -> None:
    fake = _FakeSsh(free=10_000)
    with pytest.raises(send_mod.SendError) as info:
        send_mod.send(mirror.root, _remote(fake), reserve_bytes=9_000, log=lambda m: None)
    assert "Não cabe" in str(info.value) and fake.tars == 0


def test_send_dry_run_changes_nothing(mirror: Mirror) -> None:
    fake = _FakeSsh(free=100 * 1024**3)
    summary = send_mod.send(mirror.root, _remote(fake), dry_run=True, log=lambda m: None)
    assert summary["to_send"] == 6 and fake.tars == 0 and not fake.index_writes


def test_remote_rejects_unsafe_folder() -> None:
    with pytest.raises(send_mod.SendError):
        send_mod.Remote("a@b", 22, "~/x; apaga")


def test_csv_blank_semantics_and_blocks(tmp_path: Path) -> None:
    """"" entre aspas continua texto vazio; campo vazio sem aspas é nulo."""
    csv = tmp_path / "SISCAN_Y_2023.csv"
    lines = ['"ID";"SG_UF_RESIDENCIA";"A";"B"']
    for number in range(2000):
        lines.append(f'{number};"PR";"";')
    csv.write_text("\n".join(lines) + "\n", encoding="utf-8")
    root = tmp_path / "e"
    parts = build.csv_to_partitions(csv, root, "siscan_csv", "Y", 2023, tmp_path / "w", src_bytes=1)
    assert [(p.uf, p.rows) for p in parts] == [("PR", 2000)]
    frame = pl.read_parquet(root / "siscan_csv/Y/2023/PR.parquet")
    assert frame["A"].null_count() == 0 and (frame["A"] == "").all()
    assert frame["B"].null_count() == 2000


def test_csv_without_uf_column_is_one_national_partition(tmp_path: Path) -> None:
    csv = tmp_path / "SISCAN_Z_2023.csv"
    csv.write_text('"ID";"X"\n1;"a"\n2;"b"\n', encoding="utf-8")
    parts = build.csv_to_partitions(csv, tmp_path / "e", "siscan_csv", "Z", 2023, tmp_path / "w", src_bytes=1)
    assert [(p.uf, p.rows) for p in parts] == [("BR", 2)]


def test_conversion_slots_limit_concurrency(tmp_path: Path) -> None:
    import threading

    entered: list = []

    def other() -> None:
        with build.conversion_slot(tmp_path, slots=1, poll=0.05):
            entered.append(1)

    with build.conversion_slot(tmp_path, slots=1):
        worker = threading.Thread(target=other, daemon=True)
        worker.start()
        worker.join(0.4)
        assert not entered  # a segunda conversão espera enquanto a vaga está ocupada
    worker.join(3)
    assert entered == [1]


def test_national_file_is_not_added_on_top_of_the_ufs(tmp_path: Path) -> None:
    """DOBR (BR) é a união dos arquivos por UF: pedido sem UF usa só o BR; com UF, só as UFs."""
    mirror = make_mirror(
        tmp_path / "e",
        {
            ("sim", "CID10", 2014, "BR"): 8,
            ("sim", "CID10", 2014, "PR"): 5,
            ("sim", "CID10", 2014, "SC"): 3,
            ("sim", "CID10", 2005, "PR"): 2,  # antes do DOBR: só UFs
            ("sim", "CID10", 2005, "SC"): 1,
        },
    )
    params = {"start_year": 2005, "end_year": 2014}
    plan = mirror.plan("sim", params)
    assert [p.uf for p in plan.selected[("CID10", 2014)]] == ["BR"]
    assert [p.uf for p in plan.selected[("CID10", 2005)]] == ["PR", "SC"]
    assert [p.uf for p in mirror.plan("sim", {**params, "states": ["PR"]}).selected[("CID10", 2014)]] == ["PR"]
    assert [p.uf for p in mirror.plan("sim", {**params, "states": ["BR"]}).selected[("CID10", 2014)]] == ["BR"]
    out = tmp_path / "saida"
    mirror.run("sim", {**params, "output_dir": str(out), "output_format": "csv"}, None)
    assert pl.read_csv(out / "sim_CID10_2014.csv").height == 8  # sem duplicar as 8 mortes
    assert pl.read_csv(out / "sim_CID10_2005.csv").height == 3


def test_csv_with_newline_inside_quoted_value(tmp_path: Path) -> None:
    csv = tmp_path / "SISCAN_W_2023.csv"
    lines = ['"ID";"SG_UF_RESIDENCIA";"OBS"']
    for number in range(5000):
        lines.append(f'{number};"SP";"linha um\nlinha dois {number}"')
    csv.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))  # bytes: sem a troca de \n por \r\n do Windows
    parts = build.csv_to_partitions(csv, tmp_path / "e", "siscan_csv", "W", 2023, tmp_path / "w", src_bytes=1)
    assert [(p.uf, p.rows) for p in parts] == [("SP", 5000)]
    frame = pl.read_parquet(tmp_path / "e/siscan_csv/W/2023/SP.parquet")
    assert frame["OBS"][4999] == "linha um\nlinha dois 4999"


@pytest.mark.parametrize("encoding", ["utf-32-le", "utf-16-le", "utf-16"])
def test_csv_in_wide_encodings_is_transcoded(tmp_path: Path, encoding: str) -> None:
    """O SISCAN_CITO_COLO_PACNT_2015.csv da origem está em UTF-32 sem BOM."""
    csv = tmp_path / "SISCAN_V_2015.csv"
    text = '"ID";"SG_UF_RESIDENCIA";"NOME"\r\n1;"PR";"João"\r\n2;"SP";"Ana"\r\n'
    csv.write_bytes(text.encode(encoding))
    root = tmp_path / "e"
    parts = build.csv_to_partitions(csv, root, "siscan_csv", "V", 2015, tmp_path / "w", src_bytes=1)
    assert {(p.uf, p.rows) for p in parts} == {("PR", 1), ("SP", 1)}
    assert pl.read_parquet(root / "siscan_csv/V/2015/PR.parquet")["NOME"].to_list() == ["João"]
    assert all(p.src_name == "SISCAN_V_2015.csv" for p in parts)


def test_csv_separated_by_comma_is_detected(tmp_path: Path) -> None:
    """O SISCAN_MAMOGRAFIA_2013.csv usa vírgula, e não o ponto e vírgula dos demais."""
    csv = tmp_path / "SISCAN_U_2013.csv"
    csv.write_text('"ID","CO_UF_RESIDENCIA","OBS"\n1,"41","a;b"\n2,"35","c"\n', encoding="utf-8")
    root = tmp_path / "e"
    parts = build.csv_to_partitions(csv, root, "siscan_csv", "U", 2013, tmp_path / "w", src_bytes=1)
    assert {(p.uf, p.rows) for p in parts} == {("PR", 1), ("SP", 1)}
    frame = pl.read_parquet(root / "siscan_csv/U/2013/PR.parquet")
    assert frame.columns == ["ID", "CO_UF_RESIDENCIA", "OBS"] and frame["OBS"].to_list() == ["a;b"]
