import argparse
import asyncio
import functools
import inspect
import json
import logging
import re
from datetime import date
from typing import Literal, Optional

from mcp.server import MCPServer
from mcp.server.caching import CacheHint
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from rabatt import categories, http, places
from rabatt.chains import CHAINS, LABEL, Chain, Diet, billa, by_unit_price, dm, hofer, matches_price, spar

HOST = "127.0.0.1"
# geizhals-mcp serves on 8000, willhaben-mcp on 8010 and kleinanzeigen-mcp on 8020,
# so all four can run side by side
PORT = 8030
MCP_PATH = "/mcp"

MODULES = {"billa": billa, "spar": spar, "hofer": hofer, "dm": dm}

# Sent once when a client connects, so what every tool shares is said here
# instead of in each tool's description, which the model reads on every turn.
INSTRUCTIONS = """\
Prices of Austrian supermarkets and drugstores: BILLA (incl. BILLA PLUS), SPAR \
(incl. EUROSPAR, INTERSPAR), HOFER and dm. Prices are in EUR and are the \
chains' national prices; a single store can differ.

Which tool to use:
- a product by name, or the cheapest of something: search_products. It asks \
every chain at once; chains narrows it.
- what a whole shopping list costs at each chain: compare_basket.
- a product type at one chain: list_categories, then browse_category.
- what is on sale now, or HOFER's promotions of the coming days: get_promotions.
- more on one hit: get_product. Whether a store near the user has it: \
check_availability. Stores near a place: find_stores.

Hits: id is the chain's own product id (use it with that chain only), price \
the current price, unit_price the price per 1 kg, 1 l or 1 piece (unit) for \
comparing pack sizes across chains. on_sale and was_price only appear on \
sale items, available_from only on HOFER promotion items that start later.

Chains differ in what they can filter: diet filters exist at BILLA (no \
organic), SPAR and dm, none at HOFER; on_sale at BILLA and \
SPAR. A chain that cannot apply a filter is left out with a note rather than \
shown unfiltered. Where a chain cannot sort or cap the price itself, it is done \
here on its 60 most relevant hits.

Paging is per chain: next_offset is where that chain's next page starts, \
has_more whether anything is left.

Places: near takes an Austrian postcode or town. Without it, the user's \
default from the RABATT_NEAR setting is used, if set.

dm's search is slow to answer repeated calls (it rate-limits), so prefer one \
broad dm search over several narrow ones. Fields without a value are left out \
of results.

BILLA and dm products carry a url to their product page: whenever you name one \
to the user, give its link. SPAR and HOFER products have none.
"""

# The tool list only changes with a new release, so clients on the 2026-07-28
# protocol may keep it for a day instead of asking again on every connect.
mcp = MCPServer("rabatt-mcp", instructions=INSTRUCTIONS,
                cache_hints={"tools/list": CacheHint(ttl_ms=24 * 60 * 60 * 1000, scope="public")})

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s: %(message)s')
# httpx logs every request at INFO
logging.getLogger("httpx").setLevel(logging.WARNING)


