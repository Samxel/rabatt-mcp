"""BILLA, through the open API behind shop.billa.at. The app's own API wants a
built-in login and adds nothing the shop's lacks."""

import asyncio
import re
import urllib.parse
from datetime import date, timedelta
from typing import Optional

from rabatt import http
from rabatt.chains import hit, page_window
from rabatt.places import in_austria
from rabatt.units import per_base

NAME = "BILLA"
SHOP = "https://shop.billa.at/api/product-discovery"
STORES = "https://shop.billa.at/api/stores"
PRODUCT_URL = "https://shop.billa.at/produkte/{slug}"

# Facet terms of the personalPreference filter. BILLA has no organic filter.
DIETS = {"vegan": "Rein pflanzlich", "vegetarian": "Vegetarisch",
         "gluten_free": "Glutenfrei", "lactose_free": "Laktosefrei"}
CAN = {"max_price": True, "price_sort": True, "on_sale": True, "diets": set(DIETS)}

# more than 500 a page is a 400
MAX_PAGE = 500


def _path_term(query: str) -> str:
    """The query as a URL path segment. BILLA takes the search term in the
    path, so "%", "?" or "#" must be encoded or they end the path or break it,
    and an encoded slash is a 400; a slash becomes a space, which the search
    splits words on anyway ("1/2 liter" finds what "1 2 liter" does)."""
    return urllib.parse.quote(re.sub(r"[/\\]+", " ", query).strip(), safe="")


def _cents(value) -> Optional[float]:
    return round(value / 100, 2) if isinstance(value, (int, float)) else None


def _hit(p: dict) -> dict:
    price = p.get("price") or {}
    regular = price.get("regular") or {}
    current = _cents(regular.get("value"))
    # perStandardizedQuantity is the price of basePriceFactor baseUnitShort, e.g. 130 per 500 ml
    unit_price, unit = per_base(_cents(regular.get("perStandardizedQuantity")),
                                price.get("basePriceFactor"), price.get("baseUnitShort"))
    size = " ".join(str(x) for x in (p.get("amount"), p.get("volumeLabelShort")) if x)
    return hit(id=p.get("sku"), name=p.get("name"), brand=(p.get("brand") or {}).get("name"),
               size=size or None, price=current, unit_price=unit_price, unit=unit,
               was_price=_cents(price.get("crossed")), on_sale=bool(p.get("inPromotion")),
               url=PRODUCT_URL.format(slug=p["slug"]) if p.get("slug") else None)


async def search(query: Optional[str], *, category: Optional[str] = None, diet: Optional[str] = None,
                 on_sale: bool = False, max_price: Optional[float] = None, price_sort: bool = False,
                 offset: int = 0, size: int = 5) -> tuple[Optional[int], list[dict]]:
    page, page_size, skip = page_window(offset, size)
    params: dict = {"page": page, "pageSize": min(page_size, MAX_PAGE)}
    if diet:
        params["personalPreference"] = DIETS[diet]
    if on_sale:
        params["inPromotion"] = "true"
    if max_price is not None:
        params["price"] = f"range:0:{int(round(max_price * 100))}"
    if price_sort:
        params.update(sortBy="price", sortOrder="asc")
    if category:
        url = f"{SHOP}/categories/{category}/products"
    elif query:
        url = f"{SHOP}/products/search/{_path_term(query)}"
    else:
        url = f"{SHOP}/products"
    data = await http.get_json(NAME, url, params=params, ok=(404,))
    if data is None:
        return 0, []
    return data.get("total"), [_hit(p) for p in (data.get("results") or [])[skip:skip + size]]


def _nutrition(info: dict) -> Optional[dict]:
    for table in info.get("nutritionInfos") or []:
        values = {}
        for n in table.get("nutrients") or []:
            unit = (n.get("unit") or {}).get("symbol") or ""
            key = n.get("name")
            # energy comes twice, in kJ and kcal
            if key in values:
                values[key] += f" / {n.get('value')} {unit}"
            elif key:
                values[key] = f"{n.get('value')} {unit}".strip()
        if values:
            return {"per": table.get("label"), **values}
    return None


