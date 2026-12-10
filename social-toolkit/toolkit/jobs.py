"""Background jobs with progress, so long downloads and transcriptions don't block the page."""

from __future__ import annotations

import threading
import time
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from . import applog, settings
from .errors import SITE_CHANGED_HINT, friendly
from .ytdlp_utils import explain_login_trouble

MAX_KEPT_JOBS = 300

try:  # yt-dlp lets this one through even when it's told to skip failed playlist items
    from yt_dlp.utils import DownloadCancelled as _CancelBase
except Exception:  # noqa: BLE001
    _CancelBase = Exception


class JobCancelled(_CancelBase):
    """Raised inside a job when the user pressed Cancel."""


class Job:
    def __init__(self, kind: str, url: str, options: dict):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.url = url
        self.options = options
        self.status = "queued"  # queued | running | done | error | cancelled
        self.progress: float | None = 0.0
        self.stage = "Waiting in line…"
        self.result = None
        self.error: str | None = None
        self.hint: str | None = None
        self.created = time.time()
        self.finished: float | None = None
        self._cancel = threading.Event()
        self._finishing = False  # finish_now() was called: Cancel is too late
        self._lock = threading.Lock()

    def update(self, progress: float | None = ..., stage: str | None = None) -> None:
        if progress is not ...:
            self.progress = None if progress is None else max(0.0, min(1.0, float(progress)))
        if stage:
            self.stage = stage

    def cancel(self) -> None:
        with self._lock:
            if self._finishing:  # only the last quick step is left (finish_now): too late to cancel
                return
            self._cancel.set()
        if self.status == "queued":  # not started yet: show it as cancelled now, not when a worker frees up
            self.status, self.stage, self.finished = "cancelled", "Cancelled", time.time()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def check_cancel(self) -> None:
        if self._cancel.is_set():
            raise JobCancelled()

    def finish_now(self) -> None:
        """The work is done and only a last quick step is left (a transcript's copy being saved): Cancel pressed from
        now on changes nothing, so a job shown as cancelled never leaves files behind. Raises JobCancelled when
        Cancel was pressed before."""
        with self._lock:
            self.check_cancel()
            self._finishing = True

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "url": self.url,
            "status": self.status,
            "progress": self.progress,
            "stage": self.stage,
            "result": self.result if self.status == "done" else None,
            "error": self.error,
            "hint": self.hint,
            "upload_id": (self.options or {}).get("upload_id"),
        }


def _better_hint(job: Job) -> str | None:
    """Make the hint fit this computer: a login that's set but not enough, or a site that changed."""
    try:
        if job.hint == SITE_CHANGED_HINT:  # the launcher checks for an engine update on the next start
            settings.ensure_dirs()
            (settings.DATA_DIR / "update-engine-now").touch()
        return explain_login_trouble(job.url, job.hint)
    except Exception:  # noqa: BLE001 - the error itself must still reach the page
        return job.hint


class JobManager:
    def __init__(self, max_workers: int = 3):
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="job")
        self._jobs: "OrderedDict[str, Job]" = OrderedDict()
        self._lock = threading.Lock()

    def submit(self, kind: str, url: str, options: dict, func: Callable[[Job], object]) -> Job:
        job = Job(kind, url, options)
        with self._lock:
            self._jobs[job.id] = job
            while len(self._jobs) > MAX_KEPT_JOBS:
                old_id, old = next(iter(self._jobs.items()))
                if old.status in ("queued", "running"):
                    break
                self._jobs.pop(old_id)
        self._executor.submit(self._run, job, func)
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def get_many(self, ids: list[str]) -> list[Job]:
        with self._lock:
            return [self._jobs[i] for i in ids if i in self._jobs]

    def _run(self, job: Job, func: Callable[[Job], object]) -> None:
        if job.cancelled:
            job.status, job.stage = "cancelled", "Cancelled"
            job.finished = job.finished or time.time()
            return
        job.status = "running"
        job.update(stage="Starting…")
        try:
            result = func(job)
            job.check_cancel()
            job.result = result
            job.status = "done"
            job.update(1.0, "Done")
        except JobCancelled:
            job.status = "cancelled"
            job.update(stage="Cancelled")
        except BaseException as exc:  # noqa: BLE001 - every failure must reach the UI
            if job.cancelled:
                job.status = "cancelled"
                job.update(stage="Cancelled")
            else:
                job.error, job.hint = friendly(exc)
                job.hint = _better_hint(job)
                # The page shows these, and Claude reads them through the Claude app connection (so they reach
                # Anthropic): a saved key, or one in a web address an error quotes, mustn't be in them
                job.error, job.hint = applog.hide_keys(job.error), applog.hide_keys(job.hint)
                # The details go to data/logs/app.log (a long traceback in the black window helps nobody there),
                # before the job shows as failed, so whoever sees that finds the log written
                applog.exception(f"[job {job.id}] {job.kind} failed for {job.url}")
                job.status = "error"
                job.update(stage="Failed")
                # Last: the black window can pause a write (a selection on Windows) or fail to show a character
                try:
                    print(f"[job {job.id}] {job.kind} failed: {job.error}", flush=True)
                except Exception:  # noqa: BLE001
                    pass
        finally:
            job.finished = time.time()
