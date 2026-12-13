"""Asynchronous job execution for download requests."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional
from uuid import uuid4

from guaraci.core.http import api_bytes_total
from guaraci.core.results import JobResult
from guaraci.core.security import ensure_allowed_output_dir
from guaraci.services.downloads import DownloadService
from guaraci.services.error_kinds import ErrorInfo, classify
from guaraci.services.job_policy import JobLimitError, JobLimitExceeded, JobPolicy
from guaraci.utils.atomic_io import replace_with_retry


class JobCancelledError(BaseException):
    """Raised from inside the progress callback to abort a running download.

    Deriva de ``BaseException`` de propósito: blocos ``except Exception``
    por-arquivo dentro das datasources não podem engolir o cancelamento.
    """


@dataclass
class DownloadJob:
    """Represents one asynchronous download execution."""

    job_id: str
    source: str
    params: Dict[str, object]
    status: str
    progress: float
    created_at: str
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    result: Optional[JobResult] = None
    error: Optional[str] = None
    error_retryable: bool = True
    # Lado da falha (ver services/error_kinds.py): a interface traduz o código.
    error_category: Optional[str] = None
    cancel_requested: bool = False
    attempt: int = 1
    retry_of: Optional[str] = None
    current_file: Optional[str] = None
    files_total: int = 0
    files_completed: int = 0
    bytes_downloaded: int = 0
    bytes_total: Optional[int] = None
    # Parte de ``bytes_downloaded`` que veio de respostas de API (páginas
    # JSON): conta no volume e no limite, mas não entra na razão contra
    # ``bytes_total``, que só conhece o tamanho dos arquivos.
    api_bytes: int = 0
    # Avisos da coleta e sinal de resultado incompleto, para a interface
    # mostrar sem ler os eventos. ``incomplete_reason``: ``page_limit`` (parou
    # no teto de páginas) ou ``origin_stopped`` (a origem falhou no meio).
    warnings: List[str] = field(default_factory=list)
    incomplete: bool = False
    incomplete_reason: Optional[str] = None
    incomplete_limit: Optional[int] = None
    elapsed_seconds: float = 0.0
    eta_seconds: Optional[float] = None
    output_dir: Optional[str] = None
    events: List[Dict[str, object]] = field(default_factory=list)
    owner_id: Optional[str] = None
    expires_at: Optional[str] = None
    purged_at: Optional[str] = None

    @property
    def progress_indeterminate(self) -> bool:
        """Coleta em curso sem total conhecido (API paginada): não há porcentagem."""
        return (
            self.status in {"running", "cancel_requested"}
            and self.files_total <= 0
            and not (self.bytes_total or 0) > 0
        )

    def to_dict(self) -> Dict[str, object]:
        return {
            "job_id": self.job_id,
            "source": self.source,
            "params": self.params,
            "status": self.status,
            "progress": self.progress,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "result": self.result.to_dict() if self.result else None,
            "error": self.error,
            "error_retryable": self.error_retryable,
            "error_category": self.error_category,
            "cancel_requested": self.cancel_requested,
            "attempt": self.attempt,
            "retry_of": self.retry_of,
            "current_file": self.current_file,
            "files_total": self.files_total,
            "files_completed": self.files_completed,
            "bytes_downloaded": self.bytes_downloaded,
            "bytes_total": self.bytes_total,
            "api_bytes": self.api_bytes,
            "progress_indeterminate": self.progress_indeterminate,
            "warnings": list(self.warnings),
            "incomplete": self.incomplete,
            "incomplete_reason": self.incomplete_reason,
            "incomplete_limit": self.incomplete_limit,
            "elapsed_seconds": round(self.elapsed_seconds, 2),
            "eta_seconds": None if self.eta_seconds is None else round(self.eta_seconds, 2),
            "output_dir": self.output_dir,
            "events": list(self.events),
            "owner_id": self.owner_id,
            "expires_at": self.expires_at,
            "purged_at": self.purged_at,
        }


class DownloadJobService:
    """Thread-backed background runner for datasource downloads."""

    TERMINAL_STATES = {"completed", "failed", "canceled"}
    RETRYABLE_STATES = {"failed", "canceled"}
    INTERRUPTED_STATES = {"queued", "running", "cancel_requested"}
    _EVENTS_MAX = 300

    def __init__(
        self,
        download_service: Optional[DownloadService] = None,
        max_workers: int = 2,
        storage_path: Optional[str | Path] = None,
        source_concurrency_limits: Optional[Mapping[str, int]] = None,
        default_source_concurrency: Optional[int] = None,
        policy: Optional[JobPolicy] = None,
    ):
        self._policy = policy or JobPolicy()
        self._max_workers = max(1, int(max_workers))
        # Revezamento (só com política): fila própria, despachada por dono.
        self._pending: List[str] = []
        self._running_total = 0
        self._running_by_owner: Dict[str, int] = {}
        # Ordem do último despacho por dono, para o rodízio.
        self._dispatch_seq = 0
        self._last_dispatch: Dict[str, int] = {}
        self._download_service = download_service or DownloadService()
        self._jobs: Dict[str, DownloadJob] = {}
        self._lock = threading.RLock()
        self._storage_path = Path(storage_path) if storage_path else None
        self._source_limits = self._normalize_source_limits(source_concurrency_limits)
        self._default_source_concurrency = max(
            1,
            int(default_source_concurrency or max_workers),
        )
        self._source_semaphores: Dict[str, threading.Semaphore] = {}
        # Chamado fora da trava a cada coleta que falha, com a exceção original
        # (o modo hospedado grava categoria e traceback no banco).
        self.error_hook: Optional[Callable[[DownloadJob, BaseException, ErrorInfo], None]] = None
        # Rota do espelho (modo hospedado): para a fonte cuja origem está fora do
        # ar e que tem cópia local, estima e coleta da cópia em vez da origem.
        # Interface: handles(source) -> bool, discover(source, **params) e
        # run(source, progress_callback=..., **params).
        self.mirror: Optional[Any] = None

        if self._storage_path is not None:
            self._storage_path.parent.mkdir(parents=True, exist_ok=True)
            self._load_persisted_jobs()

        self._executor = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="guaraci-job",
        )

    def create_job(
        self,
        source: str,
        params: Optional[Dict[str, object]] = None,
        *,
        owner_id: Optional[str] = None,
        daily_limit: Optional[int] = None,
    ) -> DownloadJob:
        parsed_params = dict(params or {})
        normalized_source = source.strip().lower()
        job_id = uuid4().hex
        self._confine_output_dir(parsed_params, owner_id, job_id)
        self._download_service.validate_source_params(normalized_source, parsed_params)
        with self._lock:
            # Checagem barata antes da estimativa de volume, que consulta a fonte.
            self._check_limits_locked(owner_id, daily_limit)
        self._precheck_volume(normalized_source, parsed_params)

        job = DownloadJob(
            job_id=job_id,
            source=normalized_source,
            params=parsed_params,
            status="queued",
            progress=0.0,
            created_at=self._utcnow(),
            attempt=1,
            retry_of=None,
            owner_id=owner_id,
        )

        with self._lock:
            self._check_limits_locked(owner_id, daily_limit)
            self._jobs[job.job_id] = job
            self._append_event_locked(job, level="info", message="Job queued.", event="queued")
            self._persist_jobs_locked()
            self._enqueue_locked(job.job_id)

        return self.get_job(job.job_id)

    def cancel_job(self, job_id: str, *, owner_id: Optional[str] = None) -> DownloadJob:
        with self._lock:
            job = self._owned_job_locked(job_id, owner_id)

            if job.status in self.TERMINAL_STATES:
                return self._clone(job)

            if job.status == "queued":
                if job_id in self._pending:
                    self._pending.remove(job_id)
                self._mark_canceled_locked(job, message="Canceled by user.")
                self._append_event_locked(
                    job,
                    level="warning",
                    message="Queued job canceled before start.",
                    event="canceled",
                )
                self._persist_jobs_locked()
                return self._clone(job)

            job.cancel_requested = True
            job.status = "cancel_requested"
            job.error = "Cancellation requested by user."
            job.error_retryable = True
            self._append_event_locked(
                job,
                level="warning",
                message="Cancellation requested.",
                event="cancel_requested",
            )
            self._persist_jobs_locked()
            return self._clone(job)

    def retry_job(
        self, job_id: str, *, owner_id: Optional[str] = None, daily_limit: Optional[int] = None
    ) -> DownloadJob:
        with self._lock:
            previous = self._owned_job_locked(job_id, owner_id)

        if previous.status not in self.RETRYABLE_STATES:
            raise ValueError(
                f"Cannot retry job '{job_id}' with status '{previous.status}'. "
                f"Retry allowed only for: {', '.join(sorted(self.RETRYABLE_STATES))}."
            )
        
        if not previous.error_retryable:
            raise ValueError(
                f"Job '{job_id}' failed with a non-retryable error. Check parameters or configuration before trying again."
            )

        params = dict(previous.params)
        retried_id = uuid4().hex
        self._confine_output_dir(params, previous.owner_id, retried_id)
        self._download_service.validate_source_params(previous.source, params)

        retried = DownloadJob(
            job_id=retried_id,
            source=previous.source,
            params=params,
            status="queued",
            progress=0.0,
            created_at=self._utcnow(),
            attempt=previous.attempt + 1,
            retry_of=previous.job_id,
            owner_id=previous.owner_id,
        )
        with self._lock:
            self._check_limits_locked(previous.owner_id, daily_limit)
            self._jobs[retried.job_id] = retried
            self._append_event_locked(
                retried,
                level="info",
                message=f"Retry created from {previous.job_id}.",
                event="retry_created",
            )
            self._persist_jobs_locked()
            self._enqueue_locked(retried.job_id)

        return self.get_job(retried.job_id)

    def get_job(self, job_id: str, *, owner_id: Optional[str] = None) -> DownloadJob:
        with self._lock:
            return self._clone(self._owned_job_locked(job_id, owner_id))

    def list_jobs(self, limit: int = 50, *, owner_id: Optional[str] = None) -> List[DownloadJob]:
        with self._lock:
            items = [
                item
                for item in self._jobs.values()
                if owner_id is None or item.owner_id == owner_id
            ]
            items.sort(key=lambda item: item.created_at, reverse=True)
            return [self._clone(item) for item in items[: max(limit, 0)]]

    def get_job_logs(
        self, job_id: str, limit: int = 200, *, owner_id: Optional[str] = None
    ) -> List[Dict[str, object]]:
        with self._lock:
            events = self._owned_job_locked(job_id, owner_id).events
            if limit <= 0:
                return []
            return [dict(item) for item in events[-limit:]]

    def get_job_output_info(
        self, job_id: str, *, owner_id: Optional[str] = None
    ) -> Dict[str, object]:
        job = self.get_job(job_id, owner_id=owner_id)
        output_dir = self._detect_output_dir(job)
        host_output_dir = self._detect_host_output_dir(output_dir)
        result_payload = job.result.to_dict() if job.result else {}
        exported_files = result_payload.get("exported_files")
        materialized_paths = result_payload.get("materialized_paths")
        return {
            "job_id": job.job_id,
            "status": job.status,
            "output_dir": output_dir,
            "host_output_dir": host_output_dir,
            "manifest_path": job.result.manifest_path if job.result else None,
            "output_format": result_payload.get("output_format"),
            "export_warning": result_payload.get("export_warning"),
            "exported_files": (
                list(exported_files) if isinstance(exported_files, list) else []
            ),
            "materialized_paths": (
                list(materialized_paths) if isinstance(materialized_paths, list) else []
            ),
            "available": output_dir is not None and job.purged_at is None,
            "expires_at": job.expires_at,
            "purged_at": job.purged_at,
        }

    def open_job_output_dir(self, job_id: str) -> Dict[str, object]:
        output = self.get_job_output_info(job_id)
        output_dir = output["output_dir"]
        if not output_dir:
            raise ValueError("Output directory not available for this job yet.")

        folder = Path(str(output_dir)).resolve()
        ensure_allowed_output_dir(folder)

        if Path("/.dockerenv").exists():
            host_output_dir = output.get("host_output_dir")
            host_hint = (
                f" Host path: {host_output_dir}."
                if host_output_dir
                else ""
            )
            return {
                "opened": False,
                "output_dir": str(folder),
                "host_output_dir": host_output_dir,
                "message": (
                    "Running in Docker: open folder from host using the path shown above."
                    + host_hint
                ),
            }

        if not folder.exists() or not folder.is_dir():
            raise FileNotFoundError(f"Output directory does not exist: {folder}")

        try:
            system = platform.system().lower()
            if system.startswith("win"):
                subprocess.Popen(["explorer", str(folder)])
            elif system == "darwin":
                subprocess.Popen(["open", str(folder)])
            else:
                subprocess.Popen(["xdg-open", str(folder)])
        except OSError:
            return {
                "opened": False,
                "output_dir": str(folder),
                "host_output_dir": output.get("host_output_dir"),
                "message": (
                    "Could not open folder automatically in this environment. "
                    "Use the output path shown above."
                ),
            }

        return {
            "opened": True,
            "output_dir": str(folder),
            "host_output_dir": output.get("host_output_dir"),
            "message": "Folder open command executed.",
        }

    # ------------------------------------------------------------------
    # Modo hospedado: dono, cotas, revezamento e expiração das saídas.
    # Sem política (modo local) todos estes pontos são neutros.
    # ------------------------------------------------------------------

    @property
    def policy(self) -> JobPolicy:
        return self._policy

    def _owned_job_locked(self, job_id: str, owner_id: Optional[str]) -> DownloadJob:
        job = self._jobs.get(job_id)
        # Job de outra pessoa responde como inexistente: não revela que existe.
        if job is None or (owner_id is not None and job.owner_id != owner_id):
            raise KeyError(job_id)
        return job

    def _confine_output_dir(
        self, params: Dict[str, object], owner_id: Optional[str], job_id: str
    ) -> None:
        root = self._policy.output_root
        if root is None or owner_id is None:
            return
        # A pasta vem do servidor, nunca do usuário.
        params["output_dir"] = str(Path(root) / "users" / str(owner_id) / job_id)

    def owner_usage(self, owner_id: str) -> Dict[str, int]:
        with self._lock:
            return self._owner_usage_locked(owner_id)

    def _owner_usage_locked(self, owner_id: Optional[str]) -> Dict[str, int]:
        cutoff = datetime.now(timezone.utc) - timedelta(days=1)
        active = 0
        last_day = 0
        for job in self._jobs.values():
            if job.owner_id != owner_id:
                continue
            if job.status not in self.TERMINAL_STATES:
                active += 1
            created = self._parse_ts(job.created_at)
            if created is not None and created >= cutoff:
                last_day += 1
        return {"active": active, "last_24h": last_day}

    def _check_limits_locked(self, owner_id: Optional[str], daily_limit: Optional[int] = None) -> None:
        """``daily_limit`` substitui o teto diário da política (cota própria do usuário)."""
        policy = self._policy
        per_day = daily_limit if daily_limit is not None else policy.max_jobs_per_day
        if policy.max_active_global is not None:
            active_total = sum(
                1 for job in self._jobs.values() if job.status not in self.TERMINAL_STATES
            )
            if active_total >= policy.max_active_global:
                raise JobLimitError(
                    "A fila do servidor está cheia. Tente de novo em alguns minutos.",
                    status_code=503,
                )
        if policy.min_free_disk_bytes is not None and policy.output_root is not None:
            root = Path(policy.output_root)
            root.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(root).free < policy.min_free_disk_bytes:
                raise JobLimitError(
                    "O servidor está sem espaço livre para novas coletas no momento.",
                    status_code=503,
                )
        if owner_id is None:
            return
        usage = self._owner_usage_locked(owner_id)
        if policy.max_active_per_owner is not None and usage["active"] >= policy.max_active_per_owner:
            raise JobLimitError(
                f"Você já tem {usage['active']} coleta(s) em andamento ou na fila "
                f"(limite {policy.max_active_per_owner}). Aguarde terminar ou cancele uma."
            )
        if per_day is not None and usage["last_24h"] >= per_day:
            noun = "coleta" if per_day == 1 else "coletas"
            raise JobLimitError(f"Limite de {per_day} {noun} em 24 horas atingido.")

    def _precheck_volume(self, source: str, params: Dict[str, object]) -> None:
        """Recusa antes da fila a coleta cujo volume estimado passa do teto.

        Só vale para fontes com estimativa (``supports_discovery``). Falha da
        estimativa não bloqueia: o corte em execução cobre esse caso.
        """
        cap = self._policy.max_job_bytes
        if cap is None:
            return
        service = self._download_service
        try:
            route = self.mirror
            if route is not None and route.handles(source):
                estimate = route.discover(source, **params)
            elif not service.supports_discovery(source):
                return
            else:
                estimate = service.discover(source, fetch_sizes=True, **params)
        except Exception:  # noqa: BLE001 - a estimativa é melhor esforço
            return
        total = int(estimate.get("total_size_bytes") or 0) if isinstance(estimate, dict) else 0
        if total > cap:
            raise JobLimitError(
                f"A coleta pedida soma cerca de {total / 1e9:.1f} GB, acima do limite de "
                f"{cap / 1e9:.1f} GB por coleta. Reduza o período, as UFs ou os grupos.",
                status_code=413,
            )

    def _runtime_limit_message(self, job: DownloadJob, elapsed: float) -> Optional[str]:
        policy = self._policy
        if policy.max_job_bytes is not None and job.bytes_downloaded > policy.max_job_bytes:
            return (
                f"A coleta passou do limite de {policy.max_job_bytes / 1e9:.1f} GB por coleta."
            )
        if policy.max_job_seconds is not None and elapsed > policy.max_job_seconds:
            return (
                f"A coleta passou do limite de {policy.max_job_seconds / 60:.0f} minutos por coleta."
            )
        return None

    def _set_expiry_locked(self, job: DownloadJob) -> None:
        ttl = self._policy.output_ttl_hours
        if ttl is None:
            return
        job.expires_at = (datetime.now(timezone.utc) + timedelta(hours=ttl)).isoformat()

    def _enqueue_locked(self, job_id: str) -> None:
        if not self._policy.fair_scheduling:
            self._executor.submit(self._run_job, job_id)
            return
        self._pending.append(job_id)
        self._dispatch_locked()

    def _dispatch_locked(self) -> None:
        """Despacha jobs da fila própria em rodízio entre os donos.

        Vaga global = ``max_workers``. Entre os jobs elegíveis (dono abaixo do
        teto por usuário), vence o dono com menos jobs rodando; no empate, o
        dono atendido há mais tempo e, por fim, o pedido mais antigo.
        """
        per_owner = self._policy.max_running_per_owner or self._max_workers
        while self._running_total < self._max_workers and self._pending:
            self._pending = [
                jid
                for jid in self._pending
                if jid in self._jobs and self._jobs[jid].status == "queued"
            ]
            best: Optional[str] = None
            best_key: Optional[tuple] = None
            for index, jid in enumerate(self._pending):
                owner = self._jobs[jid].owner_id or ""
                running = self._running_by_owner.get(owner, 0)
                if running >= per_owner:
                    continue
                key = (running, self._last_dispatch.get(owner, -1), index)
                if best_key is None or key < best_key:
                    best, best_key = jid, key
            if best is None:
                return
            self._pending.remove(best)
            owner = self._jobs[best].owner_id or ""
            self._running_total += 1
            self._running_by_owner[owner] = self._running_by_owner.get(owner, 0) + 1
            self._dispatch_seq += 1
            self._last_dispatch[owner] = self._dispatch_seq
            self._executor.submit(self._run_dispatched, best, owner)

    def _run_dispatched(self, job_id: str, owner: str) -> None:
        try:
            self._run_job(job_id)
        finally:
            with self._lock:
                self._running_total = max(0, self._running_total - 1)
                remaining = self._running_by_owner.get(owner, 1) - 1
                if remaining > 0:
                    self._running_by_owner[owner] = remaining
                else:
                    self._running_by_owner.pop(owner, None)
                self._dispatch_locked()

    def purge_expired_outputs(self, now: Optional[datetime] = None) -> List[str]:
        """Apaga as saídas vencidas dentro da raiz de saídas. Devolve os job_ids."""
        root = self._policy.output_root
        if root is None:
            return []
        root_resolved = Path(root).resolve()
        moment = now or datetime.now(timezone.utc)
        purged: List[str] = []
        with self._lock:
            candidates = [
                job
                for job in self._jobs.values()
                if job.purged_at is None
                and job.expires_at is not None
                and job.status in self.TERMINAL_STATES
                and (self._parse_ts(job.expires_at) or moment) <= moment
            ]
            targets = [(job.job_id, self._job_output_folder(job)) for job in candidates]
        for job_id, folder in targets:
            if folder is not None:
                resolved = folder.resolve()
                # Só apaga o que está dentro da raiz e não é a própria raiz.
                if resolved != root_resolved and resolved.is_relative_to(root_resolved):
                    shutil.rmtree(resolved, ignore_errors=True)
            purged.append(job_id)
        if purged:
            with self._lock:
                stamp = moment.isoformat()
                for job_id in purged:
                    if job_id in self._jobs:
                        self._jobs[job_id].purged_at = stamp
                self._persist_jobs_locked()
        return purged

    def job_output_folder(self, job_id: str, *, owner_id: Optional[str] = None) -> Optional[Path]:
        with self._lock:
            job = self._owned_job_locked(job_id, owner_id)
            if job.purged_at is not None:
                return None
            return self._job_output_folder(job)

    def _job_output_folder(self, job: DownloadJob) -> Optional[Path]:
        confined = job.params.get("output_dir") if self._policy.output_root else None
        raw = confined or self._detect_output_dir(job)
        return Path(str(raw)) if raw else None

    @staticmethod
    def _parse_ts(value: Optional[str]) -> Optional[datetime]:
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    def wait_for_job(self, job_id: str, timeout_seconds: float = 10.0) -> DownloadJob:
        deadline = time.time() + timeout_seconds
        while time.time() < deadline:
            job = self.get_job(job_id)
            if job.status in self.TERMINAL_STATES:
                return job
            time.sleep(0.01)
        raise TimeoutError(f"Timed out waiting for job {job_id}")

    def _notify_error(self, job: DownloadJob, exc: BaseException, info: ErrorInfo) -> None:
        hook = self.error_hook
        if hook is None:
            return
        try:
            hook(job, exc, info)
        except Exception:  # noqa: BLE001 - registrar a falha nunca derruba a fila
            pass

    def _run_job(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs[job_id]
            source = job.source

        source_semaphore = self._get_source_semaphore(source)
        # Aquisição com polling: um job cancelado ainda na fila não pode ficar
        # bloqueado no semáforo da fonte segurando um worker do pool.
        while not source_semaphore.acquire(timeout=0.5):
            with self._lock:
                job = self._jobs.get(job_id)
                if job is None:
                    return
                if job.cancel_requested or job.status == "canceled":
                    if job.status != "canceled":
                        self._mark_canceled_locked(job, message="Canceled by user.")
                        self._append_event_locked(
                            job,
                            level="warning",
                            message="Job canceled while waiting for source slot.",
                            event="canceled",
                        )
                        self._persist_jobs_locked()
                    return
        started_monotonic = time.monotonic()
        per_file_bytes: Dict[str, int] = {}
        per_file_totals: Dict[str, int] = {}
        completed_files: set[str] = set()
        progress_log_state = {"last_persist_ts": 0.0}
        # Bytes de API: o medidor é por thread, então só a thread que roda a
        # coleta o consulta (a base zera o que a thread acumulou em jobs antes).
        run_thread = threading.get_ident()
        api_meter = {"base": api_bytes_total(), "seen": 0}

        def sync_api_bytes_locked(running_job: DownloadJob) -> None:
            if threading.get_ident() != run_thread:
                return
            used = max(0, api_bytes_total() - api_meter["base"])
            delta = used - api_meter["seen"]
            if delta > 0:
                api_meter["seen"] = used
                running_job.api_bytes += delta
                running_job.bytes_downloaded += delta

        def progress_callback(event_payload: Dict[str, object]) -> None:
            now = time.monotonic()
            with self._lock:
                if job_id not in self._jobs:
                    return
                running_job = self._jobs[job_id]
                sync_api_bytes_locked(running_job)
                self._apply_progress_event_locked(
                    running_job,
                    event_payload,
                    now,
                    started_monotonic,
                    per_file_bytes,
                    per_file_totals,
                    completed_files,
                )
                should_persist = (now - progress_log_state["last_persist_ts"]) >= 0.5
                if str(event_payload.get("event", "")) in {
                    "file_completed",
                    "file_failed",
                    "file_skipped",
                    "download_complete",
                }:
                    should_persist = True
                if should_persist:
                    self._persist_jobs_locked()
                    progress_log_state["last_persist_ts"] = now
                cancel_now = running_job.cancel_requested
                limit_message = self._runtime_limit_message(running_job, now - started_monotonic)
            if limit_message is not None:
                raise JobLimitExceeded(limit_message)
            if cancel_now:
                # Aborta o download em andamento de verdade: a exceção sobe
                # pela pilha da datasource até o handler de cancelamento.
                raise JobCancelledError(job_id)

        try:
            with self._lock:
                job = self._jobs[job_id]
                if job.status == "canceled":
                    return
                job.status = "running"
                job.started_at = job.started_at or self._utcnow()
                job.progress = 0.0
                source = job.source
                params = dict(job.params)
                job.error = None
                self._append_event_locked(job, level="info", message="Job started.", event="started")
                self._persist_jobs_locked()

            try:
                try:
                    route = self.mirror
                    if route is not None and route.handles(source):
                        result = route.run(source, progress_callback=progress_callback, **params)
                    else:
                        result = self._download_service.run(
                            source,
                            progress_callback=progress_callback,
                            **params,
                        )
                finally:
                    with self._lock:
                        if job_id in self._jobs:
                            sync_api_bytes_locked(self._jobs[job_id])
            except JobLimitExceeded as exc:
                with self._lock:
                    job = self._jobs[job_id]
                    job.status = "failed"
                    job.finished_at = self._utcnow()
                    job.error = str(exc)
                    job.error_retryable = False
                    job.error_category = "limit"
                    self._append_event_locked(
                        job, level="error", message=f"Job stopped: {exc}", event="limit_exceeded"
                    )
                    job.elapsed_seconds = max(0.0, time.monotonic() - started_monotonic)
                    job.eta_seconds = None
                    self._set_expiry_locked(job)
                    self._persist_jobs_locked()
                return
            except JobCancelledError:
                with self._lock:
                    job = self._jobs[job_id]
                    self._mark_canceled_locked(job, message="Canceled by user.")
                    self._append_event_locked(
                        job,
                        level="warning",
                        message="Job canceled: in-flight download aborted.",
                        event="canceled",
                    )
                    job.elapsed_seconds = max(0.0, time.monotonic() - started_monotonic)
                    job.eta_seconds = None
                    self._persist_jobs_locked()
                return
            except Exception as exc:
                info = classify(exc)
                failed_now = False
                with self._lock:
                    job = self._jobs[job_id]
                    if job.cancel_requested:
                        self._mark_canceled_locked(job, message="Canceled by user.")
                        self._append_event_locked(
                            job,
                            level="warning",
                            message="Job canceled during execution.",
                            event="canceled",
                        )
                    else:
                        job.status = "failed"
                        # Sem 100%: falha antes de começar não pode parecer coleta
                        # concluída; o progresso fica onde parou.
                        job.finished_at = self._utcnow()
                        job.error = str(exc)
                        job.error_category = info.category
                        if hasattr(exc, "retryable"):
                            job.error_retryable = bool(getattr(exc, "retryable", True))
                        else:
                            job.error_retryable = info.retryable
                        self._append_event_locked(
                            job,
                            level="error",
                            message=f"Job failed [{info.category}]: {exc}",
                            event="failed",
                        )
                        failed_now = True
                    job.elapsed_seconds = max(0.0, time.monotonic() - started_monotonic)
                    job.eta_seconds = None
                    self._persist_jobs_locked()
                if failed_now:
                    self._notify_error(job, exc, info)
                return

            with self._lock:
                job = self._jobs[job_id]
                if job.cancel_requested:
                    self._mark_canceled_locked(job, message="Canceled by user.")
                    self._append_event_locked(
                        job,
                        level="warning",
                        message="Job canceled before completion.",
                        event="canceled",
                    )
                else:
                    job.finished_at = self._utcnow()
                    job.result = result
                    job.output_dir = self._detect_output_dir(job)
                    self._set_expiry_locked(job)
                    if result.status == "failed":
                        job.status = "failed"
                        job.error = (
                            "Download finished with no successful files. "
                            f"Failed files: {result.failed_count}."
                        )
                        job.error_category = "no_files"
                        self._append_event_locked(
                            job,
                            level="error",
                            message=job.error,
                            event="failed",
                        )
                    else:
                        job.status = "completed"
                        job.progress = 100.0
                        job.error = None
                        job.error_category = None
                        self._mark_incomplete_locked(job, result)
                        # Os avisos da coleta (truncamento no limite de páginas,
                        # recorte sem registros) viram eventos do job: antes
                        # ficavam só no manifesto em disco e a interface exibia
                        # uma conclusão limpa.
                        for warning in getattr(result, "warnings", []) or []:
                            self._append_event_locked(
                                job,
                                level="warning",
                                message=str(warning),
                                event="warning",
                            )
                        completion_message = "Job completed successfully."
                        if result.status == "partial_success":
                            if getattr(result, "truncated", False):
                                completion_message = (
                                    "Job completed with partial success: the collection "
                                    "stopped at its page limit before exhausting the "
                                    "source, so the result is incomplete."
                                )
                            else:
                                completion_message = (
                                    "Job completed with partial success. "
                                    f"Failures: {result.failed_count}."
                                )
                        self._append_event_locked(
                            job,
                            level="info",
                            message=completion_message,
                            event="completed",
                        )
                job.elapsed_seconds = max(0.0, time.monotonic() - started_monotonic)
                job.eta_seconds = None
                self._persist_jobs_locked()
        finally:
            source_semaphore.release()

    def _apply_progress_event_locked(
        self,
        job: DownloadJob,
        event_payload: Dict[str, object],
        now: float,
        started_monotonic: float,
        per_file_bytes: Dict[str, int],
        per_file_totals: Dict[str, int],
        completed_files: set[str],
    ) -> None:
        event = str(event_payload.get("event", "progress"))
        file_key = self._event_file_key(event_payload)

        docs_total = self._to_int(event_payload.get("documents_total"), default=job.files_total)
        if docs_total > 0:
            job.files_total = docs_total
        files_completed_hint = self._to_int(
            event_payload.get("files_completed"),
            default=job.files_completed,
        )
        if files_completed_hint > job.files_completed:
            job.files_completed = min(files_completed_hint, max(job.files_total, files_completed_hint))

        if event in {"file_start", "file_progress", "file_completed", "file_failed", "file_skipped"}:
            current_file = event_payload.get("file_path") or event_payload.get("url")
            if current_file is not None:
                job.current_file = self._short_name(current_file)

        if event in {"file_progress", "file_completed"} and file_key:
            new_file_bytes = self._to_int(event_payload.get("file_bytes_downloaded"), default=0)
            previous_file_bytes = per_file_bytes.get(file_key, 0)
            if new_file_bytes < previous_file_bytes:
                previous_file_bytes = 0
            delta = max(0, new_file_bytes - previous_file_bytes)
            if delta > 0:
                job.bytes_downloaded += delta
                per_file_bytes[file_key] = new_file_bytes

            file_total_bytes = self._to_int(event_payload.get("file_total_bytes"), default=0)
            if file_total_bytes > 0:
                previous_total = per_file_totals.get(file_key, 0)
                if job.bytes_total is None:
                    job.bytes_total = 0
                if file_total_bytes > previous_total:
                    job.bytes_total += file_total_bytes - previous_total
                    per_file_totals[file_key] = file_total_bytes

        if event in {"file_completed", "file_failed", "file_skipped"} and file_key:
            if file_key not in completed_files:
                completed_files.add(file_key)
                # O evento pode já trazer a contagem (``files_completed``,
                # aplicada acima); somar 1 por cima contava o arquivo duas
                # vezes e a gaveta mostrava "2 / 1".
                job.files_completed = max(job.files_completed, len(completed_files))

        if event == "download_complete":
            output_dir = event_payload.get("output_dir")
            if output_dir:
                job.output_dir = str(output_dir)

        self._recompute_progress_locked(job, event_payload, now, started_monotonic)

        should_append = event in {
            "download_start",
            "file_start",
            "file_completed",
            "file_failed",
            "file_skipped",
            "file_extracted",
            "download_complete",
        }

        if should_append:
            message = self._event_to_message(job, event_payload)
            level = "info"
            if event in {"file_failed"}:
                level = "error"
            elif event in {"file_skipped", "cancel_requested"}:
                level = "warning"
            self._append_event_locked(job, level=level, message=message, event=event)

    def _recompute_progress_locked(
        self,
        job: DownloadJob,
        event_payload: Dict[str, object],
        now: float,
        started_monotonic: float,
    ) -> None:
        progress_candidates: List[float] = []

        if job.files_total > 0:
            progress_candidates.append((job.files_completed / job.files_total) * 100.0)

        if job.bytes_total is not None and job.bytes_total > 0:
            file_bytes_done = max(0, job.bytes_downloaded - job.api_bytes)
            progress_candidates.append((file_bytes_done / job.bytes_total) * 100.0)

        doc_index = self._to_int(event_payload.get("document_index"), default=0)
        docs_total = self._to_int(event_payload.get("documents_total"), default=0)
        file_bytes = self._to_int(event_payload.get("file_bytes_downloaded"), default=0)
        file_total = self._to_int(event_payload.get("file_total_bytes"), default=0)
        if doc_index > 0 and docs_total > 0 and file_total > 0:
            frac = min(1.0, max(0.0, file_bytes / file_total))
            progress_candidates.append(((doc_index - 1 + frac) / docs_total) * 100.0)

        if progress_candidates:
            job.progress = min(99.5, max(progress_candidates))

        job.elapsed_seconds = max(0.0, now - started_monotonic)
        if job.progress > 0.0 and job.progress < 100.0:
            job.eta_seconds = job.elapsed_seconds * ((100.0 - job.progress) / job.progress)
        else:
            job.eta_seconds = None

    def _event_to_message(self, job: DownloadJob, event_payload: Dict[str, object]) -> str:
        event = str(event_payload.get("event", "progress"))
        file_path = event_payload.get("file_path") or event_payload.get("url")
        file_name = self._short_name(file_path)
        if event == "download_start":
            total = self._to_int(event_payload.get("documents_total"), default=0)
            if total <= 0:
                return "Download started. The source does not report a total up front."
            return f"Download started. Files to process: {total}."
        if event == "file_start":
            return f"Starting download: {file_name}."
        if event == "file_progress":
            return f"Progress updated ({job.progress:.1f}%)."
        if event == "file_completed":
            return f"Finished download: {file_name}."
        if event == "file_extracted":
            extracted_dir = event_payload.get("extracted_dir")
            return f"Extracted archive to {self._short_name(extracted_dir)}."
        if event == "file_failed":
            error = event_payload.get("error")
            return f"Download failed: {file_name} ({error})"
        if event == "file_skipped":
            reason = event_payload.get("reason", "unknown")
            return f"Skipped {file_name} (reason: {reason})."
        if event == "download_complete":
            pages_scanned = self._to_int(event_payload.get("pages_scanned"), default=0)
            downloaded = self._to_int(event_payload.get("downloaded_count"), default=0)
            if pages_scanned > 0:
                return (
                    "Download pipeline completed. "
                    f"Pages processed: {pages_scanned}. Records downloaded: {downloaded}."
                )
            return "Download pipeline completed."
        return f"Event: {event}."

    @staticmethod
    def _short_name(path_or_url: object) -> str:
        if path_or_url is None:
            return "--"
        raw = str(path_or_url).strip()
        if not raw:
            return "--"
        return Path(raw).name or raw

    @staticmethod
    def _event_file_key(event_payload: Dict[str, object]) -> Optional[str]:
        file_path = event_payload.get("file_path")
        if file_path:
            return str(file_path)
        url = event_payload.get("url")
        if url:
            return str(url)
        return None

    @staticmethod
    def _mark_incomplete_locked(job: DownloadJob, result: JobResult) -> None:
        """Registra no job o motivo de a coleta ter saído incompleta, se saiu."""
        job.warnings = [str(w) for w in getattr(result, "warnings", []) or []]
        metadata = result.metadata if isinstance(result.metadata, dict) else {}
        stopped = metadata.get("stopped_endpoints")
        if getattr(result, "truncated", False):
            job.incomplete = True
            job.incomplete_reason = "page_limit"
            limit = metadata.get("max_pages")
            try:
                job.incomplete_limit = int(limit) if limit else None
            except (TypeError, ValueError):
                job.incomplete_limit = None
        elif isinstance(stopped, list) and stopped:
            job.incomplete = True
            job.incomplete_reason = "origin_stopped"
            job.incomplete_limit = None
        else:
            job.incomplete = False
            job.incomplete_reason = None
            job.incomplete_limit = None

    def _mark_canceled_locked(self, job: DownloadJob, message: str) -> None:
        job.status = "canceled"
        job.cancel_requested = True
        job.finished_at = self._utcnow()
        job.result = None
        job.error = message
        job.error_retryable = True
        job.error_category = None
        job.eta_seconds = None

    def _get_source_semaphore(self, source: str) -> threading.Semaphore:
        normalized = source.strip().lower()
        with self._lock:
            semaphore = self._source_semaphores.get(normalized)
            if semaphore is not None:
                return semaphore

            limit = self._source_limits.get(normalized, self._default_source_concurrency)
            semaphore = threading.Semaphore(max(1, limit))
            self._source_semaphores[normalized] = semaphore
            return semaphore

    @staticmethod
    def _normalize_source_limits(
        source_concurrency_limits: Optional[Mapping[str, int]],
    ) -> Dict[str, int]:
        normalized: Dict[str, int] = {}
        if not source_concurrency_limits:
            return normalized
        for source, raw_limit in source_concurrency_limits.items():
            limit = int(raw_limit)
            if limit <= 0:
                raise ValueError(
                    f"Invalid concurrency limit for source '{source}': {raw_limit}. "
                    "Limit must be >= 1."
                )
            normalized[source.strip().lower()] = limit
        return normalized

    def _detect_output_dir(self, job: DownloadJob) -> Optional[str]:
        if job.output_dir:
            return job.output_dir
        if job.result is None:
            return None
        from_metadata = job.result.metadata.get("output_dir")
        if from_metadata:
            return str(from_metadata)
        if job.result.manifest_path:
            manifest = Path(job.result.manifest_path)
            return str(manifest.parent)
        return None

    @staticmethod
    def _detect_host_output_dir(output_dir: Optional[str]) -> Optional[str]:
        if not output_dir:
            return None
        resolved = str(Path(output_dir).resolve())

        mappings = [
            (
                os.getenv("GUARACI_CONTAINER_DOWNLOADS_ROOT", "/downloads"),
                os.getenv("GUARACI_HOST_DOWNLOADS_ROOT"),
            ),
            (
                os.getenv("GUARACI_CONTAINER_APP_ROOT", "/app"),
                os.getenv("GUARACI_HOST_APP_ROOT"),
            ),
        ]

        for container_root_raw, host_root in mappings:
            if not host_root:
                continue
            container_root = str(container_root_raw or "").rstrip("/")
            if not container_root:
                continue
            prefix = f"{container_root}/"
            if resolved == container_root:
                suffix = ""
            elif resolved.startswith(prefix):
                suffix = resolved[len(prefix) :]
            else:
                continue

            host_sep = "\\" if ("\\" in host_root or ":" in host_root) else "/"
            host_root_clean = host_root.rstrip("\\/")
            if not suffix:
                return host_root_clean
            mapped_suffix = suffix.replace("/", host_sep)
            return f"{host_root_clean}{host_sep}{mapped_suffix}"

        return None

    @staticmethod
    def _clone(job: DownloadJob) -> DownloadJob:
        return DownloadJob(
            job_id=job.job_id,
            source=job.source,
            params=dict(job.params),
            status=job.status,
            progress=job.progress,
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
            result=job.result,
            error=job.error,
            error_retryable=job.error_retryable,
            error_category=job.error_category,
            cancel_requested=job.cancel_requested,
            attempt=job.attempt,
            retry_of=job.retry_of,
            current_file=job.current_file,
            files_total=job.files_total,
            files_completed=job.files_completed,
            bytes_downloaded=job.bytes_downloaded,
            bytes_total=job.bytes_total,
            api_bytes=job.api_bytes,
            warnings=list(job.warnings),
            incomplete=job.incomplete,
            incomplete_reason=job.incomplete_reason,
            incomplete_limit=job.incomplete_limit,
            elapsed_seconds=job.elapsed_seconds,
            eta_seconds=job.eta_seconds,
            output_dir=job.output_dir,
            events=[dict(item) for item in job.events],
            owner_id=job.owner_id,
            expires_at=job.expires_at,
            purged_at=job.purged_at,
        )

    def _append_event_locked(
        self,
        job: DownloadJob,
        *,
        level: str,
        message: str,
        event: str,
    ) -> None:
        job.events.append(
            {
                "timestamp_utc": self._utcnow_compact(),
                "event": event,
                "level": level,
                "message": message,
            }
        )
        if len(job.events) > self._EVENTS_MAX:
            job.events = job.events[-self._EVENTS_MAX :]

    @staticmethod
    def _utcnow() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _utcnow_compact() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _to_jsonable(value: object) -> object:
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        if isinstance(value, dict):
            return {str(key): DownloadJobService._to_jsonable(item) for key, item in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [DownloadJobService._to_jsonable(item) for item in value]
        return str(value)

    def _persist_jobs_locked(self) -> None:
        if self._storage_path is None:
            return
        payload = [
            self._to_jsonable(item.to_dict())
            for item in sorted(self._jobs.values(), key=lambda job: job.created_at)
        ]
        tmp_path = self._storage_path.with_suffix(f"{self._storage_path.suffix}.tmp")
        tmp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        replace_with_retry(tmp_path, self._storage_path)

    def _load_persisted_jobs(self) -> None:
        if self._storage_path is None or not self._storage_path.exists():
            return

        try:
            raw = json.loads(self._storage_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(raw, list):
            return

        changed = False
        for item in raw:
            if not isinstance(item, dict):
                continue
            job = self._job_from_payload(item)
            if job.status in self.INTERRUPTED_STATES:
                job.status = "failed"
                job.finished_at = job.finished_at or self._utcnow()
                job.error = job.error or "Job interrupted by process restart."
                job.error_category = job.error_category or "internal"
                job.eta_seconds = None
                self._append_event_locked(
                    job,
                    level="warning",
                    message="Job interrupted by process restart.",
                    event="interrupted",
                )
                if job.expires_at is None:
                    # Sem prazo, a saída parcial nunca entraria na faxina.
                    self._set_expiry_locked(job)
                changed = True
            if not job.output_dir:
                job.output_dir = self._detect_output_dir(job)
            self._jobs[job.job_id] = job

        if changed:
            with self._lock:
                self._persist_jobs_locked()

    def _job_from_payload(self, payload: Dict[str, object]) -> DownloadJob:
        source = str(payload.get("source", "unknown"))
        result_payload = payload.get("result")
        result = (
            JobResult.from_payload(source=source, payload=result_payload)
            if isinstance(result_payload, dict)
            else None
        )
        params = payload.get("params")
        parsed_params = params if isinstance(params, dict) else {}
        started_at = self._optional_str(payload.get("started_at"))
        finished_at = self._optional_str(payload.get("finished_at"))
        error = self._optional_str(payload.get("error"))
        retry_of = self._optional_str(payload.get("retry_of"))

        events_raw = payload.get("events")
        parsed_events: List[Dict[str, object]] = []
        if isinstance(events_raw, list):
            for item in events_raw:
                if isinstance(item, dict):
                    parsed_events.append({str(k): v for k, v in item.items()})

        return DownloadJob(
            job_id=str(payload.get("job_id", uuid4().hex)),
            source=source,
            params=parsed_params,
            status=str(payload.get("status", "failed")),
            progress=self._to_float(payload.get("progress"), default=0.0),
            created_at=str(payload.get("created_at", self._utcnow())),
            started_at=started_at,
            finished_at=finished_at,
            result=result,
            error=error,
            error_retryable=bool(payload.get("error_retryable", True)),
            error_category=self._optional_str(payload.get("error_category")),
            cancel_requested=bool(payload.get("cancel_requested", False)),
            attempt=self._to_int(payload.get("attempt"), default=1),
            retry_of=retry_of,
            current_file=self._optional_str(payload.get("current_file")),
            files_total=self._to_int(payload.get("files_total"), default=0),
            files_completed=self._to_int(payload.get("files_completed"), default=0),
            bytes_downloaded=self._to_int(payload.get("bytes_downloaded"), default=0),
            bytes_total=self._optional_int(payload.get("bytes_total")),
            api_bytes=self._to_int(payload.get("api_bytes"), default=0),
            warnings=[
                str(item)
                for item in (payload.get("warnings") or [])
                if isinstance(payload.get("warnings"), list)
            ],
            incomplete=bool(payload.get("incomplete", False)),
            incomplete_reason=self._optional_str(payload.get("incomplete_reason")),
            incomplete_limit=self._optional_int(payload.get("incomplete_limit")),
            elapsed_seconds=self._to_float(payload.get("elapsed_seconds"), default=0.0),
            eta_seconds=self._optional_float(payload.get("eta_seconds")),
            output_dir=self._optional_str(payload.get("output_dir")),
            events=parsed_events,
            owner_id=self._optional_str(payload.get("owner_id")),
            expires_at=self._optional_str(payload.get("expires_at")),
            purged_at=self._optional_str(payload.get("purged_at")),
        )

    @staticmethod
    def _optional_str(value: object) -> Optional[str]:
        if value is None:
            return None
        return str(value)

    @staticmethod
    def _to_float(value: object, default: float = 0.0) -> float:
        try:
            return float(value) if value is not None else default
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _optional_float(value: object) -> Optional[float]:
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _to_int(value: object, default: int = 1) -> int:
        try:
            return int(value) if value is not None else default
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _optional_int(value: object) -> Optional[int]:
        if value is None:
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