def _prune(value):
    """Drop the null fields from every dict in `value`; lists keep their items."""
    if isinstance(value, dict):
        return {k: _prune(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_prune(v) for v in value]
    return value


# Every tool only reads. All but list_categories, which answers from the
# shipped trees, go out to the chains.
ONLINE = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
LOCAL = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


def _slim_schema(node):
    """Cut what pydantic adds to every parameter but no model needs: a
    ``title`` that repeats the name, and for an optional parameter the
    ``"default": null`` and the ``null`` branch of its ``anyOf``. Validation
    still runs on the full Python signature."""
    if not isinstance(node, dict):
        return node
    node.pop("title", None)
    if "default" in node and node["default"] is None:
        del node["default"]
        branches = [b for b in node.get("anyOf", []) if b != {"type": "null"}]
        if branches:
            del node["anyOf"]
            if len(branches) == 1:
                node.update(branches[0])
            else:
                node["anyOf"] = branches
    for key in ("properties", "$defs"):
        for child in node.get(key, {}).values():
            _slim_schema(child)
    for key in ("items", "additionalProperties"):
        _slim_schema(node.get(key))
    for branch in node.get("anyOf", []):
        _slim_schema(branch)
    return node


def _register(fn, annotations: ToolAnnotations):
    """Register `fn` (its docstring dedented, since only Python 3.13+ does that
    itself) and slim its parameter schema."""
    mcp.tool(description=inspect.cleandoc(fn.__doc__ or ""), annotations=annotations,
             structured_output=False)(fn)
    tool = mcp._tool_manager.get_tool(fn.__name__)
    tool.parameters = _slim_schema(tool.parameters)
    return fn


def _tool(fn=None, *, annotations: ToolAnnotations = ONLINE):
    """Register `fn` as a tool whose dict result goes out as compact JSON with
    its null fields left out. structured_output stays off: it would send every
    result a second time and add an output schema to the tool listing."""
    if fn is None:
        return functools.partial(_tool, annotations=annotations)

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        result = await fn(*args, **kwargs)
        return json.dumps(_prune(result), ensure_ascii=False, separators=(",", ":"))
    return _register(wrapper, annotations)


# One call must not flood the model's context: four chains times 20 hits is
# already ~8k tokens. Larger asks are clamped; `offset` pages through the rest.
MAX_ROWS = 20
MAX_STORES = 10
# hits a chain is asked for when the sort or price cap has to be done here
CLIENT_SIDE_POOL = 60


def _cap(value: int, name: str, top: int = MAX_ROWS) -> int:
    if value < 1:
        raise ToolError(f"{name} must be at least 1 (got {value}).")
    return min(value, top)


def _relevant(hits: list[dict], query: Optional[str], strict: bool = False) -> list[dict]:
    """The hits that name a query word (its first five letters, so "nudeln"
    keeps "Reisnudeln"). Re-sorting by price lifts whatever is cheapest in a
    chain's loosely matched results, like rice under "nudeln" or tea under
    "kaffee"; this keeps the sort to what was asked for."""
    stems = [categories.fold(w)[:5] for w in (query or "").split() if len(w) > 2]
    if not stems:
        return hits
    kept = [h for h in hits if any(s in categories.fold(f"{h.get('name')} {h.get('brand')}") for s in stems)]
    return kept if strict else (kept or hits)


def _paging(total: Optional[int], offset: int, returned: int, rows: int) -> dict:
    """Where a chain's results stand, so paging stops on a signal instead of on
    an empty page. Without a total, a full page means there may be more."""
    more = offset + returned < total if total is not None else returned >= rows
    return {"next_offset": offset + returned if more and returned else None, "has_more": bool(more and returned)}


def _chains(chains: Optional[list[Chain]]) -> list[str]:
    return [c for c in CHAINS if not chains or c in chains]


async def _guarded(chain: str, coro) -> dict:
    """One chain failing leaves the others' answers standing."""
    try:
        return await coro
    except ToolError as exc:
        return {"error": str(exc)}


async def _list(chain: str, query: Optional[str], *, category: Optional[str] = None,
                diet: Optional[str], on_sale: bool, max_price: Optional[float],
                sort: str, rows: int, offset: int) -> dict:
    """One chain's page of hits, with what the chain cannot do itself done here."""
    module = MODULES[chain]
    can = module.CAN
    if diet and diet not in can["diets"]:
        return {"note": f"no {diet} filter at {LABEL[chain]}, left out"}
    if on_sale and not can["on_sale"]:
        return {"note": f"no sale filter at {LABEL[chain]}, left out"
                        + (" (see get_promotions)" if chain == "hofer" else "")}
    local_price = max_price is not None and not can["max_price"]
    local_sort = sort == "unit_price" or (sort == "price" and not can["price_sort"])
    kwargs = dict(category=category, diet=diet, on_sale=on_sale,
                  max_price=max_price if can["max_price"] else None,
                  price_sort=sort == "price" and can["price_sort"])
    if not (local_price or local_sort):
        total, hits = await module.search(query, offset=offset, size=rows, **kwargs)
        return {"total": total, **_paging(total, offset, len(hits), rows), "hits": hits}
    total, pool = await module.search(query, offset=0, size=CLIENT_SIDE_POOL, **kwargs)
    if not pool:
        return {"total": total or 0, "hits": []}
    pool = [h for h in pool if matches_price(h, max_price)]
    if local_sort:
        pool = _relevant(pool, query)
    if sort == "unit_price":
        pool = by_unit_price(pool)
    elif sort == "price":
        pool = sorted(pool, key=lambda h: (h.get("price") is None, h.get("price") or 0))
    page = pool[offset:offset + rows]
    # past the pool nothing more can be sorted here, whatever the chain's total
    result: dict = {**_paging(len(pool), offset, len(page), rows), "hits": page}
    notes = []
    if (total or 0) > CLIENT_SIDE_POOL:
        result["total"] = total
        done = " and ".join(w for w, on in (("price cap", local_price), ("sort", local_sort)) if on)
        notes.append(f"{done} done here on the {CLIENT_SIDE_POOL} most relevant of {total} hits, so not "
                     f"necessarily the overall cheapest; a narrower query or category gets closer")
    else:
        # the whole result set was in the pool, so what is left of it is the total
        result["total"] = len(pool)
    if offset >= len(pool):
        notes.append(f"only the {CLIENT_SIDE_POOL} most relevant hits can be sorted or capped here")
    if notes:
        result["note"] = "; ".join(notes)
    return result


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------
@_tool
async def search_products(
    query: str,
    *,
    chains: Optional[list[Chain]] = None,
    diet: Optional[Diet] = None,
    on_sale: bool = False,
    max_price: Optional[float] = None,
    sort: Literal["", "price", "unit_price"] = "",
    rows: int = 5,
    offset: int = 0,
) -> dict:
    """Search products by keyword at every chain (or the given ``chains``)
    at once, e.g. "hafermilch" or "milka". Put a brand in the query.

    Returns one entry per chain: ``{total, next_offset, has_more, hits}``, or
    a ``note`` when the chain was left out or sorted here.

    Args:
        query: Free-text search term, German works best.
        diet: Keep only vegan, vegetarian, organic, gluten_free or
            lactose_free products.
        on_sale: Only products on sale right now.
        max_price: Highest price in EUR.
        sort: "" (relevance, default), "price" (cheapest first) or
            "unit_price" (cheapest per kg / l / piece, for comparing).
            Where a chain cannot sort itself it is done on its 60 most
            relevant hits, which a note then says.
        rows: Hits per chain, at most 20. Default 5.
        offset: Paging offset per chain. Default 0.
    """
    rows = _cap(rows, "rows")
    names = _chains(chains)
    answers = await asyncio.gather(*(_guarded(c, _list(
        c, query, diet=diet, on_sale=on_sale, max_price=max_price, sort=sort, rows=rows, offset=offset))
        for c in names))
    return dict(zip(names, answers))


@_tool
async def browse_category(
    chain: Chain,
    category: str,
    *,
    diet: Optional[Diet] = None,
    on_sale: bool = False,
    max_price: Optional[float] = None,
    sort: Literal["", "price", "unit_price"] = "",
    rows: int = 10,
    offset: int = 0,
) -> dict:
    """List the products of one category at one chain. Take the code from
    ``list_categories`` or a product's ``category_code`` instead of guessing.

    Args:
        category: The chain's category code.
        diet / on_sale / max_price / sort: As in search_products.
        rows: Hits, at most 20. Default 10.
        offset: Paging offset. Default 0.
    """
    rows = _cap(rows, "rows")
    if categories.name(chain, category) is None:
        raise ToolError(f"'{category}' is not a {LABEL[chain]} category code; look it up with list_categories.")
    result = await _list(chain, None, category=category, diet=diet, on_sale=on_sale,
                         max_price=max_price, sort=sort, rows=rows, offset=offset)
    return {"category": categories.name(chain, category), **result}


@_tool(annotations=LOCAL)
async def list_categories(query: Optional[str] = None, *, chain: Optional[Chain] = None,
                          limit: int = 40) -> dict:
    """Look up category codes by German name, for ``browse_category``.
    Matches the category's own name ("milch" finds "Kühlwaren / Milch"), or
    its whole path if no name matches, and returns ``{count, <chain>: [{code,
    path}]}``.

    Args:
        query: Case- and accent-insensitive substring. Omit to list all.
        limit: Categories in all, at most 100. Default 40.
    """
    limit = _cap(limit, "limit", 100)
    found = categories.search(query, chain)
    out: dict = {"count": sum(len(rows) for rows in found.values())}
    for c, rows in found.items():
        if limit <= 0:
            break
        out[c], limit = rows[:limit], limit - len(rows[:limit])
    return out


@_tool
async def get_product(chain: Chain, product_id: str) -> dict:
    """Full detail of one product: price and unit price, description,
    ingredients, allergens, origin, nutrition (where the chain has them),
    category and a picture. BILLA and dm add the product page ``url``, as
    their search hits do.

    Args:
        product_id: A hit's ``id`` from the same chain.
    """
    return await MODULES[chain].product(product_id)


# A basket asks every chain once per item, one item after the other (SPAR and
# dm hold back bursts), so it is kept to a weekly shop's size.
MAX_BASKET = 15
# the cheapest of a chain's few most relevant matches stands in for an item
BASKET_CANDIDATES = 3
# dm sells drugstore goods; for food it answers with look-alikes (a chocolate
# bar for "vollmilch"), so a basket asks it only when named
BASKET_CHAINS = ("billa", "spar", "hofer")
_QUANTITY = re.compile(r"^\s*(\d+)\s*[x×]\s*(.+)$", re.IGNORECASE)
_WORD = re.compile(r"[a-z0-9]+")


def _basket_item(text: str) -> tuple[int, str]:
    """"2x butter" -> (2, "butter"); "butter" -> (1, "butter")."""
    match = _QUANTITY.match(text)
    return (int(match[1]), match[2].strip()) if match else (1, text.strip())


def _singular(word: str) -> str:
    """A rough German singular, so "bananen" and "banane" meet."""
    for ending in ("en", "n", "e", "s"):
        if len(word) > 4 and word.endswith(ending):
            return word[:-len(ending)]
    return word


_SIZE = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:kg|g|l|ml|cl|stk|stück)\b", re.IGNORECASE)


