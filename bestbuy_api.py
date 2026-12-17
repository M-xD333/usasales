"""Best Buy Products API catalog adapter (official, free developer key).

No key -> no request. The key is sent only as a query parameter and never
appears in logs or errors. Only Best Buy's own fields are used: salePrice is
the current price, regularPrice is Best Buy's own "was" price. Items with a
hidden price (MAP / in-checkout rebate), not purchasable online, not new, or
without a strict /site/<slug>/<sku>.p product URL are skipped, never guessed.
"""
import os
import time

import requests

import direct_stores
import store_links

API = "https://api.bestbuy.com/v1/products"
KEY_ENV = "BESTBUY_API_KEY"
SCHEME = "bestbuy-api://"
BASE = "https://www.bestbuy.com/"
PAGE_SIZE = 100
FIELDS = ("sku,name,salePrice,regularPrice,onSale,url,image,upc,modelNumber,manufacturer,"
          "onlineAvailability,condition,priceRestriction,freeShipping")


def api_key(env=None):
    env = os.environ if env is None else env
    return (env.get(KEY_ENV) or "").strip()


def query_url(terms):
    """Keyword search limited to items on sale, sorted by the largest saving first."""
    words = [w for w in str(terms).lower().split() if w.isalnum()]
    if not words:
        raise ValueError("empty Best Buy query")
    return API + "(" + "&".join("search=" + w for w in words) + "&onSale=true)"


def terms_of(source_url):
    if not source_url.startswith(SCHEME):
        raise ValueError("not a Best Buy API source")
    return source_url[len(SCHEME):].replace("+", " ")


def _number(value):
    return float(value) if type(value) in (int, float) and value > 0 else None


def normalize(payload):
    """API JSON -> catalog entries in the same shape as direct_stores.entry."""
    if not isinstance(payload, dict) or not isinstance(payload.get("products"), list):
        raise ValueError("invalid Best Buy products response")
    entries, notes = [], []
    for item in payload["products"]:
        if not isinstance(item, dict):
            continue
        if item.get("priceRestriction"):
            notes.append("price_hidden_until_cart")
            continue
        if item.get("onlineAvailability") is not True:
            notes.append("not_available_online")
            continue
        if str(item.get("condition") or "").lower() != "new":
            notes.append("not_new")
            continue
        url = store_links.merchant_url(item.get("url"))
        if not url or not store_links.on_domain(url, ("bestbuy.com",)):
            notes.append("no_strict_product_url")
            continue
        price, regular = _number(item.get("salePrice")), _number(item.get("regularPrice"))
        if price is None:
            notes.append("no_price")
            continue
        upc = str(item.get("upc") or "")
        meta = {"brand": str(item.get("manufacturer") or ""), "mpn": str(item.get("modelNumber") or ""),
                "gtins": [upc] if upc.isdigit() and len(upc) in (12, 13, 14) else [],
                "currency": "USD", "market": "US", "condition": "New", "in_stock": True,
                "shipping": 0 if item.get("freeShipping") is True else None, "seller": "Best Buy"}
        e = direct_stores.entry(item.get("name"), url, price, regular, base=BASE, image=item.get("image"), meta=meta)
        if e:
            e["item_id"] = "bestbuy:" + str(item.get("sku", ""))
            entries.append(e)
    return {"entries": entries, "notes": notes}


def fetch(terms, key=None, session=requests):
    key = api_key() if key is None else key
    if not key:
        return {"enabled": False, "entries": [], "notes": [KEY_ENV + " missing; no request"], "status": None}
    params = {"apiKey": key, "format": "json", "pageSize": PAGE_SIZE, "sort": "percentSavings.dsc", "show": FIELDS}
    try:
        r = session.get(query_url(terms), params=params, timeout=(4, 10), allow_redirects=False,
                        headers={"Accept": "application/json", "User-Agent": "usasales-bestbuy/1.0"})
    except requests.RequestException as ex:
        # The exception text can contain the request URL with the key: report only the type.
        return {"enabled": True, "entries": [], "notes": ["request failed: " + type(ex).__name__], "status": None}
    if r.status_code != 200:
        return {"enabled": True, "entries": [], "notes": ["HTTP " + str(r.status_code)], "status": r.status_code}
    try:
        return dict(normalize(r.json()), enabled=True, status=200)
    except ValueError:
        return {"enabled": True, "entries": [], "notes": ["invalid JSON response"], "status": 200}


def fetch_source(source, result, session=requests):
    """Fill a sources.FetchResult; errors never include the key or the request URL."""
    t0 = time.monotonic()
    out = fetch(terms_of(source.url), session=session)
    result.status = out.get("status")
    result.entries = out["entries"]
    if out.get("enabled") and out.get("status") != 200:
        result.error = "Best Buy API: " + "; ".join(out["notes"])
    result.seconds = time.monotonic() - t0
    return result
