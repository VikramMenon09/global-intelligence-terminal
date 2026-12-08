"""Shared httpx client: User-Agent, 25 s timeout, host allow-list, retry with backoff, fetch_log."""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

from . import db

USER_AGENT = "GlobalIntelTerminal/0.1 (local research app)"
TIMEOUT_SECONDS = 25.0
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024  # refuse larger responses
MAX_RETRIES = 2  # retries after the first attempt, so at most 3 requests
BACKOFF_SECONDS = (1.0, 3.0)

ALLOWED_HOSTS = frozenset({
    "data.gdeltproject.org",
    "www.federalreserve.gov",
    "www.ecb.europa.eu",
    "www.bankofengland.co.uk",
    "news.un.org",
    "earthquake.usgs.gov",
    "www.gdacs.org",
    "www.who.int",
    "api.worldbank.org",
    "data-api.ecb.europa.eu",
    "api.fiscaldata.treasury.gov",
    "api.anthropic.com",  # only used when ANTHROPIC_API_KEY is set
})


class FetchError(Exception):
    """Transport-level failure (timeout, connection, disallowed host)."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class HttpClient:
    def __init__(self, stop_event: threading.Event | None = None, transport: httpx.BaseTransport | None = None):
        self.stop_event = stop_event or threading.Event()
        self.client = httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=TIMEOUT_SECONDS,
            follow_redirects=True,
            max_redirects=5,
            transport=transport,
            event_hooks={"request": [self._check_request]},
        )

    @staticmethod
    def check_host(url: str) -> None:
        parts = urlsplit(url)
        if parts.scheme != "https":
            raise FetchError(f"blocked: only https is allowed ({url})")
        if (parts.hostname or "").lower() not in ALLOWED_HOSTS:
            raise FetchError(f"blocked: host not in allow-list ({parts.hostname})")

    def _check_request(self, request: httpx.Request) -> None:
        # Runs for the first request and for every redirect hop.
        self.check_host(str(request.url))

    def _request(self, method, url, params, headers, content) -> httpx.Response:
        """Send with streaming so an oversized body is refused before it is held in memory."""
        req = self.client.build_request(method, url, params=params, headers=headers, content=content)
        r = self.client.send(req, stream=True)
        try:
            declared = r.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > MAX_DOWNLOAD_BYTES:
                raise FetchError(f"response too large ({declared} bytes, limit {MAX_DOWNLOAD_BYTES})")
            chunks, total = [], 0
            for chunk in r.iter_bytes():
                total += len(chunk)
                if total > MAX_DOWNLOAD_BYTES:
                    raise FetchError(f"response too large (over {MAX_DOWNLOAD_BYTES} bytes)")
                chunks.append(chunk)
        finally:
            r.close()
        headers_out = {k: v for k, v in r.headers.items() if k.lower() not in ("content-encoding", "content-length")}
        return httpx.Response(r.status_code, headers=headers_out, content=b"".join(chunks), request=req)

    def close(self) -> None:
        self.client.close()

    def _log(self, source_key: str, started: str, ok: bool, status: int | None, items: int | None, error: str | None):
        with db.write_tx() as c:
            c.execute(
                "INSERT INTO fetch_log(source_key, started_at, finished_at, ok, http_status, items, error) "
                "VALUES (?,?,?,?,?,?,?)",
                (source_key, started, _now(), 1 if ok else 0, status, items, (error or "")[:500] or None),
            )

    def fetch(self, source_key: str, url: str, *, method: str = "GET", params=None, headers=None,
              content=None, handler=None, log: bool = True):
        """Request `url` with retries, log to fetch_log, and return (status, value).

        `handler(response)` must return `(value, items_count)`. It is called only for
        status 200. For any other status the value is None (the caller decides what a
        404 means) and the fetch is logged as not ok. Raises FetchError on transport
        failure after retries, or when the handler raises (parse errors are logged too).
        """
        started = _now()
        resp: httpx.Response | None = None
        last_error = ""
        try:
            self.check_host(url)
        except FetchError as exc:
            if log:
                self._log(source_key, started, False, None, None, str(exc))
            raise
        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = self._request(method, url, params, headers, content)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                resp = None
            except FetchError as exc:  # raised by the redirect hook
                if log:
                    self._log(source_key, started, False, None, None, str(exc))
                raise
            else:
                if resp.status_code < 500:
                    break
                last_error = f"HTTP {resp.status_code}"
            if attempt < MAX_RETRIES:
                if self.stop_event.wait(BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)]):
                    break
        if resp is None:
            if log:
                self._log(source_key, started, False, None, None, last_error)
            raise FetchError(last_error or "request failed")
        status = resp.status_code
        if status != 200:
            if log:
                self._log(source_key, started, False, status, None, f"HTTP {status}")
            return status, None
        if handler is None:
            if log:
                self._log(source_key, started, True, status, None, None)
            return status, resp
        try:
            value, items = handler(resp)
        except Exception as exc:  # parse failures must not take the whole run down
            if log:
                self._log(source_key, started, False, status, None, f"parse error: {type(exc).__name__}: {exc}")
            raise FetchError(f"parse error: {type(exc).__name__}: {exc}") from exc
        if log:
            self._log(source_key, started, True, status, items, None)
        return status, value