def _words(text: str) -> list[str]:
    # "Butter-Topfengolatsche" is one compound whose head is the pastry, so a
    # hyphenated name is read as one word rather than as "butter" and more
    return _WORD.findall(categories.fold(text).replace("-", ""))


# words in a name that say how it is sold or kept, not what it is, so they
# neither make a product less of a match nor favour a brand that leaves them out
_PACKING = {"per", "pro", "je", "kg", "g", "l", "ml", "cl", "stk", "stuck", "packung", "pkg", "lose", "ca",
            "aus", "von", "mit", "und", "der", "die", "das", "fur", "m", "s", "xl", "grosse",
            "bio", "frisch", "frische", "langer", "haltbar", "haltbare", "fett", "bodenhaltung",
            "freilandhaltung", "freiland", "osterreichische", "osterreich", "standard", "klassisch"}


def _rank(hit: dict, query: str) -> Optional[tuple[int, int]]:
    """How well a product's name says it is the item, lower is better, or None
    if it does not name it. First whole words (0) before compound tails (1,
    "butter" in "Teebutter"); a word that is missing or only starts a compound
    ("Bananenchips") rules it out. Then how many other words the name has
    besides the brand and packing words ("Bananen per kg" before "Pudding
    Bananen")."""
    brand = set(_words(hit.get("brand") or ""))
    tokens = [t for t in _words(hit.get("name") or "") if not t[0].isdigit()]
    words = [w for w in _words(query) if len(w) > 2 and not w[0].isdigit()]
    tail, used = 0, set()
    for w in words:
        whole = [t for t in tokens + sorted(brand) if _singular(t) == _singular(w)]
        if whole:
            used.update(whole)
            continue
        ends = [t for t in tokens if t.endswith(w)]
        if not ends:
            return None
        tail = 1
        used.update(ends)
    return tail, len([t for t in tokens if t not in used and t not in brand and t not in _PACKING])


