"""The chains' category trees, shipped in rabatt/data/categories.json and
refreshed with scripts/update_data.py."""

import json
import unicodedata
from pathlib import Path
from typing import Optional


def fold(s: str) -> str:
    """Lowercase and strip diacritics, so "Gemüse" and "GEMUSE" match."""
    return unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()


def _norm(s: str) -> str:
    return "".join(fold(s).split())


# chain -> [[code, "Top / Sub / Leaf"], ...]
TREES: dict[str, list[list[str]]] = json.loads(
    (Path(__file__).parent / "data" / "categories.json").read_text(encoding="utf-8"))

PATH: dict[str, dict[str, str]] = {chain: dict(rows) for chain, rows in TREES.items()}


def search(query: Optional[str], chain: Optional[str] = None) -> dict[str, list[dict]]:
    """Per chain, the categories whose own name contains `query` (all without
    one). Matching the leaf rather than the whole path keeps "kaffee" from
    listing every tea under "Kaffee, Tee & Co."; a query that names no leaf
    falls back to the path."""
    q = _norm(query) if query else None

    def hits(part):
        return {c: [{"code": code, "path": path} for code, path in rows
                    if not q or q in _norm(part(path))]
                for c, rows in TREES.items() if not chain or c == chain}
    found = hits(lambda path: path.rsplit(" / ", 1)[-1])
    if q and not any(found.values()):
        found = hits(lambda path: path)
    return {c: rows for c, rows in found.items() if rows}


def name(chain: str, code: str) -> Optional[str]:
    return PATH.get(chain, {}).get(code)
