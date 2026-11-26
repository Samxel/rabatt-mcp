"""Where a postcode or town is, from the table shipped in rabatt/data/places.json
(built from the chains' own store lists), and distances between points."""

import json
import math
import os
from pathlib import Path
from typing import Optional

from mcp.server.mcpserver.exceptions import ToolError

from rabatt.categories import fold

# postcode -> [lat, lng, town]
PLACES: dict[str, list] = json.loads(
    (Path(__file__).parent / "data" / "places.json").read_text(encoding="utf-8"))

# Lets a user set their home once (a postcode or town) instead of naming it in every chat.
HOME_ENV = "RABATT_NEAR"


def home() -> Optional[str]:
    return os.environ.get(HOME_ENV) or None


def locate(near: Optional[str]) -> tuple[float, float, str, str]:
    """`near` (a postcode or town, else the RABATT_NEAR default) ->
    (lat, lng, postcode, town)."""
    near = (near or home() or "").strip()
    if not near:
        raise ToolError("Say where: pass near as an Austrian postcode or town.")
    if near in PLACES:
        lat, lng, town = PLACES[near]
        return lat, lng, near, town
    wanted = fold(near)
    # A town has several postcodes. Its centre is the lowest one ending in 0
    # (Wien 1010, Graz 8010, Salzburg 5020), not simply the lowest (5015 is a mall).
    exact = [plz for plz in sorted(PLACES) if fold(PLACES[plz][2]) == wanted]
    if exact:
        plz = next((p for p in exact if p.endswith("0")), exact[0])
        lat, lng, town = PLACES[plz]
        return lat, lng, plz, town
    for plz in sorted(PLACES):
        lat, lng, town = PLACES[plz]
        if wanted in fold(town):
            return lat, lng, plz, town
    raise ToolError(f"'{near}' is not a known Austrian postcode or town; try the postcode.")


def in_austria(lat, lng) -> bool:
    """A store list's coordinates are plausible: SPAR has stores at 0,0."""
    return isinstance(lat, (int, float)) and isinstance(lng, (int, float)) and 46.3 < lat < 49.1 and 9.4 < lng < 17.2


def km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(6371 * 2 * math.asin(math.sqrt(a)), 1)
