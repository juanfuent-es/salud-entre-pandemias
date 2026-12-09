"""Cola de trabajos en memoria con estados que la interfaz consulta."""

from __future__ import annotations

import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

# Estados: queued → downloading → processing → done | error | cancelled
ACTIVE = {"queued", "downloading", "processing"}


class JobCancelled(Exception):
    pass


@dataclass
class Job:
    kind: str  # youtube | drive
    title: str
    source: str
    option: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    status: str = "queued"
    progress: float | None = None
    message: str = "En cola"
    files: list[dict[str, object]] = field(default_factory=list)
    error: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    cancel_requested: bool = False

    def public(self) -> dict[str, object]:
        data = asdict(self)
        data.pop("cancel_requested")
        return data


class JobContext:
    """Lo que recibe cada tarea para informar su avance."""

    def __init__(self, manager: "JobManager", job: Job) -> None:
        self._manager = manager
        self.job = job

    def update(self, status: str | None = None, message: str | None = None, progress: float | None = -1.0) -> None:
        """``progress=-1`` deja el valor anterior; ``None`` lo borra (barra indeterminada)."""
        self.check_cancelled()
        changes: dict[str, object] = {}
        if status:
            changes["status"] = status
        if message is not None:
            changes["message"] = message
        if progress is None or progress >= 0:
            changes["progress"] = progress
        self._manager._update(self.job.id, **changes)

    def check_cancelled(self) -> None:
        if self.job.cancel_requested:
            raise JobCancelled()

    def add_files(self, paths: list[Path]) -> None:
        files = [{"name": path.name, "size": path.stat().st_size} for path in paths if path.exists()]
        self._manager._update(self.job.id, files=files)


Task = Callable[[JobContext], None]


class JobManager:
    def __init__(self, max_workers: int = 2) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="job")

    def submit(self, job: Job, task: Task) -> Job:
        with self._lock:
            self._jobs[job.id] = job
        self._pool.submit(self._run, job, task)
        return job

    def _run(self, job: Job, task: Task) -> None:
        context = JobContext(self, job)
        try:
            context.check_cancelled()
            context.update(status="downloading", message="Iniciando…", progress=None)
            task(context)
            self._update(job.id, status="done", progress=1.0, message="Listo")
        except JobCancelled:
            self._update(job.id, status="cancelled", message="Cancelado")
        except Exception as error:  # noqa: BLE001 - se muestra en la interfaz
            if job.cancel_requested:
                self._update(job.id, status="cancelled", message="Cancelado")
                return
            message = str(error).strip() or error.__class__.__name__
            self._update(job.id, status="error", error=message, message="Error")
            traceback.print_exc()

    def _update(self, job_id: str, **changes: object) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            for key, value in changes.items():
                setattr(job, key, value)
            job.updated_at = time.time()

    def list(self) -> list[dict[str, object]]:
        with self._lock:
            jobs = sorted(self._jobs.values(), key=lambda item: item.created_at, reverse=True)
            return [job.public() for job in jobs]

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status not in ACTIVE:
                return False
            job.cancel_requested = True
            if job.status == "queued":
                job.status, job.message = "cancelled", "Cancelado"
            return True

    def remove(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status in ACTIVE:
                return False
            del self._jobs[job_id]
            return True
