"""Background analysis and elapsed-time updates.

Long data-provider requests must not freeze the visitor's webpage. This file
starts a worker (a Python background thread), allows the interface to read
its status, and limits the shared server to two simultaneous jobs. A lock
ensures that the interface and worker cannot change the same status at the
same instant. A cancellation request is honored at a safe checkpoint.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock, BoundedSemaphore
import time

from processing import run_analysis

# A thread runs work separately from Streamlit. The semaphore is like two
# available seats: if both are occupied, a new request must wait and retry.
_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="fpluc")
_CAPACITY = BoundedSemaphore(2)


# This named exception identifies deliberate cancellation, not a data error.
class JobCancelled(RuntimeError):
    pass


# One Job represents one user's submitted analysis.
class Job:
    def __init__(self):
        # Store the start time, optional final result, lock, cancellation
        # flag and processing messages.
        self.started = time.monotonic()
        self.finished = None
        self.future = None
        self._lock = Lock()
        self._cancel = Event()
        self._messages = []
        self._progress = None

    def report(self,message,progress_only=False):
        # Stop if a cancellation was requested at this safe checkpoint.
        if self._cancel.is_set():
            raise JobCancelled("Cancelled at a safe processing checkpoint.")
        with self._lock:
            # Download progress can change without making the log grow.
            if progress_only:
                self._progress = str(message)
            else:
                self._messages.append(str(message))
                self._progress = None

    def cancel(self):
        # Mark cancellation; the next checkpoint will stop the work.
        self._cancel.set()

    @property
    def cancelling(self):
        # True means the user asked to cancel, not necessarily finished.
        return self._cancel.is_set()

    # Give the UI an independent copy of the status and elapsed clock.
    def snapshot(self):
        with self._lock:
            return list(self._messages), self._progress, (self.finished or time.monotonic()) - self.started

    # Run the full analysis and ensure the capacity slot is always returned.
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


# Start a job only if a server worker slot is available.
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
