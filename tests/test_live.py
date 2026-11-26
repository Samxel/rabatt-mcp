"""Smoke tests against the real APIs. They are unofficial and change without
notice, so these are what notices a chain moving; they only run with
RABATT_LIVE=1 (the scheduled CI job sets it).

dm's search lets only a couple of requests through in a row, so every test asks
it the same "milch" search and the cache, kept across tests, answers the repeats."""

import os

import httpx
import pytest

import rabatt.http

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(not os.environ.get("RABATT_LIVE"), reason="set RABATT_LIVE=1 to hit the real APIs"),
]


@pytest.fixture(autouse=True)
async def fresh_client(monkeypatch):
    """rabatt.http.client binds to the first event loop it runs on, and every
    test gets its own loop."""
    client = httpx.AsyncClient(http2=True, timeout=25, follow_redirects=True,
                               headers={"user-agent": rabatt.http.USER_AGENT, "accept": "application/json"})
    monkeypatch.setattr(rabatt.http, "client", client)
    yield
    await client.aclose()


async def test_every_chain_finds_milk_with_prices(call):
    result = await call("search_products", query="milch", rows=3)
    for chain in ("billa", "spar", "hofer", "dm"):
        hits = result[chain].get("hits")
        assert hits, (chain, result[chain])
        assert any(h.get("price") for h in hits), chain
    assert any(h.get("unit_price") for c in ("billa", "spar", "hofer") for h in result[c]["hits"])


async def test_details_of_a_hit_per_chain(call):
    for chain in ("billa", "spar", "hofer", "dm"):
        hit = (await call("search_products", query="milch", chains=[chain], rows=3))[chain]["hits"][0]
        product = await call("get_product", chain=chain, product_id=hit["id"])
        assert product["name"] and product["price"], chain


async def test_categories_still_browse(call):
    for chain in ("billa", "spar", "hofer", "dm"):
        code = (await call("list_categories", chain=chain, limit=1))[chain][0]["code"]
        result = await call("browse_category", chain=chain, category=code, rows=2)
        assert result.get("hits") is not None, (chain, code, result)


async def test_promotions_and_stores(call):
    current = await call("get_promotions", rows=2)
    assert current["billa"]["hits"] and current["spar"]["hits"]
    assert isinstance(current["hofer"], list)
    stores = await call("find_stores", near="8020", limit=1)
    for chain in ("billa", "spar", "hofer", "dm"):
        assert stores[chain] and stores[chain][0]["km"] < 20, chain


async def test_dm_stock_in_a_graz_store(call):
    hit = (await call("search_products", query="milch", chains=["dm"], rows=3))["dm"]["hits"][0]
    result = await call("check_availability", chain="dm", product_id=hit["id"], near="8020", limit=1)
    assert result["stores"][0]["stock"] in ("in stock", "low", "out of stock", "no data")
