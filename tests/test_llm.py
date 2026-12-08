"""Optional model summary: inert without a key, and only cited sentences survive parsing."""
from __future__ import annotations

import json

import pytest

from app.detect import llm
from app.detect.llm import build_prompt, generate, parse_response

DOCS = [
    {"title": "Nigeria floods displace thousands", "domain": "bbc.com", "published_at": "2026-12-08T04:10:00Z", "summary": "Heavy rain."},
    {"title": "Thousands flee Nigeria floods", "domain": "apnews.com", "published_at": "2026-12-08T04:30:00Z", "summary": ""},
]


class ExplodingHttp:
    """Any attempt to use the HTTP layer fails the test."""

    def __getattr__(self, name):
        raise AssertionError(f"network layer touched: {name}")


def test_generate_without_an_api_key_returns_none_and_never_touches_the_network():
    assert generate(ExplodingHttp(), None, "m", "Nigeria floods", DOCS) is None
    assert generate(ExplodingHttp(), "", "m", "Nigeria floods", DOCS) is None


def test_generate_without_documents_returns_none_even_with_a_key():
    assert generate(ExplodingHttp(), "test-key", "m", "Nigeria floods", []) is None


def test_config_ignores_the_key_when_the_environment_has_none(monkeypatch):
    from app import config
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    import os
    assert config.load(env=dict(os.environ)).anthropic_api_key is None


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class FakeHttp:
    def __init__(self, status, payload):
        self.status, self.payload, self.calls = status, payload, []

    def fetch(self, source_key, url, **kw):
        self.calls.append((source_key, url, kw))
        if self.status != 200:
            return self.status, None
        return self.status, kw["handler"](FakeResponse(self.payload))[0]


def test_generate_sends_one_post_to_the_anthropic_host_and_keeps_only_cited_sentences():
    payload = {"content": [{"type": "text", "text": "Floods displaced thousands [1]. This sentence has no source. Agencies confirm it [1][2]."}]}
    http = FakeHttp(200, payload)
    out = generate(http, "test-key", "test-model", "Nigeria floods", DOCS)
    assert out == {"model": "test-model", "sentences": [
        {"text": "Floods displaced thousands.", "cites": [1]},
        {"text": "Agencies confirm it.", "cites": [1, 2]}]}
    (source, url, kw), = http.calls
    assert (source, url, kw["method"]) == ("anthropic", "https://api.anthropic.com/v1/messages", "POST")
    assert kw["headers"]["x-api-key"] == "test-key"
    body = json.loads(kw["content"])
    assert body["model"] == "test-model" and body["messages"][0]["role"] == "user"
    assert "[1] Nigeria floods displace thousands (bbc.com, 2026-12-08T04:10:00Z) Heavy rain." in body["messages"][0]["content"]


def test_generate_returns_none_on_http_error_or_when_nothing_is_cited():
    assert generate(FakeHttp(500, None), "k", "m", "t", DOCS) is None
    assert generate(FakeHttp(200, {"content": [{"type": "text", "text": "No citations here at all."}]}), "k", "m", "t", DOCS) is None


def test_parse_response_drops_sentences_without_a_valid_citation():
    text = ("Floods hit the region [1]. Officials said thousands fled [3][2][2]. This one has no citation. "
            "Out of range [9]. Zero is not a source [0].")
    assert parse_response(text, 3) == [
        {"text": "Floods hit the region.", "cites": [1]},
        {"text": "Officials said thousands fled.", "cites": [2, 3]},
    ]


def test_parse_response_handles_newlines_empty_and_none():
    # marker fallback: each run of [n] belongs to the sentence it follows; a full stop is added when missing
    assert parse_response("First line [1]\nSecond line [2]", 2) == [
        {"text": "First line.", "cites": [1]}, {"text": "Second line.", "cites": [2]}]
    assert parse_response("", 2) == []
    assert parse_response(None, 2) == []


def test_parse_response_only_accepts_citations_within_the_document_count():
    assert parse_response("Claim [2].", 1) == []


def test_build_prompt_numbers_sources_from_one():
    p = build_prompt("Event title", DOCS)
    assert p.splitlines()[0] == "Event: Event title"
    assert "[1] Nigeria floods displace thousands" in p and "[2] Thousands flee Nigeria floods" in p
    assert "[0]" not in p


# ------------------------------------------------------------- strict JSON reply path

def test_json_array_reply_keeps_only_entries_with_valid_cites():
    reply = json.dumps([
        {"text": "Floods displaced thousands.", "cites": [2, 1, 1]},
        {"text": "Out of range cite.", "cites": [3]},
        {"text": "No cites.", "cites": []},
        {"text": "Cites missing."},
        {"text": "   ", "cites": [1]},
        {"text": "Bool is not a source number.", "cites": [True]},
        {"text": "String cite.", "cites": ["1"]},
    ])
    assert parse_response(reply, 2) == [{"text": "Floods displaced thousands.", "cites": [1, 2]}]


def test_json_reply_inside_a_markdown_fence_is_accepted():
    reply = "```json\n[{\"text\": \"Fenced.\", \"cites\": [1]}]\n```"
    assert parse_response(reply, 1) == [{"text": "Fenced.", "cites": [1]}]


def test_an_empty_json_array_yields_no_sentences_and_does_not_fall_back_to_markers():
    assert parse_response("[]", 3) == []


def test_non_json_reply_falls_back_to_bracket_markers():
    assert parse_response("Plain prose with a source [2].", 2) == [{"text": "Plain prose with a source.", "cites": [2]}]
    assert parse_response("Prose without any source.", 2) == []


def test_generate_accepts_a_json_array_reply():
    payload = {"content": [{"type": "text", "text": "[{\"text\": \"Thousands fled.\", \"cites\": [2]}]"}]}
    out = generate(FakeHttp(200, payload), "k", "m", "t", DOCS)
    assert out == {"model": "m", "sentences": [{"text": "Thousands fled.", "cites": [2]}]}
