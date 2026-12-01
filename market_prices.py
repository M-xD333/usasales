"""Conservative cross-store comparisons using fresh, attributable product offers."""
import math
import re
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import store_links

TTL = 900
FIRST_PARTY = ("corsair.com", "samsung.com", "crucial.com", "asus.com", "msi.com",
               "store.google.com", "dell.com", "lenovo.com", "hp.com", "kingston.com",
               "westerndigital.com", "sandisk.com", "logitech.com", "razer.com", "elgato.com",
               "steelseries.com", "hyperx.com", "shure.com", "audio-technica.com")
RETAIL_SELLERS = {"amazon.com": {"amazon.com", "amazon"},
                  "newegg.com": {"newegg", "newegg.com"},
                  "bestbuy.com": {"best buy", "bestbuy.com"},
                  "walmart.com": {"walmart", "walmart.com"},
                  "bhphotovideo.com": {"b&h", "b&h photo", "b&h photo video"}}
CONDITIONAL = re.compile(
    r"trade[ -]?in|bill credits?|/(?:mo|month)\b|per month|activation|new line|port[ -]?in|"
    r"with .{0,30}plan|members? only|membership|prime members?|cashback|rebate|"
    r"gift card|open[ -]?box|refurbished|renewed|\bused\b|bundle", re.I)


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def canonical_url(url):
    url = store_links.merchant_url(url)
    if not url:
        return None
    p = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in
             {"tag", "ref", "ref_", "affid", "affiliate", "clickid", "irgwc", "cm_sp", "cm_mmc", "queryid", "position"}]
    return urlunsplit((p.scheme, p.netloc.lower(), p.path.rstrip("/"), urlencode(sorted(query)), ""))


def shop(url):
    host = (urlsplit(url or "").hostname or "").lower()
    for domain in FIRST_PARTY + tuple(RETAIL_SELLERS) + store_links.MERCHANTS:
        if host == domain or host.endswith("." + domain):
            # ASUS shop domains and brand storefronts count as one seller.
            return domain
    return None


def normalize(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def valid_gtin(value):
    s = str(value or "")
    if not s.isdigit() or len(s) not in (8, 12, 13, 14) or set(s) == {"0"}:
        return None
    total = sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(reversed(s[:-1])))
    return s.zfill(14) if (10 - total % 10) % 10 == int(s[-1]) else None


def pixel_key(text):
    model = re.search(r"\bpixel\s+(\d+a?)(\s+pro)?(\s+xl|\s+fold)?\b", text, re.I)
    sizes = re.findall(r"\b(128|256|512)\s*gb\b|\b(1)\s*tb\b", text, re.I)
    capacities = {int(gb) if gb else 1024 for gb, tb in sizes}
    colors = [c for c in ("obsidian", "porcelain", "moonstone", "jade", "frost", "indigo",
                          "peony", "hazel", "rose quartz", "limoncello", "lemongrass", "snow", "chalk")
              if re.search(r"\b" + c + r"\b", text, re.I)]
    if not model or len(capacities) != 1 or len(colors) != 1:
        return None
    return "pixel:" + normalize(model.group()) + ":" + str(capacities.pop()) + ":" + normalize(colors[0]) + ":unlocked:us"


def mpn_key(meta):
    brand, mpn = normalize(meta.get("brand")), str(meta.get("mpn") or "").strip().lower()
    if brand and 2 <= len(mpn) <= 80 and re.fullmatch(r"[a-z0-9][a-z0-9 ._/-]*", mpn):
        return "mpn:" + brand + ":" + mpn
    return None


def condition_text(text):
    terms=r'(?:trade[ -]?in|activation|new line|port[ -]?in|subscriptions?|membership|rebate|cash ?back|gift[ -]?card)'
    text=re.sub(r'\b(?:no|without)\s+(?:a\s+)?'+terms+r'(?:\s+(?:is\s+)?(?:required|needed|necessary))?', '', text, flags=re.I)
    text=re.sub(r'\b'+terms+r'\s+(?:is\s+)?not\s+required\b', '', text, flags=re.I)
    return re.sub(r'\b(?:subscription|membership)-free\b','',text,flags=re.I)


