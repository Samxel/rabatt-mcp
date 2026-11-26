"""Shared fixtures: an in-process MCP client and a fake HTTP layer standing in
for ``rabatt.http.get_json``, so the tools run end to end without the network."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import rabatt.http  # noqa: E402
from mcp import Client  # noqa: E402
from rabatt import server  # noqa: E402


@pytest.fixture
def anyio_backend():
    return "asyncio"


class FakeHTTP:
    """Answers each request from the first registered URL fragment it
    contains (a value, a callable taking (url, params), or an exception) and
    records every request."""

    def __init__(self):
        self.routes = []
        self.calls = []

    def on(self, fragment, response):
        self.routes.append((fragment, response))
        return self

    async def __call__(self, chain, url, *, params=None, headers=None, ok=()):
        self.calls.append((url, params or {}))
        for fragment, response in self.routes:
            if fragment in url:
                if isinstance(response, Exception):
                    raise response
                return response(url, params or {}) if callable(response) else response
        raise AssertionError(f"unexpected request to {url}")

    def sent(self, fragment):
        return [params for url, params in self.calls if fragment in url]


@pytest.fixture
def api(monkeypatch):
    fake = FakeHTTP()
    monkeypatch.setattr(rabatt.http, "get_json", fake)
    rabatt.http.clear_cache()
    monkeypatch.delenv("RABATT_NEAR", raising=False)
    return fake


class ToolFailed(Exception):
    """The call came back with ``is_error`` set; the message is its text."""


async def call_tool(tool, **args):
    """Call a tool through a real MCP client and decode its JSON text."""
    async with Client(server.mcp) as client:
        result = await client.call_tool(tool, args)
    text = "".join(block.text for block in result.content if block.type == "text")
    if result.is_error:
        raise ToolFailed(text)
    return json.loads(text)


@pytest.fixture
def call():
    return call_tool
