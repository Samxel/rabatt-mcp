# The chains' APIs

Every call the server makes is a plain `GET` without a login, token or cookie.
Each section lists what the server uses, the quirks behind its code, and what
the chain does **not** offer (checked against its app or web shop code).

## BILLA

The open API behind `shop.billa.at`. The BILLA app's own API
(`billa-at.appsolution.riag-digital.com`) wants a login built into the app, and
its product pages are web views of the shop anyway.

Base: `https://shop.billa.at/api/product-discovery`

| What | Request |
|---|---|
| Search | `GET /products/search/{query}?page=0&pageSize=30` |
| All products | `GET /products?page=0&pageSize=30` |
| Category | `GET /categories/{slug}/products?page=0&pageSize=30` |
| Product | `GET /products/{sku}` (e.g. `00-746506`) |
| Stock in a store | `GET /stock-prediction?sku={sku}&storeId={storeId}` → `ENOUGH_STOCK`, `LOW_STOCK`, `OUT_OF_STOCK` |
| Stores | `GET https://shop.billa.at/api/stores` (all ~1,250, with position and hours) |

Filters are the facet key as a query parameter, the value its `term`:

| Filter | Format |
|---|---|
| Sale | `inPromotion=true` |
| Diet | `personalPreference=Rein pflanzlich` \| `Vegetarisch` \| `Glutenfrei` \| `Laktosefrei` |
| Price | `price=range:{min}:{max}` in **cents** |
| Sort | `sortBy=price&sortOrder=asc` |

- Unknown parameters are ignored **silently** and return everything; a known
  key with a bad value (`price=50-100`) returns nothing.
- `pageSize` above 500 is a 400. `/categories/tree` only has the 19 top
  categories; every product carries its full path in `parentCategories`, which
  is where `scripts/update_data.py` collects the tree from.
- Prices are cents. `price.regular.perStandardizedQuantity` is the price of
  `basePriceFactor` × `baseUnitShort` (e.g. 130 per 500 ml). On sale,
  `price.crossed` is the old price.
- `stock-prediction` takes one sku and one store a call.
- No organic filter, no promotions before they start.

**Leaflets** are Publitas documents with a predictable slug:
`https://view.publitas.com/billa-at/billa_fb_kw{week}_{year}_{region}` and
`billa-plus/billa_plus_fb_kw{week}_{year}_{region}`, region one of `wien`,
`niederoesterreich`, `oberoesterreich`, `salzburg`, `tirol`, `vorarlberg`,
`burgenland`, `steiermark`, `kaernten`. A leaflet runs Thursday to Wednesday
under the ISO week it starts in; `…/data.json` has its title and page count.
They are page images only, and the next week's is not online before it starts.

## SPAR

The SPAR app's API; `interspar.at` turns away anything that is not a browser.

Base: `https://api-scp.spar-ics.com/mobile/b2c/apps/spar/v1/spar-app-at/v9/public`

| What | Request |
|---|---|
| Search | `GET /productworld/productsearch/{page}?query=milch&smartSearch=false` (page from 1, 32 hits a page) |
| Category | `GET /productworld/category/{categoryId}/{page}` → `{categories, products}` |
| Product | `GET /productworld/details/{id}` |
| Stock | `GET /productworld/availabilities/{id}` → per store `AVAILABLE` or `NOINFO` |
| Stores | `GET /shops` → `{shop: [...]}` (~1,640) |
| Leaflets | `GET /catalog` → per province and store type, with `validFrom` / `validTo` |

- Filters: `filter={facet}:{value}`, repeatable: `organic`, `vegan`,
  `vegetarian`, `withoutGluten`, `withoutLactose`, `fairtrade`, `inAngebot`,
  `isPreisGesenkt`, `immerBillig`, `customerNew` (`:true`), `brand:{name}`.
  An empty `query` with `filter=inAngebot:true` lists every promotion.
- The `calculatedPrice` filter does not filter: it strips every price from the
  answer. There is **no sort** (none in the app either).