def _names_item(hit: dict, query: str) -> bool:
    return _rank(hit, query) is not None


async def _candidates(chain: str, query: str) -> list[dict]:
    """A chain's priced hits that name the item, whole-word matches first and
    otherwise in the chain's order of relevance. A query with a size ("1l")
    that finds nothing is tried once more without it."""
    for q in dict.fromkeys((query, _SIZE.sub("", query).strip())):
        if not q:
            continue
        _, hits = await MODULES[chain].search(q, offset=0, size=12)
        ranked = [{**h, "_rank": r} for h in hits if h.get("price") is not None
                  for r in [_rank(h, query)] if r is not None]
        if ranked:
            return sorted(ranked, key=lambda h: h["_rank"])
    return []


def _pick(candidates: list[dict], unit: Optional[str]) -> tuple[Optional[dict], list[dict]]:
    """The candidate that names the item best. Whole words come before
    compound tails; within that, products sold by `unit` before those without
    a unit price (which says nothing against it), and one in another unit
    never counts; then the fewest other words, and only then the price, so a
    cheaper banana pudding does not stand in for bananas. The next candidates
    come along as alternatives in case the pick is wrong."""
    for tail in sorted({h["_rank"][0] for h in candidates}):
        level = [h for h in candidates if h["_rank"][0] == tail]
        same = ([h for h in level if h.get("unit") == unit] or [h for h in level if h.get("unit") is None]
                if unit else level)
        if not same:
            continue
        same = sorted(same, key=lambda h: h["_rank"])
        best = [h for h in same[:BASKET_CANDIDATES] if h["_rank"] == same[0]["_rank"]]
        pick = min(best, key=lambda h: h["price"])
        return pick, [h for h in same if h is not pick][:2]
    return None, []


