"""Background refresh loop: one daemon thread, refresh every `refresh_minutes`, clean stop."""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from . import db
from .detect.text import iso_z
from .http import HttpClient
from .pipeline import STATE, Pipeline

log = logging.getLogger("gi.scheduler")

MIN_MANUAL_INTERVAL_SECONDS = 60.0


class Scheduler:
    def __init__(self):
        self.stop_event = threading.Event()
        self._poke = threading.Event()
        self._run_now = False
        self._resched = False
        self.http = HttpClient(stop_event=self.stop_event)
        self.pipeline = Pipeline(self.http, self.stop_event)
        self._thread: threading.Thread | None = None
        self._last_manual = 0.0
        self._lock = threading.Lock()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="gi-scheduler", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 15.0) -> None:
        self.stop_event.set()
        self._poke.set()
        if self._thread:
            self._thread.join(timeout)
        self.http.close()

    def request_run(self) -> tuple[bool, str | None]:
        """Manual trigger. Returns (accepted, reason_if_rejected). One per 60 s."""
        with self._lock:
            now = time.monotonic()
            if STATE.snapshot()["running"]:
                return False, "an ingest is already running"
            wait = MIN_MANUAL_INTERVAL_SECONDS - (now - self._last_manual)
            if self._last_manual and wait > 0:
                return False, f"ingest was triggered recently; try again in {int(wait) + 1} s"
            self._last_manual = now
            self._run_now = True
        self._poke.set()
        return True, None

    def reschedule(self) -> None:
        """Recompute the current wait after refresh_minutes changed (does not start a cycle)."""
        with self._lock:
            self._resched = True
        self._poke.set()

    def _loop(self) -> None:
        trigger = "startup"
        while not self.stop_event.is_set():
            self._run_now = False
            try:
                self.pipeline.run_cycle(trigger)
            except Exception:
                log.exception("scheduler cycle crashed")
            ended = time.monotonic()
            trigger = "schedule"
            while not self.stop_event.is_set():
                minutes = db.get_settings()["refresh_minutes"]
                remaining = ended + minutes * 60 - time.monotonic()
                STATE.update(next_run=iso_z(datetime.now(timezone.utc) + timedelta(seconds=max(remaining, 0))))
                if remaining <= 0:
                    break
                self._poke.wait(timeout=remaining)
                self._poke.clear()
                with self._lock:
                    run_now, self._run_now, self._resched = self._run_now, False, False
                if run_now:
                    trigger = "manual"
                    break
