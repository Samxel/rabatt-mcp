"""SPAR (with EUROSPAR, INTERSPAR and Maximarkt), through the SPAR app's API.
interspar.at turns away anything that is not a browser."""

from datetime import date, datetime, timedelta, timezone
from typing import Optional

from rabatt import http
from rabatt.chains import hit
from rabatt.places import in_austria
from rabatt.units import per_base

NAME = "SPAR"
BASE = "https://api-scp.spar-ics.com/mobile/b2c/apps/spar/v1/spar-app-at/v9/public"
# not needed for an answer, but what the app sends
HEADERS = {"sp-app-version": "2.14.0", "sp-app-language": "de", "sp-device-os-type": "android",
           "sp-device-type": "phone", "sp-build": "GooglePlay"}

DIETS = {"vegan": "vegan", "vegetarian": "vegetarian", "organic": "organic",
         "gluten_free": "withoutGluten", "lactose_free": "withoutLactose"}
# The calculatedPrice filter drops every price from the answer instead of
# filtering, and the API has no sort at all.
CAN = {"max_price": False, "price_sort": False, "on_sale": True, "diets": set(DIETS)}

PAGE = 32  # fixed by the API


def _money(m) -> Optional[float]:
    if not isinstance(m, dict) or m.get("integer") is None:
        return None
    value = m["integer"] + (m.get("fraction") or 0) / 100
    return round(-value if m.get("isNegative") else value, 2)


def _prices(price: dict) -> dict:
    current = _money(price.get("calculatedPrice"))
    unit_price, unit = per_base(_money(price.get("comparisonPrice_price")),
                                price.get("comparisonPrice_quantity"), price.get("comparisonPrice_unit"))
    savings = _money(price.get("savings")) or 0
    return {"price": current, "unit_price": unit_price, "unit": unit,
            "was_price": round(current + savings, 2) if current is not None and savings > 0 else None,
            "on_sale": bool(price.get("inAngebot") or price.get("hasAktionsPrice")
                            or price.get("isPreisGesenkt"))}


def _hit(p: dict) -> dict:
    # some hits (pre-order items, ads) come without a price
    return hit(id=p.get("id"), name=p.get("name2"), brand=p.get("name1"), size=p.get("name3"),
               **_prices(p.get("price") or {}))


async def _page(url: str, params: dict, page: int) -> dict:
    return await http.get_json(NAME, f"{url}/{page}", params=params, headers=HEADERS, ok=(404, 500)) or {}


async def search(query: Optional[str], *, category: Optional[str] = None, diet: Optional[str] = None,
                 on_sale: bool = False, max_price: Optional[float] = None, price_sort: bool = False,
                 offset: int = 0, size: int = 5) -> tuple[Optional[int], list[dict]]:
    filters = []
    if diet:
        filters.append(f"{DIETS[diet]}:true")
    if on_sale:
        filters.append("inAngebot:true")
    params: dict = {"filter": filters} if filters else {}
    if category:
        url = f"{BASE}/productworld/category/{category}"
    else:
        url = f"{BASE}/productworld/productsearch"
        params.update(query=query or "", smartSearch="false")
    first, skip = divmod(offset, PAGE)
    last = (offset + size - 1) // PAGE + 1
    items: list = []
    total = 0
    # one page after the other, and only while there is more: SPAR locks out bursts
    for number in range(first + 1, last + 1):
        answer = await _page(url, params, number)
        # a category answers with {categories, products: {...}}, a search with the products directly
        page = (answer.get("products") if category else answer) or {}
        total = page.get("totalHits") or total
        items += page.get("items") or []
        if number * PAGE >= (total or 0):
            break
    return total, [_hit(i) for i in items[skip:skip + size]]