@_tool
async def compare_basket(items: list[str], *, chains: Optional[list[Chain]] = None) -> dict:
    """What a shopping list costs at each chain. Give one product per item,
    as specific as a search ("vollmilch 1l", "barilla spaghetti"), with an
    optional quantity ("2x butter"). For each chain and item it takes the
    product whose name matches the item best, sold by the same unit (l, kg,
    piece) as at most chains, and the cheapest of equally good matches. Each
    pick lists up to two ``others``: if the pick is not what was meant (a
    banana pudding for bananas), say so and use one of those instead.

    Returns per chain ``{total, found, missing, items}``, ``cheapest``: the
    chain with the lowest total among those that found every item, and
    ``cheapest_mix``: each item at whichever chain sells it cheapest.

    Args:
        items: The shopping list, at most 15 items.
        chains: Default BILLA, SPAR and HOFER; add dm for drugstore goods,
            it has no food.
    """
    if not items:
        raise ToolError("Pass at least one item.")
    if len(items) > MAX_BASKET:
        raise ToolError(f"At most {MAX_BASKET} items per basket (got {len(items)}).")
    wanted = [_basket_item(i) for i in items if i.strip()]
    names = _chains(chains or list(BASKET_CHAINS))

    async def gather(chain):
        # one item after the other: SPAR and dm hold back bursts
        return [await _candidates(chain, query) for _, query in wanted]
    found = dict(zip(names, await asyncio.gather(*(_guarded(c, gather(c)) for c in names))))

    # what an item is sold by (l, kg, stk) is what most chains' best match is
    # sold by, so a chocolate bar in kg does not stand in for milk in litres
    units = []
    for i in range(len(wanted)):
        tops = [f[i][0].get("unit") for f in found.values() if isinstance(f, list) and f[i] and f[i][0].get("unit")]
        units.append(max(dict.fromkeys(tops), key=tops.count) if tops else None)

    answers: dict = {}
    for chain, candidates in found.items():
        if isinstance(candidates, dict):  # the chain failed
            answers[chain] = candidates
            continue
        picks, missing, total = [], [], 0.0
        for (quantity, query), options, unit in zip(wanted, candidates, units):
            hit, others = _pick(options, unit)
            if hit is None:
                missing.append(query)
                continue
            total += quantity * hit["price"]
            picks.append({"item": query, "quantity": quantity if quantity > 1 else None,
                          **{k: hit.get(k) for k in ("id", "name", "size", "price", "on_sale", "url")},
                          "others": [{k: o.get(k) for k in ("id", "name", "size", "price", "url")} for o in others]
                          or None})
        answers[chain] = {"total": round(total, 2), "found": len(picks), "missing": missing or None,
                          "items": picks}
    complete = {c: a["total"] for c, a in answers.items() if "items" in a and not a["missing"]}
    mix, mix_total = [], 0.0
    for quantity, query in wanted:
        offers = [(c, p) for c, a in answers.items() for p in a.get("items") or [] if p["item"] == query]
        if offers:
            chain, pick = min(offers, key=lambda cp: cp[1]["price"])
            mix_total += quantity * pick["price"]
            mix.append({"item": query, "chain": chain, "name": pick["name"], "price": pick["price"],
                        "url": pick.get("url")})
    return {
        "chains": answers,
        "cheapest": min(complete, key=complete.get) if complete else None,
        "note": None if complete else "no chain found every item; compare the totals with their missing items",
        "cheapest_mix": {"total": round(mix_total, 2), "items": mix} if mix else None,
    }


