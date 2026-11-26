"""Refresh rabatt/data: every chain's category tree (categories.json) and the
postcode table find_stores and check_availability locate with (places.json).

    python scripts/update_data.py              # everything
    python scripts/update_data.py spar places  # only these parts

Takes a few minutes: BILLA's tree is only complete in its products, so all of
them are read, and dm's search is paced."""

import asyncio
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rabatt import http  # noqa: E402
from rabatt.chains import billa, dm, hofer, spar  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "rabatt" / "data"
# SPAR locks a client out for minutes after a burst of category calls
SPAR_GAP = 2.0


async def billa_tree() -> list[list[str]]:
    """/categories/tree only has the top level; every product names its full
    path with slugs, so the tree is collected from all of them."""
    paths: dict[str, str] = {}
    page, size = 0, 500
    while True:
        data = await http.get_json("BILLA", f"{billa.SHOP}/products", params={"page": page, "pageSize": size})
        for product in data.get("results") or []:
            for trail in product.get("parentCategories") or []:
                names = []
                for node in trail:
                    names.append(node["name"])
                    paths.setdefault(node["slug"], " / ".join(names))
        page += 1
        print(f"  BILLA page {page}: {len(paths)} categories", file=sys.stderr)
        if page * size >= (data.get("total") or 0):
            break
    return sorted([[code, path] for code, path in paths.items()], key=lambda r: r[1])


async def patient(url: str):
    """A SPAR call spaced out, sitting out any lockout (Retry-After runs to minutes)."""
    while True:
        await asyncio.sleep(SPAR_GAP)
        try:
            return await http.get_json("SPAR", url, headers=spar.HEADERS, ok=(404, 500))
        except http.UpstreamError as exc:
            if exc.status != 429:
                raise
            print(f"  SPAR locked out, waiting {exc.retry_after}s", file=sys.stderr)
            await asyncio.sleep((exc.retry_after or 60) + 1)


async def spar_tree() -> list[list[str]]:
    """/productworld only has the top level; each category lists its children."""
    rows: list[list[str]] = []

    async def walk(node: dict, trail: list[str]):
        for child in node.get("childCategories") or []:
            path = trail + [child["title"]]
            rows.append([child["categoryId"], " / ".join(path)])
            if len(rows) % 25 == 0:
                print(f"  SPAR: {len(rows)} categories", file=sys.stderr)
            data = await patient(f"{spar.BASE}/productworld/category/{child['categoryId']}/1")
            await walk((data or {}).get("categories") or {}, path)

    root = await patient(f"{spar.BASE}/productworld")
    # "vorbestellservice" is the Interspar pre-order counter, not a product range
    root["categories"]["childCategories"] = [c for c in root["categories"]["childCategories"]
                                             if c["categoryId"] != "vorbestellservice"]
    await walk(root["categories"], [])
    return rows


async def hofer_tree() -> list[list[str]]:
    # a serviceType here also wants a servicePoint; without either it is the national tree
    data = await http.get_json("HOFER", f"{hofer.BASE}/v2/product-category-tree")
    rows: list[list[str]] = []

    def walk(nodes, trail):
        for node in nodes or []:
            path = trail + [node["name"]]
            rows.append([node["key"], " / ".join(path)])
            walk(node.get("children"), path)
    walk(data["data"], [])
    return rows


async def dm_tree() -> list[list[str]]:
    """The app's navigation links categories as allCategories.id:<code>. Nodes
    that add a further filter to an id (a "waterproof mascara" under mascara)
    are views, not categories, and are left out."""
    data = await http.get_json("dm", dm.NAVIGATION)
    rows: dict[str, str] = {}

    def walk(node, trail):
        for child in node.get("children") or []:
            path = trail + [child["title"].strip()]
            match = re.fullmatch(r"dmLink://searchresult/filters=allCategories\.id:(\d+)", child.get("link") or "")
            if match and not child.get("hidden"):
                rows.setdefault(match[1], " / ".join(path))
            walk(child, path)
    walk(data["navigation"], [])
    return sorted([[code, path] for code, path in rows.items()])


async def places() -> dict[str, list]:
    """Postcode -> mean position of the BILLA and SPAR stores there, plus the
    town most of them name (a district like "Graz-Eggenberg" loses to "Graz")."""
    points: dict[str, list] = defaultdict(list)
    towns: dict[str, Counter] = defaultdict(Counter)
    for store in [*await billa.all_stores(), *await spar.all_stores()]:
        points[store["zip"]].append((store["lat"], store["lng"]))
        towns[store["zip"]][store["city"]] += 1
    # the median, so one mislocated store cannot drag a postcode across the country
    return {plz: [round(median(p[0] for p in pts), 4), round(median(p[1] for p in pts), 4),
                  towns[plz].most_common(1)[0][0]]
            for plz, pts in sorted(points.items()) if re.fullmatch(r"\d{4}", plz)}


BUILDERS = {"billa": billa_tree, "spar": spar_tree, "hofer": hofer_tree, "dm": dm_tree}


def _write(name: str, value) -> None:
    (DATA / name).write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


async def main(only: list[str]):
    """Each chain's tree is saved as soon as it is built, so a failure late in
    the run keeps the others; `only` rebuilds just the named parts."""
    path = DATA / "categories.json"
    trees = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for chain, build in BUILDERS.items():
        if only and chain not in only:
            continue
        print(f"{chain} ...", file=sys.stderr)
        trees[chain] = await build()
        print(f"  {len(trees[chain])} categories", file=sys.stderr)
        _write("categories.json", {c: trees[c] for c in BUILDERS if c in trees})
    if not only or "places" in only:
        table = await places()
        _write("places.json", table)
        print(f"places: {len(table)} postcodes", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