def conditional_phone(text):
    text=condition_text(text)
    return bool(re.search(r'trade[ -]?in|bill credits?|/(?:mo|month)\b|per month|activation|new line|port[ -]?in|with .{0,30}plan', text, re.I))


def purchase_conditions(deal):
    """Eligibility is distinct from identity; a coupon never removes an MPN."""
    text = condition_text(deal.get("title", ""))
    if conditional_phone(text) or set(deal.get("flags", [])) - {"free_shipping"}:
        return {"eligible": False, "reason": "условия покупки не подтверждены"}
    if re.search(r"members? only|membership|cash ?back|rebate|gift[ -]?card|subscri(?:ptions?|be)|app[ -]only", text, re.I):
        return {"eligible": False, "reason": "условная цена"}
    if re.search(r'\bbundle\b', text, re.I) and not (
            deal.get('cat') == 'combo' and store_links.newegg_combo_id(newegg_aggregator_url(deal))):
        return {"eligible": False, "reason": "не подтверждена ссылка на комплект"}
    if deal.get("price_kind", "regular") in ("coupon", "code"):
        coupon = (deal.get("product_meta") or {}).get("coupon") or {}
        base = deal.get("price")
        if not (coupon.get("verified") is True and coupon.get("public") is True):
            return {"eligible": False, "reason": "купон ещё не подтверждён карточкой магазина"}
        final = coupon.get("final_price")
        if final is None and number(base) and number(coupon.get("amount")):
            final = round(base - coupon["amount"], 2)
        if not number(final) or final <= 0:
            return {"eligible": False, "reason": "не определена итоговая цена купона"}
        return {"eligible": True, "price": final}
    return {"eligible": True, "price": deal.get("price")}


def product_identity(deal):
    """No fuzzy title similarity. Pixel fallback requires the full retail variant."""
    meta = deal.get("product_meta") or {}
    text = deal.get("title", "")
    import product_weight as W
    if W.bundle(deal):
        return None  # Component identifiers do not identify a complete bundle.
    if deal.get("cat") == "pixel":
        # A phone with an unspecified carrier must not be compared with unlocked stock.
        if not re.search(r"\b(?:factory[ -]?)?unlocked\b", text, re.I):
            return None
        if re.search(r"\b(?:international|global version|japan|japanese|renewed|dual sim import)\b", text, re.I):
            return None
        full_variant = pixel_key(text)
        if full_variant:
            return full_variant
    for value in meta.get("gtins", []):
        gtin = valid_gtin(value)
        if gtin:
            return "gtin:" + gtin
    return mpn_key(meta)


identity = product_identity  # Compatibility with persisted data and adapters.


def identity_keys(deal):
    key = identity(deal)
    if not key:
        return set()
    meta = deal.get("product_meta") or {}
    keys = {key}
    keys.update("gtin:" + g for x in meta.get("gtins", []) if (g := valid_gtin(x)))
    if (mpn := mpn_key(meta)):
        keys.add(mpn)
    return keys