def _today(store: dict) -> Optional[str]:
    hours = store.get("hours")
    return hours[date.today().weekday()] if hours else None


def _out(store: dict, lat: float, lng: float) -> dict:
    """A store as a result: no coordinates or week, the distance and today's hours."""
    keep = {k: v for k, v in store.items() if k not in ("lat", "lng", "hours")}
    if store.get("lat") is not None:
        keep["km"] = places.km(lat, lng, store["lat"], store["lng"])
    keep["open_today"] = _today(store)
    return keep


async def _nearest(chain: str, lat: float, lng: float, plz: str, limit: int) -> list[dict]:
    if chain == "billa":
        stores = await billa.all_stores()
    elif chain == "spar":
        stores = await spar.all_stores()
    elif chain == "dm":
        stores = await dm.stores_near(lat, lng)
    else:
        stores = await hofer.stores_near(plz)
    stores = [s for s in stores if places.in_austria(s.get("lat"), s.get("lng"))]
    return sorted(stores, key=lambda s: places.km(lat, lng, s["lat"], s["lng"]))[:limit]


@_tool
async def find_stores(near: Optional[str] = None, *, chains: Optional[list[Chain]] = None,
                      limit: int = 3) -> dict:
    """The stores closest to a place, per chain, with ``id`` (what
    check_availability takes), address, distance in ``km`` and the hours open
    today.

    Args:
        near: An Austrian postcode or town; defaults to RABATT_NEAR.
        limit: Stores per chain, at most 10. Default 3.
    """
    limit = _cap(limit, "limit", MAX_STORES)
    lat, lng, plz, town = places.locate(near)
    names = _chains(chains)

    async def one(chain):
        stores = [_out(s, lat, lng) for s in await _nearest(chain, lat, lng, plz, limit)]
        return stores or {"note": f"no {LABEL[chain]} store found near {plz} {town}"}
    answers = await asyncio.gather(*(_guarded(c, one(c)) for c in names))
    return {"near": f"{plz} {town}", **dict(zip(names, answers))}


@_tool
async def check_availability(chain: Chain, product_id: str, *, near: Optional[str] = None,
                             store_id: Optional[str] = None, limit: int = 5) -> dict:
    """Whether stores near a place (or one store) have a product: ``stock``
    is "in stock", "low", "out of stock" or "no data" (HOFER's red light is
    "low or out of stock"); dm adds ``pieces``.

    BILLA, dm and HOFER give stock levels; SPAR only says whether a store
    "listed" the product. HOFER keeps stock data for promotion items only.

    Args:
        product_id: A hit's ``id`` from the same chain.
        near: An Austrian postcode or town; defaults to RABATT_NEAR.
        store_id: One store's ``id`` from find_stores instead of the nearest.
        limit: Stores to check, at most 10. Default 5.
    """
    limit = _cap(limit, "limit", MAX_STORES)
    if chain == "hofer":
        if not (near or places.home()):
            raise ToolError("HOFER finds stock by place: pass near (the store's postcode or town).")
        lat, lng, plz, town = places.locate(near)
        stores = await hofer.availability(product_id, plz)
        if stores is None:
            return {"note": "HOFER keeps stock data for promotion items only, not for this product."}
        if store_id:
            stores = [s for s in stores if s["id"] == store_id]
            if not stores:
                raise ToolError(f"No HOFER store '{store_id}' near {plz} {town}; take one from find_stores "
                                f"and pass its postcode as near.")
        stores = sorted(stores, key=lambda s: places.km(lat, lng, s["lat"], s["lng"])
                        if s.get("lat") is not None else 1e9)[:limit]
        return {"stores": [_out(s, lat, lng) for s in stores]}
    if store_id:
        if chain in ("billa", "spar"):
            every = await MODULES[chain].all_stores()
            stores = [s for s in every if s["id"] == store_id]
            if not stores:
                raise ToolError(f"'{store_id}' is not a {LABEL[chain]} store id; take one from find_stores.")
        else:
            stores = [{"id": store_id}]
        checked = await MODULES[chain].availability(product_id, stores)
        return {"stores": [{k: v for k, v in s.items() if k not in ("lat", "lng", "hours")} for s in checked]}
    lat, lng, plz, town = places.locate(near)
    stores = await _nearest(chain, lat, lng, plz, limit)
    checked = await MODULES[chain].availability(product_id, stores)
    return {"near": f"{plz} {town}", "stores": [_out(s, lat, lng) for s in checked]}


