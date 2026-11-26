"""Raw API records in the shapes the chains send, cut down to what the
parsers read."""


def billa_product(sku="00-746506", name="Clever Haltbar-Vollmilch 3.5%", cents=94, unit_cents=94,
                  factor="1", base="Liter", crossed=None, promo=False):
    return {"sku": sku, "name": name, "brand": {"name": "CLEVER"}, "amount": "1",
            "volumeLabelShort": "liter", "inPromotion": promo, "slug": "clever-milch-" + sku,
            "parentCategories": [[{"name": "Kühlwaren", "slug": "kuehlwaren-15416"},
                                  {"name": "Milch", "slug": "milch-15446"}]],
            "price": {"baseUnitShort": base, "basePriceFactor": factor, "crossed": crossed,
                      "regular": {"value": cents, "perStandardizedQuantity": unit_cents}}}


def billa_search(*products, total=None):
    return {"total": len(products) if total is None else total, "results": list(products)}


def spar_item(pid="2020000711179", name="Kärntner Vollmilch", cents=142, savings=0, angebot=False,
              unit_cents=142, unit="L", qty=1):
    def money(c):
        return {"isNegative": False, "integer": c // 100, "fraction": c % 100}
    return {"id": pid, "name1": "SPAR", "name2": name, "name3": "1 L",
            "price": {"calculatedPrice": money(cents), "comparisonPrice_price": money(unit_cents),
                      "comparisonPrice_unit": unit, "comparisonPrice_quantity": qty,
                      "savings": money(savings), "inAngebot": angebot}}


def spar_search(*items, total=None):
    return {"totalHits": len(items) if total is None else total, "pageCount": 1, "items": list(items)}


def hofer_item(sku="000000000000778937", name="Bergbauern Haltbar-Milch", cents=142,
               comparison="€ 1,42/1 l", was=None, on_sale_date="2026-11-13"):
    return {"sku": sku, "name": name, "brandName": "SALZBURG MILCH", "sellingSize": "1 l per Packung",
            "onSaleDate": on_sale_date,
            "price": {"amount": cents, "comparisonDisplay": comparison, "wasPriceDisplay": was}}


def hofer_search(*items, total=None):
    return {"meta": {"pagination": {"totalCount": len(items) if total is None else total}},
            "data": list(items)}


def dm_product(dan=1011240, title="Zahnpasta Kinder, 50 ml", price="3,45 €",
               info="50 ml (6,90 € je 100 ml)"):
    return {"dan": dan, "gtin": 8718951271234, "brandName": "elmex", "title": title,
            "tileData": {"price": {"price": {"current": {"value": price}}, "tileInfos": [info]}}}


def dm_search(*products, count=None):
    return {"count": len(products) if count is None else count, "products": list(products)}