def quote(deal, observed_at):
    if deal.get("cat") == "combo":
        return None  # An individual component MPN never identifies the complete kit.
    meta = deal.get("product_meta") or {}
    url = canonical_url(deal.get("url"))
    key = identity(deal)
    domain = shop(url)
    price = deal.get("price")
    conditions = purchase_conditions(deal)
    if not conditions["eligible"]:
        return None
    price = conditions["price"]
    if (not key or not domain or deal.get("cond") != "New" or deal.get("price_origin") != "store" or not number(price)
            or price <= 0 or meta.get("currency") != "USD" or meta.get("in_stock") is not True
            or meta.get("market") != "US" or meta.get("condition") != "New"):
        return None
    # Marketplace pages need a verified first-party seller, not merely the platform's domain.
    if domain not in FIRST_PARTY and str(meta.get("seller") or "").strip().lower() not in RETAIL_SELLERS.get(domain, set()):
        return None
    shipping = meta.get("shipping")
    if shipping is not None and (not number(shipping) or shipping < 0):
        return None
    return {"key": key, "keys": sorted(identity_keys(deal)),
            "variant": pixel_key(deal["title"]) if deal.get("cat") == "pixel" else None,
            "url": url, "shop": domain, "price": price,
            "shipping": shipping, "observed_at": observed_at, "title": deal["title"],
            "gtins": [g for x in meta.get("gtins", []) if (g := valid_gtin(x))],
            "mpn": normalize(meta.get("mpn")), "brand": normalize(meta.get("brand"))}


def aggregator_store_url(deal):
    """Known primary merchant only; never attribute roundup secondary links."""
    if deal.get('price_origin')!='feed':return None
    allowed={'newegg.com','bestbuy.com'}
    primary=canonical_url(deal.get('url'))
    if shop(primary) in allowed:return primary
    declared={'newegg':'newegg.com','neweggcom':'newegg.com','bestbuy':'bestbuy.com','bestbuycom':'bestbuy.com'}.get(normalize(deal.get('store')))
    if declared not in allowed:return None
    return next((u for raw in deal.get('store_candidates',[]) if (u:=canonical_url(raw)) and shop(u)==declared),None)


def newegg_aggregator_url(deal):
    url=aggregator_store_url(deal)
    return url if shop(url)=='newegg.com' else None


def aggregator_conditions(deal):
    """Trusted feed prices stay attributed; this never creates verified store evidence."""
    strict = purchase_conditions(deal)
    if strict['eligible'] or deal.get('trust') not in ('curated', 'community'):
        return strict
    if not aggregator_store_url(deal) or deal.get('price_kind') not in ('coupon', 'code'):
        return strict
    parts = deal.get('price_components') or {}
    price = deal.get('price')
    if not number(price) or price <= 0 or parts.get('final_price') != price:
        return strict
    if deal['price_kind'] == 'code' and not re.fullmatch(r'[A-Z0-9]{4,20}', deal.get('code') or ''):
        return strict
    if deal['price_kind'] == 'coupon':
        base, amount = parts.get('base_price'), parts.get('coupon_amount')
        if not (number(base) and number(amount) and 0 < amount < base and abs(base - amount - price) < .01):
            return strict
    return purchase_conditions(dict(deal, price_kind='regular'))


def aggregator_candidate(deal, url):
    meta = deal.get('product_meta') or {}
    conditions = purchase_conditions(deal)
    if not identity(deal) or not conditions['eligible'] or deal.get('cond') != 'New':
        return None
    shipping = 0 if 'free_shipping' in deal.get('flags', []) else meta.get('shipping')
    if shipping is not None and (not number(shipping) or shipping < 0):
        return None
    return dict(key=identity(deal), keys=sorted(identity_keys(deal)), shop=shop(url),
                url=url, price=conditions['price'], shipping=shipping,
                gtins=[g for x in meta.get('gtins', []) if (g := valid_gtin(x))],
                mpn=normalize(meta.get('mpn')), brand=normalize(meta.get('brand')))