- Prices are `{integer, fraction}`. Some hits come without a price.
- `/productworld` only has the top level; each category lists its children.
- After a burst of calls SPAR answers 429 with a `Retry-After` of minutes.
- `/shops` also lists SPAR's restaurants, and some entries sit at coordinates 0,0.
- `/catalog` mixes the weekly leaflets with magazines and folders that run for
  months or years. Its timestamps are UTC (a day starts at 22:00 or 23:00 the
  evening before).
- The `sp-*` headers the app sends are not required.

## HOFER

The ALDI SÜD commerce API the HOFER app uses.

Base: `https://asl.api.hofer.at/commerce`

| What | Request |
|---|---|
| Search | `GET /v3/product-search?q=milch&limit=12&offset=0&serviceType=walk-in` |
| Category | `GET /v3/product-search?categoryKey={key}&limit=12…` |
| Category tree | `GET /v2/product-category-tree` (complete, two levels) |
| Product | `GET /v2/products/{sku}` (18 digits, zero-padded) |
| Promotion calendar | `GET /v2/promotion-tree` → one entry per start date with its themes |
| A promotion's products | `GET /v3/product-search?promotionKey=2026-12-03&limit=12…` |
| Stock | `GET /v2/service-point-product-availability?productSku={sku}&fullTextSearch={place}` |
| Stores | `GET /v2/service-points?serviceType=walk-in&fullTextSearch={place}` |

- `limit` must be one of 12, 16, 24, 30, 32, 48, 60, anything else is a 400.
- Sort: `sort=price_asc`, `price_desc`, `name_asc`, `name_desc`, `relevance`.
- Facets: `brandName`, `countryOrigin`, `categoryTree`, `theme`. **No diet or
  price filter.**
- `onSaleDate` as a parameter is ignored; promotions go by `promotionKey`.
  The calendar reaches about a week ahead, and those products already carry
  their price.
- Stock data exists for promotion items only (`stockInformationAvailable` on
  the product); anything else answers 422.
- The category tree with a `serviceType` also wants a `servicePoint`; without
  either it is the national one. Stores are found by text only.

## dm

Base hosts: `product-search.services.dmtech.com`, `products.dm.de`,
`store-data-service.services.dmtech.com`, `content.services.dmtech.com`.

| What | Request |
|---|---|
| Search | `GET https://product-search.services.dmtech.com/at/search/crawl?query=…&pageSize=30&currentPage=0` |
| Category | same, with `allCategories.id={code}` |
| Category tree | `GET https://content.services.dmtech.com/rootpage-dm-shop-de-at?view=navigation&mrclx=false` |
| Product | `GET https://products.dm.de/product/products/detail/at/dan/{dan}` |
| Stock in a store | `GET https://products.dm.de/availability/api/v2/detail/AT/{dan}?pickupStoreId={storeId}` |
| Stores | `GET https://store-data-service.services.dmtech.com/stores/bbox/{n},{w},{s},{e}?countryCodes=AT` |

- Every client that is not a real browser is redirected from `/search` (and the
  app's `/search/static`) to `/search/crawl`, whatever its headers; that path
  lets about two searches through in a row and then answers 429 for a few
  seconds. The other hosts have no such limit.
- Filters: the diets as `popularFacet=Vegan` and `productFeatures=vegetarisch`,
  `bio`, `glutenfrei` or `laktosefrei`; `brandName={name}`; `allCategories.id`. `price.value` exists but no value format is accepted;
  there is no promotion facet (`Angebot`, `Reduziert` give nothing).
- Sort: `sort=price_asc`, `price_desc`, `new`.
- The navigation links categories as
  `dmLink://searchresult/filters=allCategories.id:010000`; nodes that add a
  further filter to an id are views, not categories.
- Stores have two ids: `storeId` (`A1BK`) and `storeNumber` (`860`). Stock
  wants `storeId`; the store number gives a 400.
- Stock rows read like `Verfügbar (21 Stück) in Ihrem dm Markt`.
- Detail answers are gzip.
