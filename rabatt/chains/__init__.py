"""One module per chain, each turning its API into the same hit and product
shapes: billa, spar, hofer, dm."""

from typing import Literal, Optional

Chain = Literal["billa", "spar", "hofer", "dm"]
CHAINS: tuple[str, ...] = ("billa", "spar", "hofer", "dm")
LABEL = {"billa": "BILLA", "spar": "SPAR", "hofer": "HOFER", "dm": "dm"}

Diet = Literal["vegan", "vegetarian", "organic", "gluten_free", "lactose_free"]


def hit(*, id, name, brand=None, size=None, price=None, unit_price=None, unit=None,
        was_price=None, on_sale=False, **extra) -> dict:
    """A search hit in the shape every chain returns. Flags only appear when
    set and a sale price only with its sale, so hits stay short."""
    out = {"id": id, "name": name, "brand": brand, "size": size, "price": price,
           "unit_price": unit_price, "unit": unit}
    if on_sale or (was_price and price and was_price > price):
        out["on_sale"] = True
        if was_price and price and was_price > price:
            out["was_price"] = was_price
    out.update(extra)
    return out


def page_window(offset: int, rows: int) -> tuple[int, int, int]:
    """(page, page_size, skip) for an API that pages by page number and takes
    any page size. An offset that is not a multiple of `rows` reads from the
    start and skips."""
    if offset % rows == 0:
        return offset // rows, rows, 0
    return 0, offset + rows, offset


def matches_price(h: dict, max_price: Optional[float]) -> bool:
    return max_price is None or (h.get("price") is not None and h["price"] <= max_price)


def by_unit_price(hits: list[dict]) -> list[dict]:
    """Cheapest per kg / l / piece first; hits without a unit price last."""
    return sorted(hits, key=lambda h: (h.get("unit_price") is None, h.get("unit_price") or 0))