@_tool
async def get_promotions(
    *,
    chains: Optional[list[Chain]] = None,
    upcoming: bool = False,
    leaflets: bool = False,
    near: Optional[str] = None,
    rows: int = 5,
    offset: int = 0,
) -> dict:
    """What is on sale. Without ``upcoming``: the current promotions of
    BILLA and SPAR, and HOFER's grouped by the day they started. With
    ``upcoming``: HOFER's promotions of the coming days with prices (the only
    chain that publishes them early). dm runs no promotions.

    HOFER entries carry ``date`` and ``themes``. For promotions of one kind
    ("Kaffee in Aktion") use search_products with on_sale instead (BILLA and
    SPAR; HOFER's are only here).

    Args:
        upcoming: Promotions that have not started yet instead of current ones.
        leaflets: Return links to the BILLA and SPAR leaflets of the
            province of ``near`` instead of products.
        near: Postcode or town, for the leaflets' province.
        rows: Products per chain (per day at HOFER), at most 20. Default 5.
        offset: Paging offset. Default 0.
    """
    rows = _cap(rows, "rows")
    names = _chains(chains)
    today = date.today().isoformat()
    if leaflets:
        plz = places.locate(near)[2] if (near or places.home()) else None
        out = {}
        if "billa" in names and not upcoming:
            out["billa"] = await _guarded("billa", billa.leaflets(plz))
        if "spar" in names:
            province = {"wien": "Wien", "niederoesterreich": "Niederösterreich",
                        "oberoesterreich": "Oberösterreich", "salzburg": "Salzburg", "tirol": "Tirol",
                        "vorarlberg": "Vorarlberg", "burgenland": "Burgenland", "steiermark": "Steiermark",
                        "kaernten": "Kärnten"}[billa.region(plz)] if plz else None
            out["spar"] = await _guarded("spar", spar.leaflets(province, upcoming))
        return out

    async def hofer_weeks():
        weeks = [w for w in await hofer.promotion_weeks() if (w["date"] > today) == upcoming]
        found = await hofer.promotions([w["key"] for w in weeks], rows=rows, offset=offset)
        # every hit of a day starts on that day, so available_from would only repeat it
        return [{"date": w["date"], "themes": w["themes"], "total": total,
                 **_paging(total, offset, len(hits), rows),
                 "hits": [{k: v for k, v in h.items() if k != "available_from"} for h in hits]}
                for w, (total, hits) in zip(weeks, found)]

    async def on_sale(chain):
        total, hits = await MODULES[chain].search(None, on_sale=True, offset=offset, size=rows)
        return {"total": total, **_paging(total, offset, len(hits), rows), "hits": hits}

    jobs = {}
    if "hofer" in names:
        jobs["hofer"] = hofer_weeks()
    for chain in ("billa", "spar"):
        if chain in names and not upcoming:
            jobs[chain] = on_sale(chain)
    answers = await asyncio.gather(*(_guarded(c, j) for c, j in jobs.items()))
    out = dict(zip(jobs, answers))
    # said only when asked for by name; otherwise these chains just don't appear
    if chains and "dm" in chains:
        out["dm"] = {"note": "dm runs no promotions"}
    if upcoming and chains:
        for chain in ("billa", "spar"):
            if chain in chains:
                out[chain] = {"note": f"{LABEL[chain]} publishes promotions only when they start"
                                      + ("; leaflets=true lists announced leaflets" if chain == "spar" else "")}
    return out


def main(argv: Optional[list[str]] = None) -> None:
    """Serve over streamable HTTP, or over stdio with ``--stdio``. The
    ``rabatt-mcp`` command and ``python main.py`` both end up here."""
    parser = argparse.ArgumentParser(description="RabATt MCP server")
    parser.add_argument("--stdio", action="store_true",
                        help="speak MCP over stdin/stdout instead of serving HTTP")
    if parser.parse_args(argv).stdio:
        # stdout carries the protocol; the log already goes to stderr
        mcp.run("stdio")
    else:
        url = f"http://{HOST}:{PORT}{MCP_PATH}"
        logger.info("Starting rabatt-mcp server on %s", url)
        mcp.run("streamable-http", host=HOST, port=PORT, streamable_http_path=MCP_PATH)