class MarketPrices:
    def __init__(self, state, now, verifier=None, max_requests=12, budget=60,
                 discoverer=None, max_search_requests=4):
        self.now, self.verifier = now, verifier
        self.remaining, self.deadline = max_requests, time.monotonic() + budget
        self.discoverer, self.search_remaining = discoverer, max_search_requests
        self.prepared = False
        self.searched_this_cycle = set()
        self.raw_verified = {}
        self.changed_urls = set()
        self.state = state.setdefault("market_prices", {"quotes": {}, "checked": {}})
        self.state["quotes"] = {u: q for u, q in self.state.get("quotes", {}).items()
                                if number(q.get("observed_at")) and 0 <= now - q["observed_at"] <= TTL}
        self.state["checked"] = {u: t for u, t in self.state.get("checked", {}).items()
                                 if number(t) and 0 <= now - t < 600}
        self.state["products"] = {u: p for u, p in self.state.get("products", {}).items()
                                  if number(p.get("seen_at")) and 0 <= now - p["seen_at"] < 30 * 86400}
        self.seeds = {}
        self.state["searched"] = {k: v for k, v in self.state.get("searched", {}).items()
                                  if 0 <= now - v.get("at", 0) < 86400}
        for url, product in self.state["products"].items():
            for key in product.get("keys", [product["key"]]):
                self.seeds.setdefault(key, []).append(url)

    def add(self, deal):
        keys = identity_keys(deal)
        for key in keys:
            seeds = self.seeds.setdefault(key, [])
            for url in [deal.get("url"), *deal.get("store_candidates", [])]:
                url = canonical_url(url)
                if url and url not in seeds:
                    seeds.append(url)
                if url:
                    self.state["products"][url] = {"key": identity(deal), "keys": sorted(keys), "seen_at": self.now}
        q = quote(deal, deal.get("fetched_ts", 0))
        if q and 0 <= self.now - q["observed_at"] <= TTL:
            old = self.state["quotes"].get(q["url"])
            if not old or q["observed_at"] >= old["observed_at"]:
                if old and abs(old['price'] - q['price']) > .01:
                    self.changed_urls.add(q['url'])
                self.state["quotes"][q["url"]] = q
        else:
            # An explicit new observation that is unavailable/conditional invalidates old evidence.
            url = canonical_url(deal.get("url"))
            old = self.state["quotes"].get(url, {})
            if deal.get("price_origin") == "store" and url and deal.get("fetched_ts", 0) >= old.get("observed_at", 0):
                self.state["quotes"].pop(url, None)
        self.prune()

    def prune(self):
        for field, limit in (("quotes", 1000), ("checked", 500), ("products", 2000), ("searched", 1000)):
            values = self.state[field]
            if len(values) > limit:
                def stamp(item):
                    return item[1]["observed_at"] if field == "quotes" else item[1]["seen_at"] if field == "products" else item[1]["at"] if field == "searched" else item[1]
                self.state[field] = dict(sorted(values.items(), key=stamp)[-limit:])

    def verify(self, url, force_refresh=False):
        url = canonical_url(url)
        if not url:
            return None
        cached = self.state["quotes"].get(url)
        if cached and not force_refresh and self.now - cached["observed_at"] <= TTL:
            return cached
        # Changed prices bypass old failures, but each URL gets at most one actual request per cycle.
        if (url in self.raw_verified or (url in self.state["checked"] and not force_refresh)
                or not self.verifier or self.remaining <= 0 or time.monotonic() >= self.deadline):
            return cached if url in self.raw_verified else None
            return None
        self.remaining -= 1
        self.state["checked"][url] = self.now
        try:
            deal = self.verifier(url)
        except Exception:
            deal = None
        self.raw_verified[url] = deal
        # Remove stale evidence even when the recheck returned 403 or unknown stock.
        self.state["quotes"].pop(url, None)
        q = quote(deal, self.now) if deal else None
        if q and q["url"] == url:
            self.state["quotes"][url] = q
        self.prune()
        return q

    def verify_offer(self, deal, force_refresh=False):
        urls = [deal.get("url"), *deal.get("store_candidates", [])]
        for raw in urls:
            url = canonical_url(raw)
            if not url:
                continue
            cached = self.state["quotes"].get(url)
            changed = url in self.changed_urls or (cached and deal.get("price") is not None and abs(cached["price"] - deal["price"]) > .01)
            current = self.verify(url, force_refresh=force_refresh or bool(changed))
            source = self.raw_verified.get(url)
            if source and deal.get("price_kind") in ("coupon", "code"):
                candidate = dict(source, price_kind=deal["price_kind"])
                current = quote(candidate, self.now)
            if current and (not identity(deal) or identity_keys(deal).intersection(current.get("keys", [current["key"]]))):
                if abs(current["price"] - deal["price"]) <= .01:
                    return current
        return None

    def _search(self, deal):
        key = identity(deal)
        old = self.state["searched"].get(key, {})
        if (not key or key in self.searched_this_cycle or not self.discoverer or self.search_remaining <= 0
                or time.monotonic() >= self.deadline or self.now - old.get("at", -1e12) < 120):
            return
        self.searched_this_cycle.add(key)
        try:
            # One search request per product lets four products share the cycle fairly.
            kwargs = {"limit": 1, "deadline": min(self.deadline, time.monotonic() + 20)}
            if getattr(self.discoverer, "supports_offset", False) is True:
                kwargs["offset"] = old.get("cursor", 0)
            result = self.discoverer(deal, **kwargs)
            used = result.get("requests", 1)
            used = used if isinstance(used, int) and 0 <= used <= 1 else 1
            self.search_remaining -= used
            if not used:
                return
            self.state["searched"][key] = {"at": self.now, "notes": result.get("notes", [])[:4],
                                            "cursor": result.get("next_offset", old.get("cursor", 0) + 1)}
            keys = identity_keys(deal)
            for raw in result.get("urls", [])[:12]:
                url = canonical_url(raw)
                if url and shop(url) != shop(deal.get("url")):
                    for alias in keys:
                        if url not in self.seeds.setdefault(alias, []):
                            self.seeds[alias].append(url)
                    self.state["products"][url] = {"key": key, "keys": sorted(keys), "seen_at": self.now}
        except Exception as ex:
            self.search_remaining -= 1
            self.state["searched"][key] = {"at": self.now, "notes": ["ошибка поиска: " + type(ex).__name__]}
        self.prune()

    def prepare(self, deals):
        candidates = {}
        for deal in deals:
            key = identity(deal)
            if key and not deal.get("expired"):
                candidates.setdefault(key, deal)
        def rank(item):
            key, deal = item
            old = self.state["searched"].get(key)
            extreme = deal.get("original") and deal.get("price") and deal["price"] < .15 * deal["original"]
            return (old is not None, old.get("at", 0) if old else 0, not extreme, key)
        # Rotate manufacturers before taking another product from a large catalog.
        groups = {}
        for key, deal in sorted(candidates.items(), key=rank):
            brand = normalize((deal.get('product_meta') or {}).get('brand')) or shop(deal.get('url')) or deal.get('source_id', 'unknown')
            groups.setdefault(brand, []).append((key, deal))
        served = self.state.setdefault('brand_searched', {})
        round_order = sorted(groups, key=lambda brand: (served.get(brand, 0), brand))
        while groups and self.search_remaining > 0 and time.monotonic() < self.deadline:
            for brand in round_order:
                if brand not in groups:
                    continue
                key, deal = groups[brand].pop(0)
                before = self.search_remaining
                self._search(deal)
                if self.search_remaining < before:
                    served[brand] = self.now
                if not groups[brand]:
                    del groups[brand]
                if self.search_remaining <= 0 or time.monotonic() >= self.deadline:
                    break
        self.prepared = True

    def compare(self, deal, min_pct, min_sav):
        if deal.get("cat") == "combo":
            return None, "для сравнения комплекта нужен подтверждённый полный состав, не цена одной детали"
        aggregator_url = aggregator_store_url(deal)
        key = identity(deal)
        if not key and self.discoverer:
            # A feed may omit the manufacturer's part number; only the store may supply it.
            own_candidates = [aggregator_url] if aggregator_url else [deal.get("url"), *deal.get("store_candidates", [])]
            for raw in own_candidates:
                current = self.verify(raw)
                if current:
                    deal["product_meta"] = {"brand": current["brand"], "mpn": current["mpn"], "gtins": current["gtins"]}
                    key = identity(deal)
                    break
        if not key:
            return None, "не хватает точного GTIN/MPN или полной версии товара для сравнения"
        keys = identity_keys(deal)
        own_urls = [deal.get("url"), *deal.get("store_candidates", [])]
        own_urls = [u for x in own_urls if (u := canonical_url(x))]
        if not own_urls:
            return None, "нет прямой ссылки для проверки текущей цены"
        candidate_shop = shop(aggregator_url or own_urls[0])
        if not self.prepared:
            self._search(deal)
        search = self.state["searched"].get(key)
        # Verify plausible competing URLs seen in feeds; their headline price is never evidence.
        for url in dict.fromkeys(u for alias in keys for u in self.seeds.get(alias, [])):
            if shop(url) != candidate_shop:
                self.verify(url)
        refs = [q for q in self.state["quotes"].values()
                if keys.intersection(q.get("keys", [q["key"]])) and q["shop"] != candidate_shop
                and not (deal.get("cat") == "pixel" and pixel_key(deal["title"]) and q.get("variant")
                         and pixel_key(deal["title"]) != q["variant"])
                and 0 <= self.now - q["observed_at"] <= TTL]
        by_shop = {}
        for q in refs:
            if q["shop"] not in by_shop or q["price"] < by_shop[q["shop"]]["price"]:
                by_shop[q["shop"]] = q
        if len(by_shop) < 2:
            detail = "; поиск: " + "; ".join(search["notes"]) if search else "; поиск ожидает лимита запросов" if self.discoverer else ""
            return None, f"подтверждено других независимых магазинов: {len(by_shop)}/2" + detail
        aggregator_url = aggregator_store_url(deal)
        pinned = dict(deal, url=aggregator_url, store_candidates=[]) if aggregator_url else deal
        current = self.verify_offer(pinned)
        unverified = False
        # An explicit store response is evidence, even when it fails quote validation.
        # Only absence of a usable page permits an explicitly attributed feed price.
        if not current and aggregator_url and self.raw_verified.get(aggregator_url) is None:
            current = aggregator_candidate(deal, aggregator_url)
            unverified = current is not None
        if not current or not keys.intersection(current.get("keys", [current["key"]])):
            return None, "текущая цена, наличие или точная версия не подтверждены магазином"
        if abs(current["price"] - deal["price"]) > 0.01:
            return None, "цена магазина изменилась относительно предложения"
        if current["shipping"] is None:
            return None, "неизвестна стоимость доставки текущего предложения"
        # Strong identifiers must not contradict a title-only Pixel match.
        by_shop = {s: q for s, q in by_shop.items()
                   if s != current['shop'] and not (current["gtins"] and q["gtins"] and set(current["gtins"]).isdisjoint(q["gtins"]))
                   and not (current["mpn"] and q["mpn"] and current["brand"] == q["brand"]
                            and current["mpn"] != q["mpn"])}
        if len(by_shop) < 2:
            return None, "идентификаторы версии товара противоречат сопоставлению по названию"
        total = current["price"] + current["shipping"]
        # Reference item prices are a conservative lower bound when their shipping is unknown.
        baseline = min(q["price"] for q in by_shop.values())
        saved = baseline - total
        pct = saved / baseline * 100
        if pct < min_pct or saved < min_sav:
            return None, f"выгода к минимальной цене других магазинов {pct:.0f}% / ${saved:.0f} ниже порога"
        return {"baseline": baseline, "total": total, "pct": pct, "saved": saved,
                "references": sorted(by_shop.values(), key=lambda q: q["price"]),
                "checked_at": self.now, "candidate_url": current["url"],
                "candidate_unverified": unverified}, ""
