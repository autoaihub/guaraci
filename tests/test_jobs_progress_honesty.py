"""Progresso honesto das coletas: falha, teto de páginas, bytes de API e truncamento."""

from __future__ import annotations

import json
from urllib.request import Request

from guaraci.core import http as core_http
from guaraci.core.results import JobResult
from guaraci.opendatasus.datasource import OpenDataSUSDataSource
from guaraci.services.downloads import SourceDescriptor
from guaraci.services.jobs import DownloadJobService


class _Service:
    """Serviço de download que executa um roteiro de eventos e depois falha ou devolve."""

    def __init__(self, script, outcome="result", metadata=None):  # noqa: ANN001
        self.script = script
        self.outcome = outcome
        self.metadata = metadata or {}

    def list_sources(self):
        return [SourceDescriptor(source="snis", title="SNIS", mode="mock")]

    def validate_source_params(self, source, params):  # noqa: ANN001
        return None

    def run(self, source, **kwargs):  # noqa: ANN003
        callback = kwargs["progress_callback"]
        for step in self.script:
            if callable(step):
                step()
            else:
                callback({"source": source, **step})
        if self.outcome == "raise":
            raise RuntimeError("falhou")
        return JobResult(
            source=source, documents_found=3, downloaded_count=3, metadata=dict(self.metadata)
        )


def _run(service):  # noqa: ANN001
    jobs = DownloadJobService(download_service=service)
    job = jobs.create_job(source="snis", params={})
    return jobs.wait_for_job(job.job_id, timeout_seconds=5.0)


def test_failure_before_start_does_not_show_100_percent() -> None:
    finished = _run(_Service([], outcome="raise"))
    assert finished.status == "failed"
    assert finished.progress == 0.0


def test_failure_midway_keeps_last_progress() -> None:
    script = [
        {"event": "download_start", "documents_total": 4},
        {"event": "file_completed", "documents_total": 4, "file_path": "a", "files_completed": 1},
    ]
    finished = _run(_Service(script, outcome="raise"))
    assert finished.status == "failed"
    assert finished.progress == 25.0


def test_unknown_total_is_indeterminate_and_cap_is_not_shown_as_total() -> None:
    seen = {}

    def peek() -> None:
        seen["job"] = jobs.get_job(job_id)

    script = [
        {"event": "download_start", "documents_total": 0, "pages_cap": 1000},
        {"event": "file_completed", "documents_total": 0, "pages_cap": 1000,
         "file_path": "p1", "files_completed": 1},
        {"event": "file_completed", "documents_total": 0, "pages_cap": 1000,
         "file_path": "p2", "files_completed": 2},
        peek,
    ]
    jobs = DownloadJobService(download_service=_Service(script))
    job_id = jobs.create_job(source="snis", params={}).job_id
    finished = jobs.wait_for_job(job_id, timeout_seconds=5.0)
    during = seen["job"]
    assert during.files_total == 0
    assert during.files_completed == 2
    assert during.progress == 0.0
    assert during.progress_indeterminate is True
    assert finished.status == "completed"
    assert finished.progress == 100.0
    assert finished.progress_indeterminate is False


def test_api_bytes_count_like_file_bytes() -> None:
    def fetch() -> None:
        core_http.count_api_bytes(b"x" * 700)

    script = [
        {"event": "download_start", "documents_total": 0},
        fetch,
        {"event": "file_completed", "documents_total": 0, "file_path": "p1", "files_completed": 1},
        fetch,
    ]
    finished = _run(_Service(script))
    assert finished.api_bytes == 1400
    assert finished.bytes_downloaded == 1400
    assert finished.to_dict()["api_bytes"] == 1400


def test_api_and_file_bytes_do_not_inflate_progress_against_file_total() -> None:
    def fetch() -> None:
        core_http.count_api_bytes(b"x" * 5000)

    script = [
        {"event": "download_start", "documents_total": 2},
        fetch,
        {"event": "file_progress", "documents_total": 2, "file_path": "f",
         "file_bytes_downloaded": 100, "file_total_bytes": 1000},
    ]
    seen = {}

    def peek() -> None:
        seen["job"] = jobs.get_job(job_id)

    jobs = DownloadJobService(download_service=_Service(script + [peek]))
    job_id = jobs.create_job(source="snis", params={}).job_id
    jobs.wait_for_job(job_id, timeout_seconds=5.0)
    assert seen["job"].progress == 10.0


def test_truncated_job_is_marked_incomplete_with_reason_and_limit() -> None:
    finished = _run(
        _Service(
            [{"event": "download_start", "documents_total": 0}],
            metadata={"truncated": True, "max_pages": 1000, "export_warning": "Parou no teto."},
        )
    )
    assert finished.status == "completed"
    assert finished.incomplete is True
    assert finished.incomplete_reason == "page_limit"
    assert finished.incomplete_limit == 1000
    assert finished.warnings == ["Parou no teto."]
    restored = DownloadJobService(download_service=_Service([]))._job_from_payload(
        json.loads(json.dumps(finished.to_dict()))
    )
    assert restored.incomplete and restored.incomplete_limit == 1000


def test_clean_job_is_not_incomplete() -> None:
    finished = _run(_Service([]))
    assert finished.incomplete is False
    assert finished.incomplete_reason is None


def test_origin_stopped_marks_incomplete() -> None:
    finished = _run(
        _Service([], metadata={"stopped_endpoints": [{"path": "/x", "page": 9, "offset": 8000}]})
    )
    assert finished.incomplete_reason == "origin_stopped"


class _CapClient:
    mode = "demas"
    base_url = "https://apidadosabertos.saude.gov.br"

    def demas_get(self, path, params):  # noqa: ANN001
        offset = int(params.get("offset", 0))
        rows = [
            {"codigo_documento": str(i), "data_vacina": "2025-01-10 00:00:00-03",
             "sigla_uf_estabelecimento": "SP"}
            for i in range(offset, offset + 2)
        ]
        return {"doses_aplicadas_pni": rows}


def test_demas_events_report_cap_apart_from_total(tmp_path) -> None:  # noqa: ANN001
    events = []
    OpenDataSUSDataSource(output_path=str(tmp_path), client=_CapClient()).download(
        dataset="doses_aplicadas_pni",
        start_year=2025,
        end_year=2025,
        batch_size=2,
        max_pages=3,
        progress_callback=events.append,
    )
    assert all(e.get("documents_total") == 0 for e in events)
    assert all(e.get("pages_cap") == 3 for e in events if e["event"] != "download_complete")
    pages = [e for e in events if e["event"] == "file_completed"]
    assert [e["files_completed"] for e in pages] == [1, 2, 3]


def test_open_response_counts_api_bytes() -> None:
    class _Resp:
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *a):  # noqa: ANN002
            return False

        def read(self):
            return b"abcdef"

    before = core_http.api_bytes_total()
    core_http.open_response(
        lambda req, timeout: _Resp(),
        Request("https://example.org"),
        timeout=1,
        on_http_error=lambda e: e,
        on_url_error=lambda e: e,
        on_timeout=lambda e: e,
    )
    assert core_http.api_bytes_total() - before == 6
