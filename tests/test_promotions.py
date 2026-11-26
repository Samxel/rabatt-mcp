"""get_promotions: current sales, HOFER's coming days and the leaflets."""

from datetime import date, timedelta

import pytest

from samples import billa_product, billa_search, hofer_item, hofer_search, spar_item, spar_search

pytestmark = pytest.mark.anyio

TODAY = date.today()


def tree():
    days = [TODAY - timedelta(days=6), TODAY, TODAY + timedelta(days=4)]
    return {"data": {"promotions": [{"key": d.isoformat(), "onSaleDateFrom": d.isoformat(),
                                     "themes": [{"title": "Küche"}]} for d in days]}}


async def test_upcoming_is_hofer_only_with_prices(api, call):
    later = (TODAY + timedelta(days=4)).isoformat()
    api.on("promotion-tree", tree())
    api.on("product-search", hofer_search(hofer_item(on_sale_date=later), total=26))
    result = await call("get_promotions", upcoming=True)
    assert list(result) == ["hofer"]
    week = result["hofer"][0]
    assert week["date"] == later and week["total"] == 26 and week["themes"] == ["Küche"]
    # the day already says when they start
    assert "available_from" not in week["hits"][0]
    assert api.sent("product-search")[0]["promotionKey"] == later
    named = await call("get_promotions", upcoming=True, chains=["billa", "dm"])
    assert "only when they start" in named["billa"]["note"] and named["dm"] == {"note": "dm runs no promotions"}


async def test_current_takes_started_weeks_and_the_sale_filters(api, call):
    api.on("promotion-tree", tree())
    api.on("asl.api.hofer.at/commerce/v3", hofer_search(hofer_item()))
    api.on("shop.billa.at", billa_search(billa_product(promo=True)))
    api.on("api-scp.spar-ics.com", spar_search(spar_item(angebot=True)))
    result = await call("get_promotions", rows=3)
    assert [w["date"] for w in result["hofer"]] == [(TODAY - timedelta(days=6)).isoformat(), TODAY.isoformat()]
    assert api.sent("shop.billa.at")[0]["inPromotion"] == "true"
    assert api.sent("api-scp")[0]["filter"] == ["inAngebot:true"]


async def test_leaflets_follow_the_province(api, call):
    api.on("publitas", {"numPages": 24, "config": {"publicationTitle": "BILLA - BILLA Steiermark"}})
    start, end = TODAY - timedelta(days=2), TODAY + timedelta(days=4)
    api.on("catalog", {"regions": [{"name": "Steiermark", "types": [{"name": "SPAR", "leaflets": [
        {"name": "Flugblatt", "url": "https://x/1", "validFrom": f"{start}T22:00:00Z",
         "validTo": f"{end}T21:55:00Z"},
        {"name": "Partyservice", "url": "https://x/2", "validFrom": "2024-10-13T00:00:00Z",
         "validTo": "2028-12-31T00:00:00Z"}]}]}, {"name": "Wien", "types": []}]})
    result = await call("get_promotions", leaflets=True, near="8020", chains=["billa", "spar"])
    assert all("steiermark" in l["url"] for l in result["billa"])
    # Austrian days, not UTC ones; the years-long party-service folder is no leaflet
    assert result["spar"] == [{"chain": "SPAR", "title": "Flugblatt", "valid_from": str(start + timedelta(days=1)),
                               "valid_to": str(end), "url": "https://x/1"}]


async def test_hofer_promotions_page_on_with_offset(api, call):
    api.on("promotion-tree", tree())
    api.on("product-search", hofer_search(hofer_item(), total=26))
    await call("get_promotions", chains=["hofer"], rows=5, offset=5)
    assert {params["offset"] for params in api.sent("product-search")} == {5}


async def test_east_tyrol_gets_the_tyrol_leaflets():
    from rabatt.chains import billa
    assert (billa.region("9900"), billa.region("9020"), billa.region("6020"), billa.region("6850")) == (
        "tirol", "kaernten", "tirol", "vorarlberg")
