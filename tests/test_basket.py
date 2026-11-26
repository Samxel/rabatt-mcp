"""compare_basket prices a shopping list at every chain."""

import pytest

from conftest import ToolFailed
from samples import (billa_product, billa_search, dm_product, dm_search, hofer_item, hofer_search,
                     spar_item, spar_search)

pytestmark = pytest.mark.anyio


def by_query(answers, read):
    """A fake search that answers by the item asked for, nothing for the rest."""
    def respond(url, params):
        for word, answer in answers.items():
            if word in read(url, params):
                return answer
        return answers["_none"]
    return respond


@pytest.fixture
def shops(api):
    api.on("shop.billa.at", by_query({
        "milch": billa_search(billa_product(sku="00-1", name="Vollmilch", cents=129),
                              billa_product(sku="00-2", name="Vollmilch Bio", cents=159)),
        "butter": billa_search(billa_product(sku="00-3", name="Teebutter", cents=249)),
        "_none": billa_search()}, lambda url, params: url))
    api.on("api-scp.spar-ics.com", by_query({
        "milch": spar_search(spar_item(pid="s1", name="Vollmilch", cents=119),
                             # cheap, but not milk: relevance keeps it out
                             spar_item(pid="s2", name="Reis", cents=49)),
        "butter": spar_search(spar_item(pid="s3", name="Butter", cents=279)),
        "_none": spar_search()}, lambda url, params: params.get("query", "")))
    api.on("asl.api.hofer.at", by_query({
        "milch": hofer_search(hofer_item(sku="1", name="Vollmilch", cents=109)),
        "_none": hofer_search()}, lambda url, params: params.get("q", "")))
    api.on("product-search.services.dmtech.com", dm_search())
    return api


async def test_a_basket_is_priced_per_chain_with_the_cheapest(shops, call):
    result = await call("compare_basket", items=["milch", "2x butter"])
    billa, spar = result["chains"]["billa"], result["chains"]["spar"]
    assert (billa["total"], billa["found"]) == (round(1.29 + 2 * 2.49, 2), 2)
    assert [p["id"] for p in spar["items"]] == ["s1", "s3"] and spar["total"] == round(1.19 + 2 * 2.79, 2)
    assert billa["items"][1]["quantity"] == 2 and "quantity" not in billa["items"][0]
    assert result["chains"]["hofer"]["missing"] == ["butter"]
    # dm sells no food, so it is only asked when named
    assert list(result["chains"]) == ["billa", "spar", "hofer"]
    assert result["cheapest"] == "billa"
    mix = result["cheapest_mix"]
    assert [(i["item"], i["chain"]) for i in mix["items"]] == [("milch", "hofer"), ("butter", "billa")]
    assert mix["total"] == round(1.09 + 2 * 2.49, 2)


async def test_no_complete_chain_says_so(shops, call):
    result = await call("compare_basket", items=["milch", "zahnpasta"], chains=["billa", "spar"])
    assert "cheapest" not in result and "no chain found every item" in result["note"]


async def test_basket_size_is_capped(shops, call):
    with pytest.raises(ToolFailed, match="At most 15 items"):
        await call("compare_basket", items=["milch"] * 16)
    with pytest.raises(ToolFailed, match="at least one item"):
        await call("compare_basket", items=[])


async def test_dm_joins_when_named(shops, call):
    result = await call("compare_basket", items=["milch"], chains=["billa", "dm"])
    assert list(result["chains"]) == ["billa", "dm"] and result["chains"]["dm"]["missing"] == ["milch"]


@pytest.mark.parametrize("name, item, names_it", [
    ("Teebutter", "butter", True),              # the tail of a compound
    ("Butterbrotpapier", "butter", False),      # its head is not enough
    ("Bio-Bananenchips", "bananen", False),
    ("Bananen lose", "banane", True),           # plural and singular meet
    ("Barilla Spaghetti N.5", "barilla spaghetti", True),
    ("Long Bronze Pasta, Spaghetti", "barilla spaghetti", False),  # every word counts
    ("Vollmilch 3,5%", "vollmilch 1l", True),   # sizes are not words to match
    ("Butter-Topfengolatsche", "butter", False),  # a hyphenated compound is one word
])
def test_an_item_must_name_the_product(name, item, names_it):
    from rabatt.server import _names_item
    assert _names_item({"name": name}, item) is names_it


async def test_whole_words_and_the_common_unit_win(api, call):
    def hofer(url, params):
        return hofer_search(
            # cheapest, but a chocolate in kg among milks in litres
            hofer_item(sku="1", name="Erdnussberge, Vollmilch", cents=99, comparison="€ 9,96/1 kg"),
            hofer_item(sku="2", name="Haltbare Vollmilch", cents=109, comparison="€ 1,09/1 l"))
    api.on("asl.api.hofer.at", hofer)
    api.on("shop.billa.at", billa_search(billa_product(sku="00-1", name="Vollmilch", cents=129)))
    api.on("api-scp.spar-ics.com", spar_search(spar_item(pid="s1", name="Vollmilch", cents=119),
                                               spar_item(pid="s2", name="Schokolade Vollmilch", cents=89,
                                                         unit_cents=890, unit="KG")))
    result = await call("compare_basket", items=["vollmilch"])
    assert [p["id"] for p in result["chains"]["hofer"]["items"]] == ["2"]
    assert [p["id"] for p in result["chains"]["spar"]["items"]] == ["s1"]


async def test_a_size_that_finds_nothing_is_dropped_once(api, call):
    def spar(url, params):
        found = "1l" not in params.get("query", "")
        return spar_search(spar_item(pid="s1", name="Vollmilch", cents=119)) if found else spar_search()
    api.on("api-scp.spar-ics.com", spar)
    result = await call("compare_basket", items=["vollmilch 1l"], chains=["spar"])
    assert result["chains"]["spar"]["found"] == 1
    assert [params["query"] for params in api.sent("api-scp.spar-ics.com")] == ["vollmilch 1l", "vollmilch"]


async def test_a_closer_name_beats_a_cheaper_look_alike(api, call):
    api.on("api-scp.spar-ics.com", spar_search(
        spar_item(pid="pudding", name="Pudding Bananen 3x37g", cents=119, unit_cents=0, unit=""),
        spar_item(pid="lose", name="Bananen per kg", cents=159, unit_cents=0, unit="")))
    result = await call("compare_basket", items=["bananen"], chains=["spar"])
    [pick] = result["chains"]["spar"]["items"]
    assert pick["id"] == "lose" and [o["id"] for o in pick["others"]] == ["pudding"]
