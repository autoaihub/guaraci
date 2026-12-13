"""Minimal FastAPI application for Guaraci download operations."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from guaraci import __version__
from guaraci.core.config import config
from guaraci.hosted.settings import HostedSettings
from guaraci.services import DownloadJobService, DownloadService
from guaraci.services.error_kinds import classify
from guaraci.services.job_policy import JobLimitError

# GUARACI_MODE=hosted liga login, fila multiusuário e rastreamento. Sem a
# variável, a API segue local, sem login, como sempre foi.
hosted_settings = HostedSettings.from_env()
HOSTED = hosted_settings.hosted

if HOSTED:
    hosted_settings.validate()
    app = FastAPI(
        title="Guaraci API", version=__version__, docs_url=None, redoc_url=None, openapi_url=None
    )
else:
    app = FastAPI(title="Guaraci API", version=__version__)
download_service = DownloadService()
job_service = DownloadJobService(
    download_service=download_service,
    # No modo hospedado o estado dos jobs fica junto do banco de contas.
    storage_path=(
        hosted_settings.db_path.parent / "download_jobs.json"
        if HOSTED
        else config.data_root / "jobs" / "download_jobs.json"
    ),
    **(
        {"policy": hosted_settings.job_policy(), "max_workers": hosted_settings.max_running}
        if HOSTED
        else {}
    ),
)
runtime = None  # preenchido no fim do módulo quando HOSTED
_UI_INDEX_PATH = Path(__file__).with_name("static") / "index.html"
app.mount(
    "/static",
    StaticFiles(directory=Path(__file__).with_name("static")),
    name="static",
)


class SourceResponse(BaseModel):
    source: str
    title: str
    mode: str
    themes: List[str] = Field(default_factory=list)
    supports_discovery: bool = False
    same_as: Optional[str] = None
    # Preenchido no modo hospedado quando o servidor de origem não responde:
    # reason (network_blocked | source_down), host, port, since.
    unavailable: Optional[Dict[str, Any]] = None
    # Modo hospedado, origem HTTP: status (ok, lenta, fora, bloqueada), host,
    # checked_at, since, ms. Só avisa; não bloqueia a coleta.
    origin_health: Optional[Dict[str, Any]] = None
    # Modo hospedado: estimativa pré-calculada com os parâmetros padrão
    # (files, bytes, estimated_at em epoch).
    estimate: Optional[Dict[str, Any]] = None
    # Modo hospedado: cópia local da base (mirrored_at, years, groups, bytes). Com a
    # origem fora do ar, a coleta sai dessa cópia.
    mirror: Optional[Dict[str, Any]] = None


class ThemeResponse(BaseModel):
    slug: str
    label: str
    description: str
    source_count: int


class PresetStepResponse(BaseModel):
    source: str
    rationale: str
    params: Dict[str, object] = Field(default_factory=dict)
    refine: Optional[str] = None


class PresetResponse(BaseModel):
    name: str
    title: str
    description: str
    themes: List[str] = Field(default_factory=list)
    steps: List[PresetStepResponse] = Field(default_factory=list)
    caveats: List[str] = Field(default_factory=list)


class SourceParamResponse(BaseModel):
    name: str
    type: str
    description: str
    phase: str = "coleta"
    required: bool
    default: Optional[object] = None
    allowed_values: Optional[List[str]] = None
    minimum: Optional[int] = None
    maximum: Optional[int] = None


class SourceCoverageResponse(BaseModel):
    """Quando existe dado. ``known`` é cobertura declarada; ``accepted`` é só
    o limite do formulário. ``end`` nulo quer dizer "até o mais recente"."""

    kind: str
    unit: str = "year"
    start: Optional[int] = None
    end: Optional[int] = None
    basis: str
    years: Optional[List[int]] = None


class SourceSchemaResponse(BaseModel):
    source: str
    title: str
    mode: str
    themes: List[str] = Field(default_factory=list)
    coverage: Optional[SourceCoverageResponse] = None
    params: List[SourceParamResponse]


class DownloadResponse(BaseModel):
    source: str
    status: str
    documents_found: int
    downloaded_count: int
    skipped_count: int
    failed_count: int
    manifest_path: Optional[str]


class SnisDownloadRequest(BaseModel):
    output_dir: Optional[str] = None
    results_url: Optional[str] = None
    file_kinds: Optional[List[str]] = Field(default=None)
    modules: Optional[List[str]] = Field(default=None)
    extract_archives: bool = True
    overwrite: bool = False
    timeout: int = 120


class JobCreateRequest(BaseModel):
    source: str
    params: Dict[str, object] = Field(default_factory=dict)


class SourceDiscoveryRequest(BaseModel):
    params: Dict[str, object] = Field(default_factory=dict)


class SourceDiscoveryResponse(BaseModel):
    source: str
    documents_found: int
    total_size_bytes: int
    by_group: Dict[str, int] = Field(default_factory=dict)
    by_state: Dict[str, int] = Field(default_factory=dict)
    sample: List[Dict[str, object]] = Field(default_factory=list)
    filters: Dict[str, object] = Field(default_factory=dict)
    # Avisos da estimativa (cópia local, partições ausentes, arquivos preliminares).
    warnings: List[str] = Field(default_factory=list)


class JobStatusResponse(BaseModel):
    job_id: str
    source: str
    params: Dict[str, object]
    status: str
    progress: float
    created_at: str
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    result: Optional[Dict[str, object]] = None
    error: Optional[str] = None
    error_category: Optional[str] = None
    cancel_requested: bool = False
    attempt: int = 1
    retry_of: Optional[str] = None
    current_file: Optional[str] = None
    files_total: int = 0
    files_completed: int = 0
    bytes_downloaded: int = 0
    bytes_total: Optional[int] = None
    api_bytes: int = 0
    progress_indeterminate: bool = False
    warnings: List[str] = Field(default_factory=list)
    incomplete: bool = False
    incomplete_reason: Optional[str] = None
    incomplete_limit: Optional[int] = None
    elapsed_seconds: float = 0.0
    eta_seconds: Optional[float] = None
    output_dir: Optional[str] = None
    expires_at: Optional[str] = None
    purged_at: Optional[str] = None
    events: List[Dict[str, object]] = Field(default_factory=list)


class JobLogResponse(BaseModel):
    timestamp_utc: str
    event: str
    level: str
    message: str


class JobOutputResponse(BaseModel):
    job_id: str
    status: str
    output_dir: Optional[str] = None
    host_output_dir: Optional[str] = None
    manifest_path: Optional[str] = None
    output_format: Optional[str] = None
    export_warning: Optional[str] = None
    exported_files: List[str] = Field(default_factory=list)
    materialized_paths: List[str] = Field(default_factory=list)
    available: bool = False
    expires_at: Optional[str] = None
    purged_at: Optional[str] = None


class OpenOutputResponse(BaseModel):
    opened: bool
    output_dir: str
    host_output_dir: Optional[str] = None
    message: str


def _scope(request: Request, *, with_quota: bool = False) -> Dict[str, Any]:
    """Argumentos de dono (e cota) para o serviço de jobs; vazio no modo local."""
    if runtime is None:
        return {}
    session = runtime.session_of(request)
    kwargs: Dict[str, Any] = {"owner_id": runtime.owner_id(request)}
    if with_quota:
        kwargs["daily_limit"] = session.user.quota_jobs_day if session is not None else None
    return kwargs


def _job_payload(job: Any) -> Dict[str, Any]:
    data = job.to_dict()
    return runtime.public_job(data) if runtime is not None else data


def _track(request: Request, kind: str, job: Any = None, **fields: Any) -> None:
    if runtime is None:
        return
    if job is not None:
        fields.setdefault("source", job.source)
        fields.setdefault("job_id", job.job_id)
    runtime.track(request, kind, **fields)


def _load_ui_html() -> str:
    if _UI_INDEX_PATH.exists():
        return _UI_INDEX_PATH.read_text(encoding="utf-8")
    return (
        "<html><body><h1>Guaraci UI not found</h1>"
        "<p>Expected file at guaraci/api/static/index.html</p></body></html>"
    )


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def ui_home() -> HTMLResponse:
    return HTMLResponse(content=_load_ui_html())


@app.get("/ui", response_class=HTMLResponse, include_in_schema=False)
def ui_index() -> HTMLResponse:
    return HTMLResponse(content=_load_ui_html())


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get("/sources", response_model=List[SourceResponse])
def list_sources(
    theme: Optional[str] = Query(
        default=None,
        description="Filtra pelo slug de um tema (ver GET /themes).",
    ),
) -> List[SourceResponse]:
    try:
        items = download_service.list_sources(theme=theme)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return [
        SourceResponse(
            source=item.source,
            title=item.title,
            mode=item.mode,
            themes=list(item.themes),
            supports_discovery=download_service.supports_discovery(item.source),
            same_as=item.same_as,
            unavailable=runtime.blocked_info(item.source) if runtime is not None else None,
            origin_health=runtime.origin_health.for_source(item.source) if runtime is not None else None,
            estimate=runtime.estimates.get(item.source) if runtime is not None else None,
            mirror=runtime.mirror_info(item.source) if runtime is not None else None,
        )
        for item in items
    ]


def _ensure_available(source: str, params: Optional[Dict[str, Any]] = None) -> None:
    """Recusa com 503 a base cujo servidor de origem o modo hospedado não alcança.

    Base com cópia local segue liberada; se o pedido pede mais do que a cópia
    entrega (filtro fino, formato), a recusa explica o que tirar.
    """
    if runtime is None:
        return
    info = runtime.blocked_info(source)
    if info is not None:
        from guaraci.hosted.availability import unavailable_message

        raise HTTPException(status_code=503, detail=unavailable_message(info))
    if params is not None:
        reason = runtime.mirror_refusal(source.strip().lower(), params)
        if reason:
            raise HTTPException(status_code=503, detail=reason)


@app.get("/themes", response_model=List[ThemeResponse])
def list_themes() -> List[ThemeResponse]:
    """Vocabulário de temas pelo qual o catálogo de fontes pode ser navegado."""
    return [ThemeResponse(**item) for item in download_service.list_themes()]


@app.get("/presets", response_model=List[PresetResponse])
def list_presets() -> List[PresetResponse]:
    """Recortes temáticos prontos, atravessando várias fontes."""
    return [PresetResponse(**item) for item in download_service.list_presets()]


@app.get("/presets/{name}", response_model=PresetResponse)
def get_preset(name: str) -> PresetResponse:
    try:
        preset = download_service.get_preset(name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return PresetResponse(**preset)


@app.get("/sources/{source}/schema", response_model=SourceSchemaResponse)
def get_source_schema(source: str) -> SourceSchemaResponse:
    try:
        schema = download_service.get_source_schema(source)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return SourceSchemaResponse(**schema)


# Código HTTP por lado da falha: 504/502 apontam a fonte, 500 aponta o Guaraci.
_FAILURE_STATUS = {
    "unreachable": 504,
    "upstream": 502,
    "not_found": 404,
    "invalid": 400,
    "limit": 413,
}
_FAILURE_DETAIL = {
    "unreachable": "The source did not answer the connection (down, or network blocked).",
    "upstream": "The source answered with an error or an incomplete response.",
    "not_found": "The source has no data for these filters.",
    "invalid": "Some filter is not valid for this source.",
    "limit": "The request exceeds the server limits.",
    "internal": "Internal Guaraci failure.",
}


def _failure_response(
    request: Request, exc: BaseException, *, origin: str, source: str, params: Dict[str, Any]
) -> JSONResponse:
    """Classifica a falha, grava no banco (hospedado) e responde com o lado dela."""
    info = classify(exc)
    error_id = None
    if runtime is not None:
        error_id = runtime.record_error(
            origin=origin, exc=exc, info=info, request=request, source=source, params=params
        )
    technical = runtime.redact(info.technical) if runtime is not None else info.technical
    return JSONResponse(
        {
            "detail": _FAILURE_DETAIL.get(info.category, _FAILURE_DETAIL["internal"]),
            "category": info.category,
            "technical": technical,
            "error_id": error_id,
        },
        status_code=_FAILURE_STATUS.get(info.category, 500),
    )


def _discover(source: str, **params: Any) -> Dict[str, Any]:
    """Estimativa da origem, ou da cópia local quando a origem está fora do ar."""
    route = runtime.mirror_route if runtime is not None else None
    if route is not None and route.handles(source.strip().lower()):
        return route.discover(source.strip().lower(), **params)
    return download_service.discover(source, **params)


@app.post("/sources/{source}/discovery", response_model=SourceDiscoveryResponse)
def discover_source(
    source: str, payload: SourceDiscoveryRequest, request: Request
) -> SourceDiscoveryResponse:
    _track(request, "discovery", source=source.strip().lower()[:80])
    _ensure_available(source, payload.params)
    try:
        discovery = _discover(source, **payload.params)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ImportError as exc:
        # Não vazar detalhes do ambiente (nomes de módulos) ao cliente.
        raise HTTPException(
            status_code=500,
            detail="Source discovery unavailable: missing optional dependency on the server.",
        ) from exc
    except Exception as exc:  # noqa: BLE001 - a falha vira resposta com o lado dela
        return _failure_response(
            request,
            exc,
            origin="discovery",
            source=source.strip().lower()[:80],
            params=payload.params,
        )
    # Os adapters de arquivo do portal devolvem ``dataset``/``resources`` e só
    # informam tamanho com ``fetch_sizes``; sem esta normalização a resposta
    # quebrava a validação e o botão "Estimar volume" recebia 500.
    discovery = dict(discovery)
    discovery.setdefault("source", source.strip().lower())
    discovery["total_size_bytes"] = int(discovery.get("total_size_bytes") or 0)
    if not discovery.get("sample") and isinstance(discovery.get("resources"), list):
        discovery["sample"] = discovery["resources"][:10]
    if runtime is not None:
        discovery = runtime.redact(discovery)
    return SourceDiscoveryResponse(**discovery)


@app.post("/downloads/snis", response_model=DownloadResponse)
def download_snis(payload: SnisDownloadRequest) -> DownloadResponse:
    result = download_service.download_snis(**payload.model_dump())
    return DownloadResponse(**result.to_dict())


@app.post("/downloads/sinisa", response_model=DownloadResponse)
def download_sinisa(payload: SnisDownloadRequest) -> DownloadResponse:
    result = download_service.download_sinisa(**payload.model_dump())
    return DownloadResponse(**result.to_dict())


@app.post("/jobs", response_model=JobStatusResponse, status_code=202)
def create_job(payload: JobCreateRequest, request: Request) -> JobStatusResponse:
    source = payload.source.strip().lower()[:80]
    _ensure_available(source, payload.params)
    try:
        job = job_service.create_job(
            source=payload.source,
            params=payload.params,
            **_scope(request, with_quota=True),
        )
    except JobLimitError as exc:
        _track(
            request, "job_rejected", source=source, meta={"status": exc.status_code, "reason": str(exc)}
        )
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except ValueError as exc:
        _track(request, "job_rejected", source=source, meta={"status": 400})
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _track(request, "job_create", job)
    return JobStatusResponse(**_job_payload(job))


@app.get("/jobs", response_model=List[JobStatusResponse])
def list_jobs(request: Request, limit: int = Query(50, ge=1, le=500)) -> List[JobStatusResponse]:
    jobs = job_service.list_jobs(limit=limit, **_scope(request))
    return [JobStatusResponse(**_job_payload(job)) for job in jobs]


@app.get("/jobs/{job_id}", response_model=JobStatusResponse)
def get_job(job_id: str, request: Request) -> JobStatusResponse:
    try:
        job = job_service.get_job(job_id=job_id, **_scope(request))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found") from exc
    return JobStatusResponse(**_job_payload(job))


@app.post("/jobs/{job_id}/cancel", response_model=JobStatusResponse)
def cancel_job(job_id: str, request: Request) -> JobStatusResponse:
    try:
        job = job_service.cancel_job(job_id=job_id, **_scope(request))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found") from exc
    _track(request, "job_cancel", job)
    return JobStatusResponse(**_job_payload(job))


@app.post("/jobs/{job_id}/retry", response_model=JobStatusResponse, status_code=202)
def retry_job(job_id: str, request: Request) -> JobStatusResponse:
    if runtime is not None:
        try:
            _ensure_available(job_service.get_job(job_id=job_id, **_scope(request)).source)
        except KeyError:
            pass  # o 404 sai do retry_job abaixo
    try:
        job = job_service.retry_job(job_id=job_id, **_scope(request, with_quota=True))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found") from exc
    except JobLimitError as exc:
        _track(
            request, "job_rejected", job_id=job_id, meta={"status": exc.status_code, "reason": str(exc)}
        )
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _track(request, "job_retry", job, meta={"retry_of": job_id})
    return JobStatusResponse(**_job_payload(job))


@app.get("/jobs/{job_id}/logs", response_model=List[JobLogResponse])
def get_job_logs(
    job_id: str, request: Request, limit: int = Query(200, ge=1, le=2000)
) -> List[JobLogResponse]:
    try:
        logs = job_service.get_job_logs(job_id=job_id, limit=limit, **_scope(request))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found") from exc
    if runtime is not None:
        logs = runtime.redact(logs)
    return [JobLogResponse(**item) for item in logs]


@app.get("/jobs/{job_id}/output", response_model=JobOutputResponse)
def get_job_output(job_id: str, request: Request) -> JobOutputResponse:
    try:
        payload = job_service.get_job_output_info(job_id=job_id, **_scope(request))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found") from exc
    if runtime is not None:
        payload = runtime.redact({**payload, "output_dir": None, "host_output_dir": None})
    return JobOutputResponse(**payload)


@app.post("/jobs/{job_id}/open-output", response_model=OpenOutputResponse)
def open_job_output(job_id: str) -> OpenOutputResponse:
    try:
        payload = job_service.open_job_output_dir(job_id=job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found") from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return OpenOutputResponse(**payload)


if HOSTED:
    from guaraci.hosted.runtime import install
    from guaraci.services.origins import ftp_host, http_probe_targets

    runtime = install(
        app,
        job_service,
        hosted_settings,
        source_hosts={
            item.source: host
            for item in download_service.list_sources()
            if (host := ftp_host(item.mode))
        },
        http_probe_urls=http_probe_targets(
            {item.source: item.mode for item in download_service.list_sources()}
        ),
        estimate_hooks={
            "list_sources": lambda: [item.source for item in download_service.list_sources()],
            "schema_of": download_service.get_source_schema,
            "supports_discovery": download_service.supports_discovery,
            "discover": _discover,
        },
    )
