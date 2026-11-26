"""Prices and unit prices come out per 1 kg, 1 l or 1 piece whatever the chain wrote."""

import pytest

from rabatt.units import euros, parse_unit_price, per_base


@pytest.mark.parametrize("text, value", [
    ("€\xa01,42", 1.42), ("3,45 €", 3.45), ("1.42", 1.42), (2, 2.0), (None, None), ("gratis", None),
])
def test_euros(text, value):
    assert euros(text) == value


@pytest.mark.parametrize("price, qty, unit, expected", [
    (6.90, 100, "ml", (69.0, "l")),
    (1.30, "500", "ml", (2.6, "l")),
    (0.94, "1", "Liter", (0.94, "l")),
    (1.88, 1, "kg", (1.88, "kg")),
    (0.50, 100, "g", (5.0, "kg")),
    (2.00, 4, "Stk", (0.5, "stk")),
    (1.00, 1, "parsec", (None, None)),
    (None, 1, "kg", (None, None)),
])
def test_per_base(price, qty, unit, expected):
    assert per_base(price, qty, unit) == expected


@pytest.mark.parametrize("text, expected", [
    ("50 ml (6,90 € je 100 ml)", (69.0, "l")),
    ("€\xa01,88/1 kg", (1.88, "kg")),
    ("€ 2,75/1 l", (2.75, "l")),
    ("per Packung", (None, None)),
    (None, (None, None)),
])
def test_parse_unit_price(text, expected):
    assert parse_unit_price(text) == expected
