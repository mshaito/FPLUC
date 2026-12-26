"""Bounded background jobs for an actual elapsed-time display in Streamlit.

Worker code never calls Streamlit UI functions. One active job per session,
at most two concurrently per server process. Cancellation is cooperative.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock, BoundedSemaphore
import time

from processing import run_analysis

_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="fpluc")
_CAPACITY = BoundedSemaphore(2)


class JobCancelled(RuntimeError):
    pass


class Job:
    def __init__(self):
        self.started = time.monotonic()
        self.finished = None
        self.future = None
        self._lock = Lock()
        self._cancel = Event()
        self._messages = []
        self._progress = None

    def report(self,message,progress_only=False):
        if self._cancel.is_set():
            raise JobCancelled("Cancelled at a safe processing checkpoint.")
        with self._lock:
            if progress_only:
                self._progress = str(message)
            else:
                self._messages.append(str(message))
                self._progress = None

    def cancel(self):
        self._cancel.set()

    @property
    def cancelling(self):
        return self._cancel.is_set()

    def snapshot(self):
        with self._lock:
            return list(self._messages), self._progress, (self.finished or time.monotonic()) - self.started

    def _run(self,kwargs):
        try:
            self.report("Analysis started")
            result = run_analysis(**kwargs,report=self.report)
            if self._cancel.is_set():
                raise JobCancelled("Cancelled at a safe processing checkpoint.")
            return result
        except Exception:
            if self._cancel.is_set():
                raise JobCancelled("Cancelled at a safe processing checkpoint.") from None
            raise
        finally:
            with self._lock:
                self.finished = time.monotonic()
            _CAPACITY.release()


def submit_job(**kwargs):
    if not _CAPACITY.acquire(blocking=False):
        raise RuntimeError("The shared analysis server is currently busy. Please try again in a moment.")
    job = Job()
    try:
        job.future = _EXECUTOR.submit(job._run,kwargs)
    except BaseException:
        _CAPACITY.release()
        raise
    return job
