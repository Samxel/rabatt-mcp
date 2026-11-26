"""The tool listing stays small; what the tools share lives in the instructions."""

import inspect
import json

import pytest
from mcp import Client

from rabatt import server

pytestmark = pytest.mark.anyio


async def test_instructions_reach_the_client_and_name_every_tool():
    async with Client(server.mcp) as client:
        instructions = client.instructions
        tools = (await client.list_tools()).tools
    assert instructions == server.INSTRUCTIONS
    for tool in tools:
        assert tool.name in instructions, tool.name


async def test_tool_listing_stays_small():
    async with Client(server.mcp) as client:
        tools = (await client.list_tools()).tools
    sizes = {t.name: len(json.dumps(t.model_dump(exclude_none=True, by_alias=True), ensure_ascii=False))
             for t in tools}
    assert sum(sizes.values()) < 9_000, sizes
    assert max(sizes.values()) < 2_000, sizes


async def test_descriptions_are_dedented_on_every_python():
    async with Client(server.mcp) as client:
        tools = (await client.list_tools()).tools
    for tool in tools:
        assert tool.description == inspect.cleandoc(tool.description), tool.name


async def test_schemas_carry_no_titles_or_null_branches():
    async with Client(server.mcp) as client:
        tools = (await client.list_tools()).tools
    for tool in tools:
        schema = tool.input_schema
        assert "title" not in schema, tool.name
        for name, prop in schema["properties"].items():
            assert "title" not in prop and '"null"' not in json.dumps(prop), (tool.name, name)


async def test_every_tool_only_reads():
    async with Client(server.mcp) as client:
        tools = (await client.list_tools()).tools
    assert all(t.annotations.read_only_hint for t in tools)