async def product(sku: str) -> dict:
    p = await http.get_json(NAME, f"{SHOP}/products/{sku}", ok=(404,))
    if p is None:
        raise http.UpstreamError(f"BILLA has no product {sku}.", 404)
    out = _hit(p)
    food = ((p.get("additionalInformation") or [{}])[0] or {}).get("foodInformation") or {}
    allergens = [a.get("value1") for a in food.get("allergyAdvice") or []
                 if a.get("value2Code") == "CONTAINS" and a.get("value1")]
    trail = (p.get("parentCategories") or [[]])[0]
    out.update({
        "category": " / ".join(c["name"] for c in trail) or None,
        "category_code": trail[-1]["slug"] if trail else None,
        "description": p.get("descriptionLong") or p.get("descriptionShort") or None,
        "origin": p.get("countryOfOrigin") or None,
        "allergens": ", ".join(allergens) or None,
        "storage": p.get("storageAndUsageStatements") or None,
        "nutrition": _nutrition(food),
        "image": (p.get("images") or [None])[0],
    })
    return out


# ---------------------------------------------------------------------------
# Stores
# ---------------------------------------------------------------------------
_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


async def all_stores() -> list[dict]:
    async def fetch():
        rows = await http.get_json(NAME, STORES)
        out = []
        for s in rows or []:
            pos = s.get("position") or {}
            if not in_austria(pos.get("lat"), pos.get("lng")):
                continue
            hours = {o.get("dayOfWeek"): "-".join(o.get("times") or []) for o in s.get("openingTimes") or []}
            out.append({"id": s.get("storeId"), "name": s.get("subBrand"),
                        "address": s.get("street"), "zip": s.get("zip"), "city": s.get("city"),
                        "lat": pos["lat"], "lng": pos["lng"],
                        "hours": [hours.get(d) or "closed" for d in _DAYS] if hours else None})
        return out
    return await http.cached("billa:stores", 24 * 3600, fetch)


async def availability(sku: str, stores: list[dict]) -> list[dict]:
    """Stock level per store; the API takes one product and one store a call."""
    levels = {"ENOUGH_STOCK": "in stock", "LOW_STOCK": "low", "OUT_OF_STOCK": "out of stock"}

    async def one(store):
        data = await http.get_json(NAME, f"{SHOP}/stock-prediction",
                                   params={"sku": sku, "storeId": store["id"]}, ok=(400, 404))
        level = (data or {}).get("stockLevel")
        return {**store, "stock": levels.get(level, "no data")}
    return list(await asyncio.gather(*(one(s) for s in stores)))


# ---------------------------------------------------------------------------
# Leaflets
# ---------------------------------------------------------------------------
def region(plz: Optional[str]) -> str:
    """The Publitas region slug of an Austrian postcode."""
    if plz and plz[:2] in ("67", "68", "69"):
        return "vorarlberg"
    if plz and plz[:2] == "99":  # East Tyrol (Lienz) is Tyrol, not Carinthia
        return "tirol"
    return {"1": "wien", "2": "niederoesterreich", "3": "niederoesterreich", "4": "oberoesterreich",
            "5": "salzburg", "6": "tirol", "7": "burgenland", "8": "steiermark",
            "9": "kaernten"}.get((plz or "1")[:1], "wien")


async def leaflets(plz: Optional[str], today: Optional[date] = None) -> list[dict]:
    """This week's BILLA and BILLA PLUS leaflets (page images on Publitas).
    A leaflet runs Thursday to Wednesday under the week it starts in, and the
    next one is only put up the day it starts."""
    today = today or date.today()
    year, week, _ = (today - timedelta(days=3)).isocalendar()  # Mon-Wed still show last week's
    out = []
    for group, prefix, label in (("billa-at", "billa_fb", "BILLA"), ("billa-plus", "billa_plus_fb", "BILLA PLUS")):
        url = f"https://view.publitas.com/{group}/{prefix}_kw{week}_{year}_{region(plz)}"
        data = await http.get_json(NAME, f"{url}/data.json", ok=(404,))
        if data is not None:
            monday = date.fromisocalendar(year, week, 1)
            out.append({"chain": label, "title": (data.get("config") or {}).get("publicationTitle"),
                        "valid_from": (monday + timedelta(days=3)).isoformat(),
                        "valid_to": (monday + timedelta(days=9)).isoformat(),
                        "pages": data.get("numPages"), "url": url})
    return out
