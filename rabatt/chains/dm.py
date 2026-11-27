"""dm, through the services its app and web shop use. Its product search only
answers about two requests in a row before it rate-limits (see rabatt.http), so
searches are cached and kept to one call where possible; details, stock and
stores come from hosts without that limit."""

import asyncio
import re
from typing import Optional

from rabatt import http
from rabatt.chains import hit, page_window
from rabatt.units import euros, parse_unit_price

NAME = "dm"
# where dm sends programs that call its /search, asked directly
SEARCH = "https://product-search.services.dmtech.com/at/search/crawl"
DETAIL = "https://products.dm.de/product/products/detail/at/dan/{dan}"
STOCK = "https://products.dm.de/availability/api/v2/detail/AT/{dan}"
STORES = "https://store-data-service.services.dmtech.com/stores/bbox/{n},{w},{s},{e}"
NAVIGATION = "https://content.services.dmtech.com/rootpage-dm-shop-de-at?view=navigation&mrclx=false"
PRODUCT_URL = "https://www.dm.at/p/d/{dan}"

# facet and term per diet; no price filter value is accepted, and dm runs no
# promotions to filter by
DIETS = {"vegan": ("popularFacet", "Vegan"), "vegetarian": ("productFeatures", "vegetarisch"),
         "organic": ("productFeatures", "bio"), "gluten_free": ("productFeatures", "glutenfrei"),
         "lactose_free": ("productFeatures", "laktosefrei")}
CAN = {"max_price": False, "price_sort": True, "on_sale": False, "diets": set(DIETS)}

SEARCH_CACHE_SECONDS = 600
MAX_PAGE = 60


def _size_and_unit(info: Optional[str]) -> tuple[Optional[str], Optional[float], Optional[str]]:
    """"50 ml (6,90 € je 100 ml)" -> ("50 ml", 69.0, "l")."""
    if not info:
        return None, None, None
    size = info.split("(")[0].strip() or None
    unit_price, unit = parse_unit_price(info)
    return size, unit_price, unit


def _hit(p: dict) -> dict:
    tile = p.get("tileData") or {}
    price = tile.get("price") or {}
    size, unit_price, unit = _size_and_unit((price.get("tileInfos") or [None])[0])
    return hit(id=str(p.get("dan")), name=p.get("title"), brand=p.get("brandName"), size=size,
               price=euros(((price.get("price") or {}).get("current") or {}).get("value")),
               unit_price=unit_price, unit=unit,
               url=PRODUCT_URL.format(dan=p["dan"]) if p.get("dan") else None)


async def search(query: Optional[str], *, category: Optional[str] = None, diet: Optional[str] = None,
                 on_sale: bool = False, max_price: Optional[float] = None, price_sort: bool = False,
                 offset: int = 0, size: int = 5) -> tuple[Optional[int], list[dict]]:
    page, page_size, skip = page_window(offset, size)
    params: dict = {"pageSize": min(page_size, MAX_PAGE), "currentPage": page}
    if query:
        params["query"] = query
    if category:
        params["allCategories.id"] = category
    if diet:
        facet, term = DIETS[diet]
        params[facet] = term
    if price_sort:
        params["sort"] = "price_asc"
    data = await http.cached(http.cache_key("dm", params), SEARCH_CACHE_SECONDS,
                             lambda: http.get_json(NAME, SEARCH, params=params))
    return data.get("count"), [_hit(p) for p in (data.get("products") or [])[skip:skip + size]]


def _group(groups: list, header: str) -> Optional[str]:
    """The text of one description group, bullet points and lists flattened."""
    for g in groups:
        if g.get("header") != header:
            continue
        parts = []
        for block in g.get("contentBlock") or []:
            parts += block.get("bulletpoints") or []
            parts += block.get("texts") or []
            parts += [f"{d.get('title')}: {d.get('description')}" for d in block.get("descriptionList") or []]
        text = "; ".join(p.strip() for p in parts if isinstance(p, str) and p.strip())
        return re.sub(r"\s+", " ", text) or None
    return None


async def product(dan: str) -> dict:
    p = await http.get_json(NAME, DETAIL.format(dan=dan), ok=(404,))
    if p is None:
        raise http.UpstreamError(f"dm has no product {dan}.", 404)
    price = p.get("price") or {}
    size, unit_price, unit = _size_and_unit((price.get("infos") or [None])[0])
    groups = p.get("descriptionGroups") or []
    out = hit(id=str(p.get("dan") or dan), name=(p.get("title") or {}).get("headline"),
              brand=((p.get("brand") or {}).get("image") or {}).get("alt") or (p.get("brand") or {}).get("name"),
              size=size, price=euros(((price.get("price") or {}).get("current") or {}).get("value")),
              unit_price=unit_price, unit=unit)
    description = _group(groups, "Produktbeschreibung")
    if description:
        # ends in the article number and GTIN, which have their own fields
        description = description.split("; dm-Artikelnummer")[0]
    out.update({
        "gtin": str(p["gtin"]) if p.get("gtin") else None,
        "category": " / ".join(p.get("breadcrumbs") or []) or None,
        "price_note": (price.get("notIncreasedSince") or {}).get("text"),
        "features": p.get("pills") or None,
        "description": description,
        "ingredients": _group(groups, "Inhaltsstoffe") or _group(groups, "Zutaten"),
        "usage": _group(groups, "Verwendungshinweise"),
        "warnings": _group(groups, "Warnhinweise"),
        "image": ((p.get("images") or [{}])[0] or {}).get("src"),
        "url": PRODUCT_URL.format(dan=p.get("dan") or dan),
    })
    return out


# ---------------------------------------------------------------------------
# Stores
# ---------------------------------------------------------------------------
async def stores_near(lat: float, lng: float, radius_deg: float = 0.08) -> list[dict]:
    """dm finds stores by bounding box only; widened once if it is empty."""
    for r in (radius_deg, radius_deg * 4):
        data = await http.get_json(NAME, STORES.format(n=lat + r, w=lng - r, s=lat - r, e=lng + r),
                                   params={"countryCodes": "AT"})
        stores = (data or {}).get("stores") or []
        if stores:
            break
    out = []
    for s in stores:
        a, loc = s.get("address") or {}, s.get("location") or {}
        hours = {h.get("weekDay"): ", ".join(f"{t['opening']}-{t['closing']}" for t in h.get("timeRanges") or [])
                 for h in s.get("openingHours") or []}
        out.append({"id": s.get("storeId"), "address": a.get("street"), "zip": a.get("zip"),
                    "city": a.get("city"), "lat": loc.get("lat"), "lng": loc.get("lon"),
                    "hours": [hours.get(d) or "closed" for d in range(1, 8)] if hours else None})
    return out


_PIECES = re.compile(r"Verfügbar \((\d+) Stück\)")


async def availability(dan: str, stores: list[dict]) -> list[dict]:
    """Stock per store, with the piece count dm shows for its markets."""
    async def one(store):
        data = await http.get_json(NAME, STOCK.format(dan=dan), params={"pickupStoreId": store["id"]},
                                   ok=(400, 404))
        rows = [r for r in (data or {}).get("rows") or [] if "Markt" in (r.get("text") or "")]
        text = re.sub(r"<[^>]+>", "", rows[0]["text"]) if rows else ""
        count = _PIECES.search(text)
        if count:
            return {**store, "stock": "in stock", "pieces": int(count[1])}
        icon = rows[0].get("icon") if rows else None
        return {**store, "stock": {"GREEN": "in stock", "YELLOW": "low", "RED": "out of stock"}.get(icon, "no data")}
    return list(await asyncio.gather(*(one(s) for s in stores)))
