"""Saúde das origens HTTP e estimativa pré-calculada (offline, relógio e rede simulados)."""

from __future__ import annotations

from typing import Dict, List, Optional

from guaraci.hosted.estimates import (
    EstimateRefresher,
    EstimateStore,
    in_window,
    parse_window,
)
from guaraci.hosted.origin_health import (
    BLOCKED,
    DOWN,
    HISTORY_SIZE,
    OK,
    SLOW,
    OriginHealth,
    classify,
)
from guaraci.services import DownloadService
from guaraci.services.origins import ftp_host, http_probe_targets
from tests.test_hosted_api import _login, _user, hosted  # noqa: F401 - fixture


# -- classificação ----------------------------------------------------------
def test_classify_ok_and_unknown_4xx_count_as_responding() -> None:
    assert classify(200, {}, 0.3, []) == OK
    assert classify(404, {}, 0.3, []) == OK  # a URL de sonda é leve; o host respondeu


def test_classify_down_on_timeout_and_5xx() -> None:
    assert classify(None, {}, 8.0, []) == DOWN
    assert classify(500, {}, 0.2, []) == DOWN
    assert classify(503, {}, 0.2, []) == DOWN


def test_classify_blocked_on_403_and_waf_challenge() -> None:
    assert classify(403, {}, 0.2, []) == BLOCKED
    assert classify(429, {}, 0.2, []) == BLOCKED
    assert classify(503, {"cf-mitigated": "challenge"}, 0.2, []) == BLOCKED
    assert classify(200, {"cf-mitigated": "challenge"}, 0.2, []) == OK  # só vale com status de recusa


def test_classify_slow_needs_a_baseline_and_a_real_gap() -> None:
    base = [0.4, 0.5, 0.4, 0.5, 0.45]  # mediana 0,45 s
    assert classify(200, {}, 0.9, base) == OK  # 2x: dentro do normal
    assert classify(200, {}, 1.2, base) == OK  # mais de 3x mas só 0,75 s acima
    assert classify(200, {}, 2.5, base) == SLOW
    assert classify(200, {}, 2.5, base[:3]) == OK  # base curta demais para comparar
    assert classify(200, {}, 10.5, []) == SLOW  # acima de 10 s é lenta de qualquer jeito


# -- sonda por host ----------------------------------------------------------
class _Net:
    def __init__(self) -> None:
        self.calls: List[str] = []
        self.script: Dict[str, List[tuple]] = {}
        self.now = 1000.0

    def fetch(self, url: str, timeout: float):  # noqa: ANN201
        self.calls.append(url)
        code, seconds = self.script[url].pop(0)
        self.now += seconds
        if code is None:
            return None, {}, "TimeoutError: tempo esgotado"
        return code, {}, None

    def timer(self) -> float:
        return self.now


def _health(net: _Net, urls: Dict[str, str], sleeps: Optional[list] = None) -> OriginHealth:
    return OriginHealth(
        urls,
        fetch=net.fetch,
        timer=net.timer,
        clock=lambda: 5000.0,
        sleep=(sleeps.append if sleeps is not None else (lambda s: None)),
        spacing=2.0,
    )


def test_one_probe_per_host_with_spacing() -> None:
    net = _Net()
    urls = {
        "a": "https://um.exemplo.gov.br/x",
        "b": "https://um.exemplo.gov.br/y",
        "c": "https://dois.exemplo.gov.br/",
    }
    net.script = {"https://um.exemplo.gov.br/x": [(200, 0.3)], "https://dois.exemplo.gov.br/": [(200, 0.3)]}
    sleeps: list = []
    health = _health(net, urls, sleeps)
    assert health.hosts == ["dois.exemplo.gov.br", "um.exemplo.gov.br"]
    health.probe_once()
    assert len(net.calls) == 2 and sleeps == [2.0]  # sequencial, com pausa entre hosts
    assert health.for_source("a")["host"] == health.for_source("b")["host"] == "um.exemplo.gov.br"
    assert health.for_source("a")["status"] == OK
    assert health.for_source("desconhecida") is None


