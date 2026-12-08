"""Shared HTTP layer: host allow-list, https only, redirects, retries, User-Agent, logging."""
from __future__ import annotations

import httpx
import pytest

from app import db
from app import http as http_mod
from app.http import ALLOWED_HOSTS, USER_AGENT, FetchError, HttpClient
from app.sources import ecb, gdacs, gdelt, rss, treasury, usgs, who, worldbank
from tests.helpers import Router


def last_log(key):
    return db.conn().execute("SELECT * FROM fetch_log WHERE source_key=? ORDER BY id DESC", (key,)).fetchone()


@pytest.mark.parametrize("url", [
    "https://evil.example.com/x",
    "https://data.gdeltproject.org.evil.com/x",         # allow-listed name as a prefix of another host
    "https://evil.com/data.gdeltproject.org",
    "https://data.gdeltproject.org@evil.com/x",         # userinfo trick: the real host is evil.com
    "https://localhost/x",
    "https://127.0.0.1/x",
    "https://169.254.169.254/latest/meta-data",
    "https://sub.news.un.org/x",                        # subdomains are not implied
    "https://gdeltproject.org/x",
])
def test_hosts_outside_the_allow_list_are_refused(url):
    with pytest.raises(FetchError, match="allow-list"):
        HttpClient.check_host(url)


@pytest.mark.parametrize("url", [
    "http://data.gdeltproject.org/gdeltv2/lastupdate.txt",
    "ftp://news.un.org/x",
    "file:///etc/passwd",
    "//news.un.org/x",
])
def test_non_https_schemes_are_refused_even_for_allowed_hosts(url):
    with pytest.raises(FetchError, match="https"):
        HttpClient.check_host(url)


@pytest.mark.parametrize("host", sorted(ALLOWED_HOSTS))
def test_every_listed_host_is_accepted_over_https_case_insensitively(host):
    HttpClient.check_host(f"https://{host}/x")
    HttpClient.check_host(f"https://{host.upper()}/x")


def test_every_source_module_talks_only_to_allow_listed_hosts():
    from urllib.parse import urlsplit
    urls = [f["url"] for f in rss.FEEDS] + [usgs.URL, gdacs.URL, who.URL, ecb.URL, treasury.URL, gdelt.POINTER_URL,
                                            gdelt.slot_url("20261208050000"), worldbank.BASE.format(code="X")]
    for u in urls:
        assert urlsplit(u).hostname in ALLOWED_HOSTS, u


def test_fetch_to_a_disallowed_host_never_reaches_the_transport_and_is_logged(make_http):
    router = Router()
    client = make_http(router)
    with pytest.raises(FetchError, match="allow-list"):
        client.fetch("probe", "https://evil.example.com/steal")
    assert router.requests == []
    row = last_log("probe")
    assert row["ok"] == 0 and "allow-list" in row["error"]


def test_plain_http_is_refused_before_any_request(make_http):
    router = Router().add("http://news.un.org/x", b"ok")
    with pytest.raises(FetchError, match="https"):
        make_http(router).fetch("probe", "http://news.un.org/x")
    assert router.requests == []


def test_a_redirect_to_a_disallowed_host_is_blocked_and_not_followed(make_http):
    router = Router().add("https://news.un.org/start", status=302, headers={"Location": "https://evil.example.com/landing"})
    router.add("https://evil.example.com/landing", b"pwned")
    with pytest.raises(FetchError, match="allow-list"):
        make_http(router).fetch("probe", "https://news.un.org/start")
    assert [str(r.url) for r in router.requests] == ["https://news.un.org/start"]       # evil host never contacted
    assert last_log("probe")["ok"] == 0


def test_a_redirect_from_https_to_plain_http_is_blocked(make_http):
    router = Router().add("https://news.un.org/start", status=301, headers={"Location": "http://news.un.org/plain"})
    router.add("http://news.un.org/plain", b"plain")
    with pytest.raises(FetchError, match="https"):
        make_http(router).fetch("probe", "https://news.un.org/start")
    assert len(router.requests) == 1


def test_a_redirect_between_allowed_hosts_is_followed(make_http):
    router = Router().add("https://www.who.int/a", status=302, headers={"Location": "https://news.un.org/b"})
    router.add("https://news.un.org/b", b"landed")
    status, resp = make_http(router).fetch("probe", "https://www.who.int/a")
    assert status == 200 and resp.content == b"landed"


def test_requests_carry_the_project_user_agent(make_http):
    router = Router().add("https://news.un.org/x", b"ok")
    make_http(router).fetch("probe", "https://news.un.org/x")
    assert router.requests[0].headers["user-agent"] == USER_AGENT


def test_a_server_error_is_retried_and_a_later_success_is_returned(make_http):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503 if len(calls) < 3 else 200, content=b"finally", request=request)

    status, resp = make_http(handler).fetch("probe", "https://news.un.org/x")
    assert status == 200 and resp.content == b"finally" and len(calls) == 3
    assert last_log("probe")["ok"] == 1


def test_a_persistent_timeout_gives_up_after_three_attempts(make_http):
    calls = []

    def handler(request):
        calls.append(1)
        raise httpx.ConnectTimeout("timed out")

    with pytest.raises(FetchError):
        make_http(handler).fetch("probe", "https://news.un.org/x")
    assert len(calls) == 3
    assert "ConnectTimeout" in last_log("probe")["error"]


def test_a_client_error_returns_its_status_without_retrying(make_http):
    router = Router().add("https://news.un.org/x", b"nope", status=403)
    status, value = make_http(router).fetch("probe", "https://news.un.org/x")
    assert (status, value) == (403, None)
    assert len(router.requests) == 1
    assert last_log("probe")["http_status"] == 403


def test_logging_can_be_switched_off(make_http):
    router = Router().add("https://news.un.org/x", b"ok")
    make_http(router).fetch("quiet", "https://news.un.org/x", log=False)
    assert last_log("quiet") is None


def test_a_response_declaring_more_than_the_download_limit_is_refused(make_http):
    router = Router().add("https://news.un.org/big", b"x", headers={"content-length": str(http_mod.MAX_DOWNLOAD_BYTES + 1)})
    with pytest.raises(FetchError, match="too large"):
        make_http(router).fetch("probe", "https://news.un.org/big")
    row = last_log("probe")
    assert row["ok"] == 0 and "too large" in row["error"]


def test_a_streamed_body_over_the_limit_is_refused_even_without_a_content_length(make_http, monkeypatch):
    monkeypatch.setattr(http_mod, "MAX_DOWNLOAD_BYTES", 1000)

    def handler(request):
        return httpx.Response(200, content=iter([b"a" * 600, b"b" * 600]), request=request)   # 1200 bytes, no length header

    with pytest.raises(FetchError, match="too large"):
        make_http(handler).fetch("probe", "https://news.un.org/stream")


def test_a_body_exactly_at_the_limit_is_accepted(make_http, monkeypatch):
    monkeypatch.setattr(http_mod, "MAX_DOWNLOAD_BYTES", 1000)
    router = Router().add("https://news.un.org/ok", b"z" * 1000)
    status, resp = make_http(router).fetch("probe", "https://news.un.org/ok")
    assert status == 200 and len(resp.content) == 1000
