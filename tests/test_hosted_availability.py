"""Bases que dependem de FTP: mapa de origem, teste da porta e bloqueio com aviso."""

from __future__ import annotations

from guaraci.hosted.availability import SourceAvailability, unavailable_message
from guaraci.services import DownloadService
from guaraci.services.origins import FTP_HOST_BY_MODE, ftp_host
from tests.test_hosted_api import _login, _user, _wait, hosted  # noqa: F401 - fixture

FTP_HOSTS = {"ftp.datasus.gov.br", "ftp2.datasus.gov.br", "ftp.mtps.gov.br"}


def test_every_ftp_mode_has_a_host() -> None:
    items = DownloadService().list_sources()
    ftp_modes = {item.mode for item in items if "ftp" in item.mode.lower()}
    assert ftp_modes <= set(FTP_HOST_BY_MODE), ftp_modes - set(FTP_HOST_BY_MODE)
    mapped = {item.source: ftp_host(item.mode) for item in items if ftp_host(item.mode)}
    assert {"sih", "sim", "cnes", "sigtap_tabela_unificada", "mte_caged_antigo"} <= set(mapped)
    assert len(mapped) == 29
    assert set(mapped.values()) == FTP_HOSTS
    assert ftp_host("ibge api") is None and ftp_host(None) is None


def _probe(fail: set) -> SourceAvailability:
    def connect(host: str, port: int, timeout: float) -> None:  # noqa: ARG001
        if host in fail:
            raise TimeoutError("timed out")

    availability = SourceAvailability(
        {"sih": "ftp.datasus.gov.br", "sigtap": "ftp2.datasus.gov.br", "rais": "ftp.mtps.gov.br"},
        connect=connect,
    )
    availability.probe_once()
    return availability


def test_unknown_state_counts_as_available() -> None:
    availability = SourceAvailability({"sih": "ftp.datasus.gov.br"})
    assert availability.for_source("sih") is None
    assert availability.for_source("snis") is None


def test_all_hosts_down_points_to_our_network() -> None:
    availability = _probe(fail=set(FTP_HOSTS))
    info = availability.for_source("sih")
    assert info is not None and info["reason"] == "network_blocked"
    assert info["host"] == "ftp.datasus.gov.br" and info["port"] == 21
    assert "rede do servidor do Guaraci" in unavailable_message(info)


def test_single_host_down_points_to_the_source() -> None:
    availability = _probe(fail={"ftp.mtps.gov.br"})
    assert availability.for_source("sih") is None
    info = availability.for_source("rais")
    assert info is not None and info["reason"] == "source_down"
    assert "não está respondendo" in unavailable_message(info)


def test_source_reopens_when_port_answers() -> None:
    availability = _probe(fail=set(FTP_HOSTS))
    assert availability.for_source("sih") is not None
    availability.set_state("ftp.datasus.gov.br", True)
    assert availability.for_source("sih") is None


def _block(runtime, source: str, host: str = "ftp.exemplo.org") -> None:
    runtime.availability.source_hosts[source] = host
    runtime.availability.set_state(host, False, "TimeoutError: timed out")


def test_hosted_lists_reason_and_refuses_blocked_source(hosted) -> None:
    rt = hosted.runtime
    assert rt.availability.source_hosts.get("sih") == "ftp.datasus.gov.br"
    _user(rt, "ana@exemplo.org")
    client, csrf = _login(hosted.module, "ana@exemplo.org")
    headers = {"X-CSRF-Token": csrf}

    # Sem teste feito, nada aparece bloqueado.
    listed = {item["source"]: item for item in client.get("/sources").json()}
    assert listed["sih"]["unavailable"] is None

    for host in FTP_HOSTS:
        rt.availability.set_state(host, False, "TimeoutError: timed out")
    listed = {item["source"]: item for item in client.get("/sources").json()}
    assert listed["sih"]["unavailable"]["reason"] == "network_blocked"
    assert listed["snis"]["unavailable"] is None

    job = client.post("/jobs", json={"source": "sih", "params": {}}, headers=headers)
    assert job.status_code == 503
    assert "porta 21" in job.json()["detail"]
    discovery = client.post("/sources/sih/discovery", json={"params": {}}, headers=headers)
    assert discovery.status_code == 503

    rt.availability.set_state("ftp.datasus.gov.br", True)
    listed = {item["source"]: item for item in client.get("/sources").json()}
    assert listed["sih"]["unavailable"] is None


def test_hosted_retry_refuses_blocked_source(hosted) -> None:
    rt = hosted.runtime
    _user(rt, "bia@exemplo.org")
    client, csrf = _login(hosted.module, "bia@exemplo.org")
    headers = {"X-CSRF-Token": csrf}
    created = client.post("/jobs", json={"source": "snis", "params": {}}, headers=headers)
    assert created.status_code == 202
    job_id = created.json()["job_id"]
    _wait(hosted.module, job_id)

    _block(rt, "snis")
    retry = client.post(f"/jobs/{job_id}/retry", headers=headers)
    assert retry.status_code == 503
    assert client.post("/jobs/nao-existe/retry", headers=headers).status_code == 404


def test_admin_sees_origin_state(hosted) -> None:
    rt = hosted.runtime
    _user(rt, "adm@exemplo.org", role="admin")
    client, _ = _login(hosted.module, "adm@exemplo.org")
    _block(rt, "snis")
    body = client.get("/admin/origins").json()
    assert body["hosts"]["ftp.exemplo.org"]["ok"] is False
    assert "snis" in body["blocked_sources"]