def test_unprobed_host_has_no_state_and_status_follows_history() -> None:
    net = _Net()
    url = "https://api.exemplo.gov.br/"
    net.script = {
        url: [(200, 0.4)] * 5 + [(200, 4.0), (403, 0.2), (None, 8.0), (200, 0.4)],
    }
    health = _health(net, {"s": url})
    assert health.for_source("s") is None
    seen = []
    for _ in range(9):
        health.probe_once()
        seen.append(health.for_source("s")["status"])
    assert seen == [OK] * 5 + [SLOW, BLOCKED, DOWN, OK]
    snap = health.snapshot()["api.exemplo.gov.br"]
    assert snap["status"] == OK and snap["sources"] == ["s"]
    assert len(snap["history"]) == 9
    assert snap["history"][7]["status"] == DOWN and snap["history"][7]["ms"] is None
    assert snap["median_ms"] == 400


def test_history_is_short() -> None:
    net = _Net()
    url = "https://api.exemplo.gov.br/"
    net.script = {url: [(200, 0.1)] * (HISTORY_SIZE + 5)}
    health = _health(net, {"s": url})
    for _ in range(HISTORY_SIZE + 5):
        health.probe_once()
    assert len(health.snapshot()["api.exemplo.gov.br"]["history"]) == HISTORY_SIZE


# -- mapa fonte -> URL -------------------------------------------------------
def test_probe_targets_skip_ftp_and_cover_most_of_the_catalog() -> None:
    items = DownloadService().list_sources()
    targets = http_probe_targets({item.source: item.mode for item in items})
    assert not any(ftp_host(item.mode) for item in items if item.source in targets)
    assert "ibge_casamentos" in targets and "sih" not in targets
    assert all(url.startswith(("https://", "http://")) for url in targets.values())
    non_ftp = [item for item in items if not ftp_host(item.mode)]
    covered = sum(1 for item in non_ftp if item.source in targets)
    assert covered / len(non_ftp) > 0.95, [i.mode for i in non_ftp if i.source not in targets][:10]


# -- API ---------------------------------------------------------------------
def test_sources_carry_origin_health_without_breaking_unavailable(hosted) -> None:  # noqa: F811
    rt = hosted.runtime
    _user(rt, "ana@exemplo.org")
    client, _ = _login(hosted.module, "ana@exemplo.org")
    listed = {item["source"]: item for item in client.get("/sources").json()}
    assert listed["ibge_casamentos"]["origin_health"] is None
    assert listed["ibge_casamentos"]["unavailable"] is None
    assert listed["ibge_casamentos"]["estimate"] is None

    net = _Net()
    url = "https://servicodados.ibge.gov.br/x"
    net.script = {url: [(200, 6.0)]}
    rt.origin_health = _health(net, {"ibge_casamentos": url})
    rt.origin_health.probe_once()
    rt.estimates.put("ibge_casamentos", 12, 3 * 1024 * 1024)
    listed = {item["source"]: item for item in client.get("/sources").json()}
    assert listed["ibge_casamentos"]["origin_health"]["status"] == OK
    assert listed["ibge_casamentos"]["estimate"]["files"] == 12
    assert listed["ibge_casamentos"]["estimate"]["bytes"] == 3 * 1024 * 1024
    assert listed["ibge_casamentos"]["unavailable"] is None


def test_admin_origins_has_http_history_and_keeps_ftp_keys(hosted) -> None:  # noqa: F811
    rt = hosted.runtime
    _user(rt, "adm@exemplo.org", role="admin")
    client, _ = _login(hosted.module, "adm@exemplo.org")
    net = _Net()
    url = "https://api.exemplo.gov.br/"
    net.script = {url: [(403, 0.2)]}
    rt.origin_health = _health(net, {"s": url})
    rt.origin_health.probe_once()
    body = client.get("/admin/origins").json()
    assert body["http"]["api.exemplo.gov.br"]["status"] == BLOCKED
    assert body["http"]["api.exemplo.gov.br"]["history"][0]["http"] == 403
    assert "hosts" in body and "blocked_sources" in body
    # Origem HTTP bloqueada só avisa: nada entra em blocked_sources.
    assert body["blocked_sources"] == []


