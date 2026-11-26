"""HOFER, through the ALDI SÜD commerce API its app uses. The only chain that
publishes its promotions before they start, with prices."""

import asyncio
import html
import re
from datetime import date
from typing import Optional

from rabatt import http
from rabatt.chains import hit
from rabatt.units import euros, parse_unit_price

NAME = "HOFER"
BASE = "https://asl.api.hofer.at/commerce"
WALK_IN = {"serviceType": "walk-in"}

# HOFER filters by brand, origin, category and theme only: no diet, no price
# range. "On sale" is its weekly promotions, which get_promotions covers.
CAN = {"max_price": False, "price_sort": True, "on_sale": False, "diets": set()}

# any other limit is a 400 (code 3731)
LIMITS = (12, 16, 24, 30, 32, 48, 60)
SKU_DIGITS = 18


def sku(product_id: str) -> str:
    """Hits carry the sku without its leading zeros; the API wants all 18 digits."""
    return str(product_id).strip().zfill(SKU_DIGITS)


def _hit(p: dict) -> dict:
    price = p.get("price") or {}
    unit_price, unit = parse_unit_price(price.get("comparisonDisplay"))
    out = hit(id=str(p.get("sku") or "").lstrip("0"), name=p.get("name"), brand=p.get("brandName"),
              size=p.get("sellingSize"),
              price=round(price["amount"] / 100, 2) if isinstance(price.get("amount"), int) else None,
              unit_price=unit_price, unit=unit, was_price=euros(price.get("wasPriceDisplay")))
    starts = p.get("onSaleDate")
    if starts and starts > date.today().isoformat():
        out["available_from"] = starts
    return out


async def search(query: Optional[str], *, category: Optional[str] = None, diet: Optional[str] = None,
                 on_sale: bool = False, max_price: Optional[float] = None, price_sort: bool = False,
                 offset: int = 0, size: int = 5, promotion: Optional[str] = None
                 ) -> tuple[Optional[int], list[dict]]:
    params = {**WALK_IN, "offset": offset, "limit": next((n for n in LIMITS if n >= size), LIMITS[-1])}
    if query:
        params["q"] = query
    if category:
        params["categoryKey"] = category
    if promotion:
        params["promotionKey"] = promotion
    if price_sort:
        params["sort"] = "price_asc"
    data = await http.get_json(NAME, f"{BASE}/v3/product-search", params=params)
    total = ((data.get("meta") or {}).get("pagination") or {}).get("totalCount")
    return total, [_hit(p) for p in (data.get("data") or [])[:size]]


def _plain(text) -> Optional[str]:
    if not isinstance(text, str):
        return None
    text = re.sub(r"</li>\s*<li>", "; ", text)
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text))).strip()
    return text or None


async def product(product_id: str) -> dict:
    data = await http.get_json(NAME, f"{BASE}/v2/products/{sku(product_id)}", params=WALK_IN, ok=(404,))
    p = (data or {}).get("data")
    if not p:
        raise http.UpstreamError(f"HOFER has no product {product_id}.", 404)
    out = _hit(p)
    categories = p.get("categories") or []
    image = ((p.get("assets") or [{}])[0] or {}).get("url")
    out.update({
        "category": " / ".join(c.get("name") for c in categories) or None,
        "category_code": categories[-1].get("id") if categories else None,
        "description": _plain(p.get("description")),
        "ingredients": _plain(p.get("ingredients")),
        "claims": [f"{c.get('label')}: {c.get('value')}" for c in p.get("nutritionalClaims") or []] or None,
        "storage": _plain(p.get("storageInstructions")),
        "image": image.replace("{width}", "600").replace("{slug}", p.get("urlSlugText") or "p")
        if image else None,
        # HOFER tracks store stock only for promotion items
        "store_stock": True if p.get("stockInformationAvailable") else None,
    })
    return out


# ---------------------------------------------------------------------------
# Stores
# ---------------------------------------------------------------------------
def _store(s: dict) -> dict:
    a = s.get("address") or {}
    return {"id": s.get("id") or s.get("servicePointReference"),
            "address": a.get("address1") or s.get("servicePointName") or s.get("name"),
            "zip": a.get("zipCode"), "city": a.get("city"),
            "lat": euros(a.get("latitude")), "lng": euros(a.get("longitude"))}


async def stores_near(place: str) -> list[dict]:
    """HOFER finds stores by text only (a postcode or town), not by coordinates."""
    data = await http.get_json(NAME, f"{BASE}/v2/service-points", params={**WALK_IN, "fullTextSearch": place})
    return [_store(s) for s in (data or {}).get("data") or []]


async def availability(product_id: str, place: str) -> Optional[list[dict]]:
    """Stock traffic light per store around `place`, or None when HOFER keeps
    no stock data for the product (all but promotion items)."""
    data = await http.get_json(NAME, f"{BASE}/v2/service-point-product-availability",
                               params={"productSku": sku(product_id), "fullTextSearch": place}, ok=(422,))
    if data is None:
        return None
    lights = {"green": "in stock", "yellow": "low", "red": "low or out of stock"}
    return [{**_store(s), "stock": lights.get(s.get("availabilityTrafficLight"), "no data")}
            for s in data.get("data") or []]


# ---------------------------------------------------------------------------
# Promotions
# ---------------------------------------------------------------------------
async def promotion_weeks() -> list[dict]:
    """HOFER's promotion calendar: one entry per start date, about a week
    ahead, each with its themes."""
    async def fetch():
        data = await http.get_json(NAME, f"{BASE}/v2/promotion-tree")
        return [{"date": p.get("onSaleDateFrom") or p.get("key"), "key": p.get("key"),
                 "themes": [t.get("title") for t in p.get("themes") or []]}
                for p in ((data or {}).get("data") or {}).get("promotions") or []]
    return await http.cached("hofer:promotions", 3600, fetch)


async def promotion(key: str, *, rows: int, offset: int = 0) -> tuple[Optional[int], list[dict]]:
    return await search(None, promotion=key, offset=offset, size=rows)


async def promotions(keys: list[str], rows: int, offset: int = 0) -> list[tuple[Optional[int], list[dict]]]:
    return list(await asyncio.gather(*(promotion(k, rows=rows, offset=offset) for k in keys)))
