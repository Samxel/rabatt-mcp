"""Prices and unit prices, brought to one shape across the chains: euros as
floats and every unit price per 1 kg, 1 l or 1 piece."""

import re
from typing import Optional

# unit as the chains write it -> (base unit, how many base units one of it is)
_UNITS = {
    "kg": ("kg", 1), "kilogramm": ("kg", 1), "g": ("kg", 0.001), "gramm": ("kg", 0.001),
    "l": ("l", 1), "liter": ("l", 1), "ml": ("l", 0.001), "milliliter": ("l", 0.001),
    "cl": ("l", 0.01),
    "stk": ("stk", 1), "stück": ("stk", 1), "st": ("stk", 1), "piece": ("stk", 1),
    "wg": ("stk", 1), "wl": ("stk", 1), "bl": ("stk", 1), "pa": ("stk", 1),
}


def euros(text) -> Optional[float]:
    """"€ 1,42", "3,45 €" or "1.42" -> 1.42."""
    if isinstance(text, (int, float)):
        return float(text)
    if not isinstance(text, str):
        return None
    match = re.search(r"\d+(?:[.,]\d+)?", text.replace("\xa0", " "))
    return float(match[0].replace(",", ".")) if match else None


def per_base(price: Optional[float], quantity, unit: Optional[str]) -> tuple[Optional[float], Optional[str]]:
    """`price` for `quantity` `unit` -> price per 1 base unit, e.g.
    (6.90, 100, "ml") -> (69.0, "l")."""
    if price is None or not unit:
        return None, None
    base = _UNITS.get(unit.strip().lower().rstrip("."))
    try:
        quantity = float(str(quantity).replace(",", ".")) if quantity not in (None, "") else 1.0
    except ValueError:
        return None, None
    if not base or quantity <= 0:
        return None, None
    value = price / (quantity * base[1])
    # a cotton pad costs 0.0166 a piece; two decimals would make that 0.02
    return round(value, 2 if value >= 0.1 else 4), base[0]


# "6,90 € je 100 ml", "€ 1,88/1 kg", "2,76 €/L"
_UNIT_PRICE = re.compile(r"(\d+(?:[.,]\d+)?)\s*€?\s*(?:je|/|pro)\s*(\d+(?:[.,]\d+)?)?\s*([a-zA-Zä]+)")


def parse_unit_price(text: Optional[str]) -> tuple[Optional[float], Optional[str]]:
    """A unit price as a chain prints it -> (price per base unit, base unit)."""
    if not text:
        return None, None
    match = _UNIT_PRICE.search(text.replace("\xa0", " ").replace("€ ", "€"))
    if not match:
        return None, None
    return per_base(euros(match[1]), match[2] or 1, match[3])
