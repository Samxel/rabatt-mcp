"""find_stores and check_availability locate a postcode and work on the
stores closest to it."""

import pytest

from conftest import ToolFailed

pytestmark = pytest.mark.anyio

GRAZ = "8020"

BILLA_STORES = [
    {"storeId": "00-far", "subBrand": "Billa", "street": "Weit 1", "zip": "1010", "city": "Wien",
     "position": {"lat": 48.21, "lng": 16.37}, "openingTimes": []},
    {"storeId": "00-near", "subBrand": "Billa Plus", "street": "Nah 2", "zip": "8020", "city": "Graz",
     "position": {"lat": 47.07, "lng": 15.42},
     "openingTimes": [{"dayOfWeek": d, "times": ["07:00", "20:00"]}
                      for d in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")]},
]


async def test_find_stores_sorts_by_distance_and_shows_today(api, call):
    api.on("api/stores", BILLA_STORES)
    result = await call("find_stores", near=GRAZ, chains=["billa"], limit=1)
    assert result["near"].startswith("8020")
    store = result["billa"][0]
    assert store["id"] == "00-near" and store["open_today"] == "07:00-20:00"
    assert "lat" not in store and "hours" not in store and store["km"] < 5


async def test_find_stores_takes_a_town_and_the_default(api, call, monkeypatch):
    api.on("api/stores", BILLA_STORES)
    assert (await call("find_stores", near="graz", chains=["billa"]))["near"].endswith("Graz")
    monkeypatch.setenv("RABATT_NEAR", GRAZ)
    assert (await call("find_stores", chains=["billa"]))["near"].startswith("8020")


async def test_an_unknown_place_says_so(api, call):
    with pytest.raises(ToolFailed, match="not a known Austrian postcode"):
        await call("find_stores", near="Atlantis")
    with pytest.raises(ToolFailed, match="Say where"):
        await call("find_stores")


async def test_billa_stock_per_nearest_store(api, call):
    api.on("api/stores", BILLA_STORES)
    api.on("stock-prediction", lambda url, params: {"stockLevel": "LOW_STOCK" if params["storeId"] == "00-near"
                                                    else "ENOUGH_STOCK"})
    result = await call("check_availability", chain="billa", product_id="00-746506", near=GRAZ, limit=2)
    assert [(s["id"], s["stock"]) for s in result["stores"]] == [("00-near", "low"), ("00-far", "in stock")]


async def test_dm_reports_pieces(api, call):
    api.on("store-data-service", {"stores": [{"storeId": "A066", "address": {"street": "Lendplatz 40", "zip": "8020",
                                                                              "city": "Graz"},
                                              "location": {"lat": 47.0757, "lon": 15.4321}, "openingHours": []}]})
    api.on("availability/api/v2/detail", {"rows": [
        {"icon": "GREEN", "text": "Lieferbar"},
        {"icon": "GREEN", "text": "Verfügbar (21 Stück) in <linking>Ihrem dm Markt</linking>"}]})
    result = await call("check_availability", chain="dm", product_id="1011240", near=GRAZ)
    assert result["stores"][0]["pieces"] == 21 and result["stores"][0]["stock"] == "in stock"
    assert api.sent("availability")[0] == {"pickupStoreId": "A066"}


async def test_an_unknown_hofer_store_id_says_so(api, call):
    from conftest import ToolFailed
    api.on("service-point-product-availability", {"data": []})
    with pytest.raises(ToolFailed, match="No HOFER store 'X1' near"):
        await call("check_availability", chain="hofer", product_id="100778", near=GRAZ, store_id="X1")


async def test_hofer_without_stock_data_says_why(api, call):
    api.on("service-point-product-availability", None)
    result = await call("check_availability", chain="hofer", product_id="100778", near=GRAZ)
    assert "promotion items only" in result["note"]
    assert api.sent("service-point-product-availability")[0]["productSku"] == "000000000000100778"



async def test_a_town_resolves_to_its_centre(api, call):
    api.on("api/stores", BILLA_STORES)
    assert (await call("find_stores", near="Salzburg", chains=["billa"]))["near"] == "5020 Salzburg"


async def test_a_store_id_needs_no_place_and_must_be_the_chains(api, call):
    api.on("api/stores", BILLA_STORES)
    api.on("stock-prediction", {"stockLevel": "ENOUGH_STOCK"})
    result = await call("check_availability", chain="billa", product_id="00-1", store_id="00-near")
    assert result["stores"] == [{"id": "00-near", "name": "Billa Plus", "address": "Nah 2", "zip": "8020",
                                 "city": "Graz", "stock": "in stock"}]
    with pytest.raises(ToolFailed, match="not a BILLA store id"):
        await call("check_availability", chain="billa", product_id="00-1", store_id="5360")


async def test_spar_says_listed_not_in_stock(api, call):
    api.on("productworld/availabilities", {"items": [{"storeId": "7559", "availability": "AVAILABLE"}]})
    api.on("/shops", {"shop": [{"id": 7559, "shopTypeName": "SPAR Supermarkt", "location": {
        "address": "Rossauerlände 47", "post": "1090", "city": "Wien", "geo": {"lat": 48.2266, "lon": 16.3646}}},
        {"id": 1, "shopTypeName": "SPAR Restaurant", "location": {"geo": {"lat": 48.2, "lon": 16.36}}}]})
    result = await call("check_availability", chain="spar", product_id="2020", near="1090")
    assert [(s["id"], s["stock"]) for s in result["stores"]] == [("7559", "listed")]