async def product(product_id: str) -> dict:
    p = await http.get_json(NAME, f"{BASE}/productworld/details/{product_id}", headers=HEADERS, ok=(404,))
    if p is None:
        raise http.UpstreamError(f"SPAR has no product {product_id}.", 404)
    details = {d.get("title"): d for d in p.get("productDetails") or []}

    def text(title):
        value = (details.get(title) or {}).get("value")
        return value.strip() if isinstance(value, str) and value.strip() else None

    nutrition = None
    for table in (details.get("Nutrition-Table") or {}).get("nutritionTables") or []:
        nutrition = {"per": table.get("description")}
        nutrition.update({i["title"].strip(): i["value"] for i in table.get("items") or [] if i.get("title")})
        break
    description = " ".join(d.get("value", "") for d in p.get("productDescription") or []).strip()
    out = hit(id=p.get("id"), name=p.get("description"), brand=p.get("title"), size=p.get("quantity"),
              **_prices(p.get("storePrice") or {}))
    out.update({
        "description": description or text("Produktbezeichnung"),
        "origin": text("Ursprungsland/Herkunftsort") or text("Land"),
        "allergens": text("Allergene"),
        "ingredients": text("Zutaten"),
        "storage": text("Lagerhinweis"),
        "nutrition": nutrition,
        "image": ((p.get("images") or [{}])[0] or {}).get("url"),
    })
    return out


# ---------------------------------------------------------------------------
# Stores
# ---------------------------------------------------------------------------
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


async def all_stores() -> list[dict]:
    async def fetch():
        data = await http.get_json(NAME, f"{BASE}/shops", headers=HEADERS)
        out = []
        for s in (data or {}).get("shop") or []:
            loc = s.get("location") or {}
            geo = loc.get("geo") or {}
            # the list also has SPAR's restaurants and party services
            if not in_austria(geo.get("lat"), geo.get("lon")) or "Restaurant" in (s.get("shopTypeName") or ""):
                continue
            hours = s.get("openhours") or {}
            out.append({"id": str(s.get("id")), "name": s.get("shopTypeName") or s.get("name"),
                        "address": loc.get("address"), "zip": loc.get("post"), "city": loc.get("city"),
                        "lat": geo["lat"], "lng": geo["lon"],
                        "hours": [", ".join(f"{t['open']}-{t['close']}" for t in hours.get(d) or []) or "closed"
                                  for d in _DAYS] if hours else None})
        return out
    return await http.cached("spar:stores", 24 * 3600, fetch)


async def availability(product_id: str, stores: list[dict]) -> list[dict]:
    """Whether each store lists the product. SPAR knows no stock levels:
    NOINFO means the store has no data, not that it is sold out."""
    data = await http.get_json(NAME, f"{BASE}/productworld/availabilities/{product_id}",
                               headers=HEADERS, ok=(404,))
    status = {i.get("storeId"): i.get("availability") for i in (data or {}).get("items") or []}
    labels = {"AVAILABLE": "listed", "NOINFO": "no data"}
    return [{**s, "stock": labels.get(status.get(s["id"]), "not listed")} for s in stores]


# ---------------------------------------------------------------------------
# Leaflets
# ---------------------------------------------------------------------------
MAX_LEAFLET_DAYS = 31


def _day(stamp: str) -> date:
    """A UTC timestamp as the Austrian calendar day it falls on (midnight there is 22:00 or 23:00 UTC)."""
    return (datetime.fromisoformat(stamp.replace("Z", "+00:00")) + timedelta(hours=2)).date()


async def leaflets(region_name: Optional[str], upcoming: bool) -> list[dict]:
    """SPAR's leaflets for one province, current ones or only those that have
    not started yet."""
    data = await http.cached("spar:catalog", 3600,
                             lambda: http.get_json(NAME, f"{BASE}/catalog", headers=HEADERS))
    now = datetime.now(timezone.utc).isoformat()
    out, seen = [], set()
    for region in (data or {}).get("regions") or []:
        if region_name and region.get("name") != region_name:
            continue
        for kind in region.get("types") or []:
            for leaflet in kind.get("leaflets") or []:
                starts, ends = leaflet.get("validFrom") or "", leaflet.get("validTo") or ""
                if (starts > now) != upcoming or ends < now or leaflet.get("url") in seen:
                    continue
                # magazines and the party-service folder run for months or years; leaflets for weeks
                if starts and ends and (_day(ends) - _day(starts)).days > MAX_LEAFLET_DAYS:
                    continue
                seen.add(leaflet.get("url"))
                out.append({"chain": kind.get("name"), "title": leaflet.get("name"),
                            "valid_from": _day(starts).isoformat() if starts else None,
                            "valid_to": _day(ends).isoformat() if ends else None,
                            "url": leaflet.get("url")})
    return out
