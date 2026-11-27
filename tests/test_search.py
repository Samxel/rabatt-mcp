"""search_products asks every chain, brings their hits to one shape and does
what a chain cannot do itself."""

import pytest

from conftest import ToolFailed
from rabatt import http
from samples import (billa_product, billa_search, dm_product, dm_search, hofer_item, hofer_search,
                     spar_item, spar_search)

pytestmark = pytest.mark.anyio


def all_chains(api, billa=None, spar=None, hofer=None, dm=None):
    api.on("shop.billa.at", billa or billa_search(billa_product()))
    api.on("api-scp.spar-ics.com", spar or spar_search(spar_item()))
    api.on("asl.api.hofer.at", hofer or hofer_search(hofer_item()))
    api.on("product-search.services.dmtech.com", dm or dm_search(dm_product()))


async def test_every_chain_answers_in_one_shape(api, call):
    all_chains(api)
    result = await call("search_products", query="milch")
    assert list(result) == ["billa", "spar", "hofer", "dm"]
    assert result["billa"]["hits"][0] == {"id": "00-746506", "name": "Clever Haltbar-Vollmilch 3.5%",
                                          "brand": "CLEVER", "size": "1 liter", "price": 0.94,
                                          "unit_price": 0.94, "unit": "l",
                                          "url": "https://shop.billa.at/produkte/clever-milch-00-746506"}
    assert result["spar"]["hits"][0]["price"] == 1.42
    # leading zeros of HOFER's 18-digit sku are dropped and added back on input
    assert result["hofer"]["hits"][0]["id"] == "778937"
    assert result["dm"]["hits"][0] == {"id": "1011240", "name": "Zahnpasta Kinder, 50 ml", "brand": "elmex",
                                       "size": "50 ml", "price": 3.45, "unit_price": 69.0, "unit": "l",
                                       "url": "https://www.dm.at/p/d/1011240"}


async def test_sale_hits_carry_the_old_price_and_flag(api, call):
    all_chains(api, billa=billa_search(billa_product(cents=1032, crossed=1548, promo=True)),
               spar=spar_search(spar_item(cents=199, savings=50, angebot=True)),
               hofer=hofer_search(hofer_item(cents=299, was="€ 3,99")))
    result = await call("search_products", query="x", chains=["billa", "spar", "hofer"])
    for chain, was in (("billa", 15.48), ("spar", 2.49), ("hofer", 3.99)):
        hit = result[chain]["hits"][0]
        assert hit["on_sale"] is True and hit["was_price"] == was, chain


async def test_a_chain_without_the_filter_is_left_out_with_a_note(api, call):
    all_chains(api)
    result = await call("search_products", query="milch", diet="organic")
    assert "hits" in result["spar"] and "hits" in result["dm"]
    for chain in ("billa", "hofer"):
        assert result[chain] == {"note": f"no organic filter at {chain.upper()}, left out"}
    assert api.sent("api-scp")[0]["filter"] == ["organic:true"]
    assert api.sent("dmtech")[0]["productFeatures"] == "bio"


async def test_on_sale_points_hofer_to_its_promotions(api, call):
    all_chains(api)
    result = await call("search_products", query="kaffee", on_sale=True)
    assert "get_promotions" in result["hofer"]["note"]
    assert api.sent("shop.billa.at")[0]["inPromotion"] == "true"


async def test_unit_price_sort_is_done_here_on_a_pool(api, call):
    pool = spar_search(spar_item(pid="a", unit_cents=300), spar_item(pid="b", unit_cents=100),
                       spar_item(pid="c", unit_cents=200), total=900)
    # pages after the first are empty here, so the pool is exactly these three
    all_chains(api, spar=lambda url, params: pool if url.endswith("/1") else spar_search(total=900))
    result = await call("search_products", query="milch", chains=["spar"], sort="unit_price", rows=2)
    assert [h["id"] for h in result["spar"]["hits"]] == ["b", "c"]
    assert result["spar"]["total"] == 900 and "60 most relevant of 900" in result["spar"]["note"]


async def test_a_sort_done_here_still_reports_the_total(api, call):
    # all of SPAR's hits fit in the pool, so what is left of them is the total
    all_chains(api, spar=spar_search(spar_item(pid="a", cents=300), spar_item(pid="b", cents=100), total=2))
    result = await call("search_products", query="milch", chains=["spar"], sort="price", rows=1)
    assert result["spar"]["total"] == 2 and [h["id"] for h in result["spar"]["hits"]] == ["b"]


@pytest.mark.parametrize("query, path", [
    ("1/2 liter milch", "/products/search/1%202%20liter%20milch"),
    ("50% kakao", "/products/search/50%25%20kakao"),
    ("milch?", "/products/search/milch%3F"),
])
async def test_a_billa_search_term_is_safe_in_the_path(api, call, query, path):
    all_chains(api)
    await call("search_products", query=query, chains=["billa"])
    [url] = [url for url, _ in api.calls if "shop.billa.at" in url]
    assert url.endswith(path)