def test_probes_are_off_by_default(hosted) -> None:  # noqa: F811
    rt = hosted.runtime
    assert rt.settings.http_probe_seconds == 0 and rt.settings.estimate_precompute is False
    assert rt._health_thread is None and rt._estimate_thread is None


# -- estimativa pré-calculada -------------------------------------------------
def test_window_parsing() -> None:
    assert parse_window("2-6") == (2, 6)
    assert parse_window("") is None and parse_window("0-24") is None
    assert in_window(3, (2, 6)) and not in_window(6, (2, 6)) and not in_window(12, (2, 6))
    assert in_window(23, (22, 4)) and in_window(1, (22, 4)) and not in_window(10, (22, 4))
    try:
        parse_window("abc")
    except ValueError:
        pass
    else:
        raise AssertionError("janela inválida deveria falhar")


def _refresher(tmp_path, **over):  # noqa: ANN001, ANN003, ANN202
    clock = over.pop("clock", [10_000.0])
    schemas = {
        "ok": {"params": [{"name": "output_dir", "required": True, "default": None},
                           {"name": "start_year", "required": True, "default": 2024}]},
        "needs_param": {"params": [{"name": "estacao", "required": True, "default": None}]},
        "ftp_down": {"params": []},
        "no_discovery": {"params": []},
        "boom": {"params": []},
    }
    calls: List[str] = []

    def discover(source: str, **kw):  # noqa: ANN202, ANN003
        calls.append(source)
        if source == "boom":
            raise RuntimeError("origem caiu")
        return {"documents_found": 7, "total_size_bytes": 5_000_000}

    store = EstimateStore(tmp_path / "est.json", clock=lambda: clock[0])
    refresher = EstimateRefresher(
        store,
        list_sources=lambda: list(schemas),
        schema_of=lambda s: schemas[s],
        supports_discovery=lambda s: s != "no_discovery",
        discover=discover,
        is_unavailable=lambda s: s == "ftp_down",
        window=over.get("window", (2, 6)),
        hour_now=over.get("hour_now", lambda: 3),
        is_busy=over.get("is_busy", lambda: False),
        spacing=0,
        clock=lambda: clock[0],
        max_age_seconds=7 * 86400,
    )
    return refresher, store, calls, clock


def test_refresher_skips_unavailable_required_param_and_unsupported(tmp_path) -> None:  # noqa: ANN001
    refresher, store, calls, _ = _refresher(tmp_path)
    assert sorted(refresher.pending()) == ["boom", "ok"]
    assert refresher.run_once() == 1
    assert sorted(calls) == ["boom", "ok"]
    assert store.get("ok") == {"files": 7, "bytes": 5_000_000, "estimated_at": 10_000}
    assert store.get("boom") is None and "origem caiu" in store.entry("boom")["error"]
    assert store.get("needs_param") is None and store.get("ftp_down") is None


def test_refresher_respects_age_error_backoff_and_persistence(tmp_path) -> None:  # noqa: ANN001
    refresher, store, calls, clock = _refresher(tmp_path)
    refresher.run_once()
    calls.clear()
    clock[0] += 3600  # 1 h depois: nada vence
    assert refresher.run_once() == 0 and calls == []
    clock[0] += 24 * 3600  # 25 h: a fonte com erro tenta de novo, a boa não
    refresher.run_once()
    assert calls == ["boom"]
    calls.clear()
    clock[0] += 7 * 86400  # uma semana: a boa vence
    refresher.run_once()
    assert "ok" in calls
    # O arquivo sobrevive a reinício.
    reloaded = EstimateStore(tmp_path / "est.json")
    assert reloaded.get("ok")["files"] == 7


def test_refresher_stays_inside_window_and_yields_to_running_jobs(tmp_path) -> None:  # noqa: ANN001
    refresher, store, calls, _ = _refresher(tmp_path, hour_now=lambda: 14)
    assert refresher.run_once() == 0 and calls == []
    (tmp_path / "b").mkdir()
    refresher, store, calls, _ = _refresher(tmp_path / "b", is_busy=lambda: True)
    assert refresher.run_once() == 0 and calls == []
    refresher, store, calls, _ = _refresher(tmp_path, window=None, hour_now=lambda: 14)
    assert refresher.run_once() == 1