async def test_price_cap_goes_to_billa_and_is_applied_here_elsewhere(api, call):
    all_chains(api, hofer=hofer_search(hofer_item(sku="1", cents=99), hofer_item(sku="2", cents=500)))
    result = await call("search_products", query="x", chains=["billa", "hofer"], max_price=1.5)
    assert api.sent("shop.billa.at")[0]["price"] == "range:0:150"
    assert [h["id"] for h in result["hofer"]["hits"]] == ["1"]


async def test_one_failing_chain_leaves_the_others(api, call):
    all_chains(api, dm=http.UpstreamError("dm is rate limiting requests (HTTP 429).", 429))
    result = await call("search_products", query="milch")
    assert "429" in result["dm"]["error"]
    assert result["billa"]["hits"]


async def test_rows_are_capped_and_paging_reaches_the_api(api, call):
    all_chains(api)
    await call("search_products", query="milch", chains=["billa", "hofer", "dm"], rows=99, offset=40)
    assert api.sent("shop.billa.at")[0] == {"page": 2, "pageSize": 20}
    # HOFER only takes some limits
    assert api.sent("hofer")[0]["limit"] == 24 and api.sent("hofer")[0]["offset"] == 40
    assert api.sent("dmtech")[0]["currentPage"] == 2


async def test_dm_searches_are_cached(api, call):
    all_chains(api)
    await call("search_products", query="zahnpasta", chains=["dm"])
    await call("search_products", query="zahnpasta", chains=["dm"])
    assert len(api.sent("dmtech")) == 1


async def test_browse_category_names_the_category(api, call):
    api.on("shop.billa.at", billa_search(billa_product()))
    result = await call("browse_category", chain="billa", category="milch-15446")
    assert "Milch" in result["category"]
    assert "/categories/milch-15446/products" in api.calls[0][0]


async def test_no_hits_carry_no_sort_note(api, call):
    all_chains(api, hofer=hofer_search(total=0))
    result = await call("search_products", query="hafermilch", chains=["hofer"], sort="unit_price")
    assert result["hofer"] == {"total": 0, "hits": []}



async def test_a_local_sort_keeps_to_what_was_asked_for(api, call):
    # cheaper per kg, but rice is not what "nudeln" asked for
    all_chains(api, spar=spar_search(spar_item(pid="reis", name="Langkornreis", unit_cents=150),
                                     spar_item(pid="nudel", name="Reisnudeln glutenfrei", unit_cents=400)))
    result = await call("search_products", query="nudeln", chains=["spar"], sort="unit_price")
    assert [h["id"] for h in result["spar"]["hits"]] == ["nudel"]


async def test_paging_past_the_sortable_pool_says_so(api, call):
    all_chains(api, spar=spar_search(spar_item(pid="a"), spar_item(pid="b")))
    result = await call("search_products", query="milch", chains=["spar"], sort="unit_price", offset=5)
    assert result["spar"]["hits"] == [] and "can be sorted" in result["spar"]["note"]


async def test_an_unknown_category_code_is_an_error(api, call):
    with pytest.raises(ToolFailed, match="not a BILLA category code"):
        await call("browse_category", chain="billa", category="kaffee")
    assert not api.calls


async def test_categories_match_their_own_name_grouped_by_chain(call):
    result = await call("list_categories", query="kaffee", chain="spar")
    assert list(result) == ["count", "spar"]
    assert all("kaffee" in row["path"].rsplit(" / ", 1)[-1].lower() for row in result["spar"])


async def test_each_chain_says_where_its_next_page_starts(api, call):
    hits = [billa_product(sku=f"00-{i}") for i in range(12)]
    api.on("shop.billa.at", lambda url, params: billa_search(
        *hits[params["page"] * params["pageSize"]:(params["page"] + 1) * params["pageSize"]], total=12))
    first = (await call("search_products", query="milch", chains=["billa"], rows=5))["billa"]
    assert (first["next_offset"], first["has_more"]) == (5, True)
    last = (await call("search_products", query="milch", chains=["billa"], rows=5, offset=10))["billa"]
    assert [h["id"] for h in last["hits"]] == ["00-10", "00-11"]
    assert last["has_more"] is False and "next_offset" not in last


async def test_a_sort_done_here_pages_within_its_pool(api, call):
    all_chains(api, spar=spar_search(*(spar_item(pid=str(i), cents=100 + i) for i in range(3)), total=3))
    first = (await call("search_products", query="milch", chains=["spar"], sort="price", rows=2))["spar"]
    assert (first["next_offset"], first["has_more"]) == (2, True)
    rest = (await call("search_products", query="milch", chains=["spar"], sort="price", rows=2, offset=2))["spar"]
    assert [h["id"] for h in rest["hits"]] == ["2"] and rest["has_more"] is False
