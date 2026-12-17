#!/usr/bin/env python3
"""US deals -> Telegram (текстовые публикации, запуск из GitHub Actions)."""
import html
import discount_basis
import tier_b
import price_db
import background_verification as verification
from datetime import datetime
from zoneinfo import ZoneInfo
import copy
import json
import os
import re
import statistics
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

import requests

import sources as S
import gadget_categories
import store_links
import product_images
import product_weight
import weight_knowledge
import weight_lookup
import runtime_info
import weight_edits
import market_prices
import market_search
import checkpoints
import offer_audit
import cache_retention
import offer_queue
import publication_history

DATA = Path(__file__).parent / "data"
STATE_F, HIST_F, LEGACY_SEEN_F = "state.json", "history.json", "seen.json"

# ============================== конфигурация ==============================
# категория: (мин. скидка %, мин. экономия $). Переопределяется env RULES_JSON='{"ssd":[30,25]}'
RULES = {
    "gpu": (15, 40), "cpu": (20, 40), "mobo": (20, 30), "ram": (25, 20), "ssd": (30, 25),
    "hdd": (25, 25), "ext_storage": (25, 20), "nas": (15, 40), "monitor": (25, 50),
    "psu": (25, 20), "case": (25, 20), "cooler": (25, 15), "prebuilt": (15, 100),
    "laptop": (15, 100), "minipc": (15, 50), "keyboard": (30, 15), "mouse": (30, 15),
    "headset": (30, 15), "microphone": (25, 20), "pixel": (15, 50),
    "music_gear": (20, 30),
    "controller": (30, 15), "webcam": (30, 15), "networking": (25, 20),
    "dock": (25, 15), "capture": (25, 25), "printer": (25, 30), "combo": (0, 0),
}
RULES.update(gadget_categories.RULES)
DEFAULT_RULE = (30, 20)
INFLATE_FACTOR = 3.0    # заявленная «старая» цена > 3× медианы наших наблюдений = подозрительна
MAX_SANE_DISCOUNT = 85  # скидка больше — скорее ошибка разбора
RULES_VERSION = 17
PARSER_VERSION = 13


def env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def is_dry():
    return os.environ.get("DRY_RUN", "").strip().lower() in ("1", "true", "yes")


def get_cfg():
    rules = dict(RULES)
    try:
        for k, v in json.loads(os.environ.get("RULES_JSON", "{}") or "{}").items():
            rules[k] = (float(v[0]), float(v[1]))
    except Exception:
        print("[WARN] RULES_JSON не разобран, используются правила по умолчанию")
    return {
        "max_posts": env_int("MAX_POSTS_PER_RUN", env_int("MAX_POSTS", 8)),
        "min_score": env_int("MIN_SCORE", 8),                 # ТОЛЬКО реальные голоса сообщества
        "max_age_h": env_int("MAX_DEAL_AGE_HOURS", 12),
        "hist_days": env_int("HIST_DAYS", 90),
        "dup_hours": env_int("DUP_WINDOW_HOURS", 24),
        "rules": rules,
        "tier_b_hour_cap": env_int("TIER_B_HOUR_CAP",3),
        "tier_b_day_cap": env_int("TIER_B_DAY_CAP",12),
    }


# ============================== разбор заголовков ==============================
AMT = re.compile(r"\$\s?(\d[\d,]*(?:\.\d{1,2})?)")
CURRENCY_OTHER = re.compile(r"£|€|¥|₹|\bCAD\b|C\$|CA\$|\bAUD\b|A\$|\bGBP\b|\bEUR\b", re.I)
ORIG_MARK = re.compile(r"(was|reg(?:ular)?\.?|msrp|list(?: price)?|orig(?:inal)?\.?|retail|normally|usually)\s*:?\s*$", re.I)
QUALIFIER = re.compile(r"(from|starting at|starts at|as low as|up to)\s*$", re.I)
COUPON_RX = re.compile(r"(?:after|w/|with|using)\s+(?:a\s+)?(?:clipped\s+)?coupon|clip(?:ping)?\s+(?:the\s+)?coupon|\bcoupon\b", re.I)
PROMO_RX = re.compile(r"promo(?:tion)?\s+code|(?:w/|with|using|after)\s+code|\bcode[:\s]+[A-Z0-9]{4,20}\b", re.I)
CODE_VAL = re.compile(r"\b[Cc]ode[:\s]+([A-Z0-9]{4,20})\b")
PCT_OFF = re.compile(r"(\d{1,2})\s*%\s*off|-\s?(\d{1,2})\s*%", re.I)
MEMBERSHIP_RX = re.compile(r"prime members?|members? only|membership|w/ prime|with prime|plus members?|rewards members?|student", re.I)
CASHBACK_RX = re.compile(r"cash ?back|gift card|rebate|mail-in|store credit|kohl'?s cash|amazon credit", re.I)
FREESHIP_RX = re.compile(r"free shipping|free s/h", re.I)


def parse_prices(text):
    """Разбор цен из заголовка. Если цену нельзя определить уверенно — price=None и issue."""
    r = {"price": None, "original": None, "original_kind": None, "price_kind": "regular",
         "code": None, "flags": set(), "issue": None}
    if CURRENCY_OTHER.search(text):
        r["issue"] = "non_usd"
        return r
    amts = [(float(m.group(1).replace(",", "")), m.start(), m.end()) for m in AMT.finditer(text)]
    if not amts:
        r["issue"] = "no_price"
        return r
    if re.search(AMT.pattern + r"\s*(?:-|–|—|to)\s*" + AMT.pattern + r"(?!\d)(?!\s*off)", text, re.I):
        r["issue"] = "price_range"
        return r

    cands, origs, offs, rates = [], [], [], []
    for v, s, e in amts:
        before, after = text[max(0, s - 16):s], text[e:e + 24]
        m = ORIG_MARK.search(before)
        if re.match(r'^\s*(?:/(?:mo|month)\b|per month\b)',after,re.I):
            rates.append(v)
        elif m:
            kind = "MSRP" if m.group(1).lower().startswith(("msrp", "list")) else "was"
            origs.append((v, kind))
        elif re.match(r"^\s*off\b", after, re.I):
            offs.append(v)
        else:
            cands.append((v, s))
    if not cands:
        r["issue"] = "installment_price" if rates else "no_price"
        return r
    if QUALIFIER.search(text[max(0, cands[0][1] - 16):cands[0][1]]):
        r["issue"] = "price_from"
        return r

    has_coupon, has_code = bool(COUPON_RX.search(text)), bool(PROMO_RX.search(text))
    r['price_kind'] = 'code' if has_code else 'coupon' if has_coupon else 'regular'
    if len(cands) > 1 and not (has_coupon or has_code):
        r["issue"] = "multiple_prices"
        return r
    base, coupon = None, None
    pair = re.search(AMT.pattern + r"\s+(?:with|w/|using|less|minus|after)\s+(?:a\s+)?" + AMT.pattern + r"\s*(?:off\s+)?coupon\b", text, re.I)
    if len(cands) > 1 or pair:
        # Amounts are roles, never competing guesses for the final price.
        if not pair or len(cands) + len(offs) != 2:
            r["issue"] = "ambiguous_coupon_price"
            return r
        base, coupon = (float(pair.group(i).replace(",", "")) for i in (1, 2))
        if not 0 < coupon < base:
            r["issue"] = "invalid_coupon_amount"
            return r
        price = round(base - coupon, 2)
    else:
        price = cands[0][0]
    r["price"] = price
    r["price_components"] = {"base_price": base or price, "coupon_amount": coupon,
                             "final_price": price, "reference_price": origs[0][0] if origs else None}
    if has_coupon:
        r["price_kind"] = "coupon"
    if has_code:
        r["price_kind"] = "code"
        m = CODE_VAL.search(text)
        r["code"] = m.group(1) if m else None

    if origs and origs[0][0] > price:
        r["original"], r["original_kind"] = origs[0]
    elif offs:
        r["original"], r["original_kind"] = price + offs[0], "derived"
    else:
        pm = PCT_OFF.search(text)
        if pm:
            p = int(pm.group(1) or pm.group(2))
            if 0 < p < 95:
                r["original"], r["original_kind"] = price / (1 - p / 100), "derived"
    if MEMBERSHIP_RX.search(market_prices.condition_text(text)):
        r["flags"].add("membership")
    if CASHBACK_RX.search(market_prices.condition_text(text)):
        r["flags"].add("cashback")
    if FREESHIP_RX.search(text):
        r["flags"].add("free_shipping")
    r["first_price_pos"] = cands[0][1]
    return r


def split_tag(title):
    m = re.match(r"\s*\[([^\]]+)\]\s*(.*)", title)
    return (m.group(1).strip(), m.group(2)) if m else ("", title)


def clean_name(text, pos=None):
    name = text[:pos] if pos else text
    name = name.rstrip(" -–—|:(+,")
    name = re.sub(r"\s+(?:for|at|from|only|now|starting at|just)$", "", name, flags=re.I)
    return name.strip() or text.strip()


def extract_name(text, price_pos):
    t = re.sub(r"^(?:\s*\[[^\]]*\])+\s*", "", text)           # ведущие [Магазин] / [Пометки]
    m = re.match(r"^\s*\$\s?[\d,]+(?:\.\d+)?\*?\s*[|\-–—]\s*", t)   # «$1699 | Название ...»
    if m:
        name = t[m.end():]
        name = re.sub(r"\s+(?:at|from|via)\s+[A-Z][\w.&' !-]{1,30}$", "", name).strip()
        return name or t.strip()
    pos = None
    if price_pos is not None:
        pos = price_pos - (len(text) - len(t))
    return clean_name(t, pos if pos and pos > 0 else None)


# ============================== категории / состояние / магазины ==============================
TAG_MAP = {"gpu": "gpu", "cpu": "cpu", "motherboard": "mobo", "mobo": "mobo", "ram": "ram", "ssd": "ssd",
           "hdd": "hdd", "monitor": "monitor", "psu": "psu", "case": "case", "cooler": "cooler",
           "prebuilt": "prebuilt", "laptop": "laptop", "combo": "combo", "nas": "nas", "mouse": "mouse",
           "keyboard": "keyboard", "headset": "headset", "controller": "controller", "webcam": "webcam",
           "networking": "networking", "router": "networking", "fans": "cooler"}
# порядок важен: специфичное раньше общего (ноутбук с RTX — это laptop, а не gpu)
CLASSIFY = [
    # Musical keyboards must be recognized before computer peripherals.
    ("music_gear", r"^(?!.*\b(?:sample packs?|sound packs?|plugins?|vst|software|carrying case|dust cover|power adapter|coffee|tea|perfume|cologne|whiskey|bourbon|wine|cigars?|chocolate|skincare|fragrance)\b).*?\b(?:drum[ -]?machines?|samplers?|synthesizers?|synthesisers?|roland\s+aira)\b"),
    # Only Pixel phones; exclude their cases, watches, earbuds, chargers and accessories.
    ("pixel", r"^(?!.*\b(?:case|cover|protector|charger|cable|watch|buds|screen replacement)\b).*?\b(?:google\s+)?pixel\s+\d+(?:a|\s+pro)?\b"),
    ("laptop", r"\blaptop|notebook|chromebook|macbook|ultrabook"),
    ("minipc", r"mini[- ]pc|\bnuc\b|mini desktop"),
    ("prebuilt", r"gaming pc|gaming desktop|prebuilt|all-in-one pc|desktop pc|desktop computer"),
    ("mobo", r"motherboard"),
    ("nas", r"\bnas\b|network attached"),
    ("ext_storage", r"external (?:ssd|hard drive|hdd|drive|storage)|portable ssd|flash drive|usb drive|micro ?sd|sd card|memory card"),
    ("networking", r"\brouter\b|\bmesh\s+(?:wi-?fi|routers?|systems?|networks?|nodes?)\b|\bwi-?fi\s*\d*e?\s+mesh\b|wi-?fi[^\n]{0,15}\b(?:adapter|extender|access point)\b|network switch|ethernet switch|\bnic\b|network card|access point|\bmodem\b|powerline"),
    ("capture", r"capture card"),
    ("dock", r"docking station|\bdock\b|usb[- ]?c? hub|\busb hub|thunderbolt dock|\badapter\b"),
    ("webcam", r"webcam"),
    ("cooler", r"cpu cooler|liquid cpu cooler|liquid cooler|\baio\b|case fans?|cooling fan|\bradiator\b|hydro x"),
    ("gpu", r"\brtx\b|geforce|radeon|\brx ?\d{4}|arc [ab]\d{3}|graphics card|video card|\bgpu\b"),
    ("cpu", r"ryzen|core (?:ultra|i[3579])|threadripper|\bcpu\b|(?<!food )processor"),
    ("mobo", r"motherboard"),
    ("ram", r"\bddr[345]\b|\bram\b|\bdram\b|memory kit"),
    ("ssd", r"\bssd\b|nvme|\bm\.2\b|solid state"),
    ("hdd", r"hard drive|\bhdd\b|ironwolf|barracuda|\bexos\b"),
    ("monitor", r"monitor"),
    ("psu", r"power supply|\bpsu\b"),
    ("cooler", r"cpu cooler|\baio\b|liquid cooler|case fans?"),
    ("case", r"pc case|computer case|mid tower|full tower"),
    ("keyboard", r"keyboard"), ("mouse", r"\bmouse\b|\bmice\b"),
    ("microphone", r"microphone|\bmic\b|wave[: ]?[13]|quadcast|seiren"),
    ("headset", r"headset|headphones|earbuds|airpods"), ("controller", r"gamepad|controller"),
    ("printer", r"printer"),
]
CLASSIFY_RX = [(c, re.compile(rx, re.I)) for c, rx in CLASSIFY]
_SPEC_CPU = re.compile(r"ryzen|core (?:ultra |i[3579])|intel ultra|snapdragon|celeron|pentium|\bapple m\d", re.I)
_SPEC_RAM = re.compile(r"\d+ ?gb (?:ddr\d|lpddr\d|ram)|\bram\b", re.I)
_SPEC_STO = re.compile(r"\d+ ?(?:gb|tb) (?:pcie|nvme|ssd)|\bssd\b", re.I)
_SPEC_SCR = re.compile(r"\b\d{2}(?:\.\d)?\s?[\"″”]|\bfhd\b|touch|\bips\b|\boled\b", re.I)


def looks_like_system(text):
    """CPU+RAM+накопитель+экран в одном заголовке = ноутбук/готовый ПК, а не отдельная деталь."""
    hits = sum(bool(rx.search(text)) for rx in (_SPEC_CPU, _SPEC_RAM, _SPEC_STO, _SPEC_SCR))
    return hits >= 3
REVIEW_HINT = re.compile(r"\btv\b|television|camera|tablet|ipad|phone|earbuds|airpods|speaker|soundbar|smartwatch|drone|kindle|usb|charger|power bank", re.I)

KNOWN_STORES = ["Amazon", "Newegg", "Best Buy", "Walmart", "Micro Center", "B&H", "Woot", "eBay", "Costco",
                "Target", "Adorama", "Antonline", "Staples", "Office Depot"]
STORE_RX = [(s, re.compile(r"(?:@|\bat\b|\bfrom\b|\bvia\b|\[)\s*" + re.escape(s) + r"(?![A-Za-z])", re.I))
            for s in KNOWN_STORES]
STORE_FALLBACK = re.compile(r"(?:@|\bat\b|\bfrom\b|\bvia\b)\s+([A-Z][\w.&' -]{1,30}?)(?=\s*(?:\+|\(|\[|,|$|w/|with|after|\bfor\b))")
ASIN_RX = re.compile(r"/(?:dp|gp/product)/([A-Z0-9]{10})\b")
STOPWORDS = {"new", "free", "shipping", "w", "with", "after", "coupon", "code", "prime", "member", "members",
             "at", "for", "from", "the", "and", "a", "an", "of", "deal", "sale"}


def classify(text, tag=""):
    # A gift does not change the primary product into an accessory/software listing.
    text = re.split(r"(?:\b(?:with|includes?|including|plus)|\+)\s+(?:(?:a|an)\s+)?(?:free|bonus|complimentary)\b", text, maxsplit=1, flags=re.I)[0]
    t = (tag or "").strip().lower()
    if t in TAG_MAP:
        return TAG_MAP[t]
    gadget=gadget_categories.classify(text)
    if gadget:return gadget
    # Strong component nouns beat incidental system/compatibility wording.
    normalized = re.sub(r'\s+', ' ', re.sub('[®™]', '', text))
    if not looks_like_system(normalized):
        if re.search(r'\bdesktop\s+processor\b', normalized, re.I):
            return 'cpu'
        if re.search(r'\b(?:SO[ -]?DIMM(?:\s+Laptop)?\s+(?:Memory|RAM)|Laptop\s+Memory)\b', normalized, re.I):
            return 'ram'
        drive = re.search(r'\b(?:portable|external)\s+(?:ssd|solid state drive)\b', normalized, re.I)
        if drive and not re.search(r'enclosure|adapter|cable|case|cover', normalized[:drive.start()], re.I):
            return 'ext_storage'
        case = re.search(r'\b(?:pc|computer)\s+case\b(?!\s+fans?)|\b(?:mid|full|super|micro)[\s‐‑–—-]*tower\b', normalized, re.I)
        primary = r'motherboard|graphics card|\bgpu\b|\brtx\b|geforce|radeon|\bryzen\b|core i[3579]|power supply|\bpsu\b|cpu cooler|replacement|dust filter'
        if case and not re.search(primary, normalized[:case.start()], re.I):
            return 'case'
        fan = re.search(r'\b(?:PWM\s+(?:computer\s+case\s+)?fans?|UNI\s+FAN|triple\s+fans?)\b', normalized, re.I)
        if fan and not re.search(primary+r'|pc case|computer case|[ -]tower', normalized[:fan.start()], re.I):
            return 'cooler'
    for cat, rx in CLASSIFY_RX:
        if cat=='networking' and gadget_categories.DEVICES.search(text):continue
        if rx.search(text):
            return cat
        if cat == "prebuilt" and looks_like_system(text):
            return "laptop"
    return "review" if REVIEW_HINT.search(text) else "other"


def detect_condition(text):
    t = text.lower()
    if re.search(r"refurb|renewed|recertified|reconditioned", t):
        return "Refurbished"
    if "open box" in t or "open-box" in t:
        return "Open Box"
    if re.search(r"\bused\b|pre-owned", t):
        return "Used"
    return "New"


def detect_store(text):
    for name, rx in STORE_RX:
        if rx.search(text):
            return name
    m = STORE_FALLBACK.search(text)
    return m.group(1).strip() if m else ""


def name_key(name):
    s = re.sub(r"[^a-z0-9. ]", " ", name.lower())
    return " ".join(t for t in s.split() if t not in STOPWORDS)


def make_deal(entry, source, now):
    """entry (нормализованная запись) -> словарь сделки (JSON-совместимый)."""
    title = html.unescape(entry["title"]).strip()
    tag, rest = split_tag(title)
    if tag.lower() not in TAG_MAP:       # «[Micro Center]», «[Open-Box YMMV]» и т.п. — не категория
        tag, rest = "", title
    pi = parse_prices(rest)
    if source.type == "store":
        # Structured catalog prices, independent of punctuation/numbers in product names.
        price = direct_price = entry.get("store_price")
        if (entry.get("store_currency") == "USD" and isinstance(price, (int, float))
                and 0 < price < 100000):
            pi.update(price=direct_price, issue=None, original=entry.get("store_original"),
                      original_kind="MSRP" if entry.get("store_original") else None)
            coupon = (entry.get('product_meta') or {}).get('coupon') or {}
            if coupon.get('verified') and coupon.get('public') and market_prices.number(coupon.get('final_price')):
                pi.update(price=coupon['final_price'], price_kind='coupon')
                pi['price_components'] = {'base_price': direct_price, 'coupon_amount': coupon.get('amount'),
                                          'final_price': coupon['final_price']}
        else:
            pi.update(price=None, issue="invalid_store_price", original=None)
    cat = classify(rest, tag or entry.get("flair", ""))
    store = source.name if source.type == 'store' else detect_store(rest)
    primary = store_links.unwrap(entry.get('url'))
    if not primary and entry.get('store_candidates'):
        primary = store_links.unwrap(entry['store_candidates'][0])
    combo = store_links.newegg_combo_id(primary) if store in ('', 'Newegg') else None
    if combo:
        cat, tag, store = 'combo', 'COMBO', 'Newegg'
    name = extract_name(rest, pi.get("first_price_pos"))
    asin_m = ASIN_RX.search(entry["url"] or "") or ASIN_RX.search(entry.get("summary", ""))
    asin = asin_m.group(1) if asin_m else None
    cond = (entry.get("product_meta", {}).get("condition") if source.type == "store" else None) or detect_condition(title)
    if cat in ("pixel","phone") and market_prices.conditional_phone(title + " " + entry.get("summary", "")):
        pi["flags"].add("conditional_phone_price")
    ts = entry.get("published_ts")
    undated = ts is None
    if undated and source.allow_undated:
        ts = now
    return {
        "id": entry["item_id"], "source_id": source.id, "source": source.name, "trust": source.trust,
        "publish": source.publish, "title": title, "tag": tag, "name": name, "cat": cat,
        "price": pi["price"], "issue": pi["issue"], "original": pi["original"],
        "original_kind": pi["original_kind"], "price_kind": pi["price_kind"], "code": pi["code"],
        "flags": sorted(pi["flags"]), "cond": cond,
        "store": store,
        "url": entry["url"], "discuss": entry["discuss_url"], "published_ts": ts, "undated": undated,
        "store_candidates": entry.get("store_candidates", []),
        **{k:v for k,v in (entry.get("product_meta") or {}).items() if k in product_weight.WEIGHT_FIELDS},
        "product_meta": entry.get("product_meta", {}) if source.type == "store" else {},
        "price_origin": "store" if source.type == "store" else "feed",
        "price_components": pi.get("price_components", {}),
        "weight_kg": product_weight.kilograms((entry.get('product_meta') or {}).get('weight_kg'), 'kg') if source.type == 'store' else None,
        "image_url": product_images.image_url(entry.get("image_url")),
        "fetched_ts": now, "community_score": entry.get("community_score"), "expired": entry["expired"],
        "asin": asin, "ident": f"newegg-combo:{combo}" if combo else f"asin:{asin}" if asin else "n:" + name_key(name),
    }


def hist_key(d):
    if d["trust"] == "merchant":
        # Compare a store's exact SKU/variant against its own observed prices.
        return f"store:{d['url']}|{d['cond']}"
    return f"{d['ident']}|{d['cond']}"


def dup_key(d):
    return f"{d['ident']}|{d['cond']}|{d['price']}"


# ============================== история цен и оценка ==============================
def hist_stats(samples, now, hist_days, exclude_pid=None):
    cutoff = now - hist_days * 86400
    prices = [s[1] for s in samples if s[0] >= cutoff and s[2] != exclude_pid]
    n = len(prices)
    return {"n": n, "median": statistics.median(prices) if n else None,
            "min": min(prices) if n else None, "max": max(prices) if n else None}


def add_sample(samples, d, now):
    # A store SKU keeps the same item ID for years; separate spaced observations.
    pid = (f"{d['id']}@observation:{int(now // (12 * 3600))}"
           if d["trust"] == "merchant" else d["id"])
    if any(s[2] == pid and s[1] == d["price"] for s in samples):
        return
    if any(s[1] == d["price"] and now - s[0] < 12 * 3600 for s in samples):  # та же цена из другой ленты
        return
    samples.append([now, d["price"], pid, d["source_id"]])


def assess(d, stats, cfg, now, market_evidence=None, aggregator_price=False):
    """Решение о публикации. Возвращает (ok, info). info['reason'] — причина отказа/ожидания."""
    info = {"claimed": None, "pct": 0.0, "sav": 0.0, "claim_bad": False, "median_pct": None,
            "new_low_obs": False, "reason": "", "final": False, "status": "insufficient_data",
            "priority_verification": False}

    def no(reason, final=False):
        info["reason"], info["final"] = reason, final
        info["status"] = "contradictory_data" if info.get("basis", {}).get("level") == "C" else "insufficient_data"
        return False, info

    if not d["publish"]:
        return no("источник только для наблюдений", True)
    if d["cat"] in ("pixel","phone") and ("conditional_phone_price" in d["flags"] or market_prices.conditional_phone(d.get("title",""))):
        return no("цена телефона зависит от trade-in, тарифа или рассрочки", True)
    if d["price"] is None:
        return no(f"цена не определена ({d['issue']})", True)
    if d["cat"] in ("other", "review"):
        return no("категория не распознана", True)
    if d["expired"]:
        return no("сделка помечена как expired/sold out", True)
    if (d.get("product_meta") or {}).get("in_stock") is False:
        return no("магазин подтвердил отсутствие товара", True)
    if d["published_ts"] is None:
        return no("нет даты публикации", True)
    age_h = (now - d["published_ts"]) / 3600
    if age_h > cfg["max_age_h"]:
        return no(f"старше {cfg['max_age_h']} ч", True)

    evidence = discount_basis.evaluate(d, stats, now, peers=stats.get('cached_peers', ()), store_page=stats.get('cached_store_page'))
    info.update(evidence)
    basis = info['basis']
    if basis['level'] == 'E2':
        info.update(median_pct=basis['pct'], new_low_obs=d['price'] < stats['min'])
    info.update(pct=basis['pct'] or 0, sav=basis['saving'] or 0,
                claim_bad=basis['level'] == 'C', priority_verification=evidence['extreme_claim'])
    reductions=[basis['saving']] if basis['saving'] is not None else []
    if stats.get('n',0)>=3 and discount_basis.positive(stats.get('median')):
        reductions.append(stats['median']-d['price'])
    if discount_basis.positive(d.get('original')) and d.get('original_kind')!='MSRP':
        reductions.append(d['original']-d['price'])
    positive_reductions=[v for v in reductions if v>0]
    if basis['level']!='C' and positive_reductions and max(round(v,2) for v in positive_reductions)<=10:
        info['small_saving']=True
        return no('экономия не больше $10: неинтересное предложение')
    if d['trust'] == 'merchant':
        min_pct, min_sav = cfg['rules'].get(d['cat'], DEFAULT_RULE)
        min_sav = max(15, min_sav)
        if basis['level'] != 'C' and basis['pct'] is not None and basis['pct']+1e-9 >= min_pct and basis['saving']+1e-9 >= min_sav:
            return True, info
        actual_bases=[]
        if stats.get('n',0)>=3 and discount_basis.positive(stats.get('median')):actual_bases.append(stats['median'])
        quotes=info['facts']['peer_quotes']
        if quotes:actual_bases.append(min(q['value'] for q in quotes))
        if any(base>d['price'] and (base-d['price'])/base*100+1e-9>=min_pct and base-d['price']+1e-9>=min_sav for base in actual_bases):
            return True,info  # A bad seller reference must not discard a real measured reduction.
        # A cold first-party reference can signal a large offer, but is never
        # a market baseline or a confirmed percentage in the message.
        orig=d.get('original')
        if (d.get('original_kind')=='MSRP' and discount_basis.positive(orig) and orig>d['price']
                and stats.get('n',0)<3 and not info['facts']['peer_quotes'] and d['cat']!='combo'
                and market_prices.purchase_conditions(d)['eligible']
                and (orig-d['price'])/orig*100+1e-9>=min_pct and orig-d['price']+1e-9>=min_sav):
            info['reason']='крупное заявленное снижение от MSRP; рыночная скидка не подтверждена'
            return True,info
        return no(f'прямой каталог: нужна скидка не менее {min_pct:g}% и ${min_sav:g}; обычная цена и экономия $5–10 не публикуются')
    if d['trust'] in discount_basis.TRUSTED:
        return True, info
    if basis['level'] == 'C':
        return no('заявленная старая цена противоречит нашим данным')
    if evidence['extreme_claim']:
        return no('экстремальная скидка: требуется подтверждение цены')
    min_pct, min_sav = cfg['rules'].get(d['cat'], DEFAULT_RULE)
    if basis['pct'] is not None and basis['pct']+1e-9 >= min_pct and basis['saving']+1e-9 >= min_sav:
        return True, info
    return no(f"нет достаточного основания для unvetted (уровень {basis['level']})")


# ============================== сообщение ==============================
def fmt_price(x):
    return f"${x:,.2f}".replace(".00", "")


def safe_url(u):
    u = (u or "").strip()
    return u if re.match(r"^https?://[^\s<>\"]+$", u) else None


def build_message(d, info):
    e = html.escape
    clean_name = re.sub(r'\(?\b(?:save\s+)?\d{1,2}(?:\.\d+)?\s*%\s*(?:off|discount)\)?', '', d['name'], flags=re.I)
    clean_name = re.sub(r'[-−]\s*\d{1,2}(?:\.\d+)?\s*%', '', clean_name)
    clean_name = re.sub(r'\(?\b(?:was|reg(?:ular)?\.?|msrp|list(?: price)?|orig(?:inal)?|retail|normally|usually)\s*:?\s*\$[\d,.]+\)?', '', clean_name, flags=re.I)
    clean_name = ' '.join(clean_name.split()).strip(' |,;') or d['cat'].upper()
    name = clean_name if len(clean_name)<=180 else clean_name[:177]+'…'
    lines = [f"📦 <b>[{e(d['tag'] or d['cat'].upper())}] {e(name)}</b>", ""]
    price_label = "Цена комплекта" if product_weight.bundle(d) else "Цена"
    price_line = f"💰 {price_label}: <b>{fmt_price(d['price'])}</b>"
    if d["price_kind"] == "coupon":
        price_line += " (с купоном)"
    elif d["price_kind"] == "code":
        price_line += f" (по промокоду{' ' + e(d['code']) if d['code'] else ''})"
    if info.get("claimed") and not info.get("basis"):
        label = "MSRP" if d["original_kind"] == "MSRP" else "было"
        price_line += f" ({label} {fmt_price(info['claimed'])}, −{info['pct']:.0f}%)"
    lines.append(price_line)
    basis = info.get('basis')
    if basis:
        if basis['label_ru']:
            lines.append(e(basis['label_ru']))
        if basis.get('msrp'):
            lines.append('MSRP: ' + fmt_price(basis['msrp']))
        if info.get('extreme_claim') and d['trust'] in discount_basis.TRUSTED:
            lines.append('⚠️ Возможна ошибка цены, может быстро исчезнуть')
    if product_weight.bundle(d):
        lines.append('📦 Цена за весь комплект; состав и наличие уточняйте по ссылке')
    if info.get('aggregator_unverified'):
        store_label='Best Buy' if market_prices.shop(d.get('url'))=='bestbuy.com' else 'Newegg'
        lines.append('ℹ️ Цена из агрегатора, не проверена на странице '+store_label)
        if d.get('price_kind') in ('coupon', 'code'):
            lines.append('ℹ️ Купон/промокод взят из агрегатора; проверьте его применение')
    weight = product_weight.display_deal(d)
    lines.append('⚖️ Вес: ' + weight)
    direct = store_links.merchant_url(d.get("url"))
    if direct:
        lines.append(f'🛒 <a href="{e(direct, quote=True)}">Открыть товар в магазине</a>')
    if info.get("market") and not basis:
        m = info["market"]
        refs = ", ".join(f'<a href="{e(q["url"], quote=True)}">{e(q["shop"])}</a>' for q in m["references"])
        lines.append(f"📊 Другие магазины: от {fmt_price(m['baseline'])}; экономия с доставкой {fmt_price(m['saved'])} (−{m['pct']:.0f}%)")
        lines.append("Проверены: " + refs)
    lines.append(f"⚠️ Условие: {d['cond']}")
    if d["store"]:
        lines.append(f"🏪 Магазин: {e(d['store'])}")
    if info.get('verified_offer') and info['verified_offer'].get('shipping') is None:
        lines.append('ℹ️ Стоимость доставки уточняйте в магазине')
    if not basis and info["median_pct"] is not None and info["median_pct"] >= 10:
        lines.append(f"📉 Ниже медианы наших наблюдений на {info['median_pct']:.0f}%")
    if not basis and info["new_low_obs"]:
        lines.append("🔥 Минимум среди наших наблюдений")
    if "membership" in d["flags"]:
        lines.append("ℹ️ Нужна подписка/членство")
    if "cashback" in d["flags"]:
        lines.append("ℹ️ Часть выгоды — кэшбэк/подарочная карта/ребейт")
    extra_benefits = [label for rx, label in (
        (r'\b(?:subscriptions?|subscribe)\b', 'нужна подписка'),
        (r'\bapp[ -]only\b', 'цена только в приложении'),
        (r'\binstallments?\b|bill credits?|/(?:mo|month)\b', 'рассрочка/кредиты оператора'),
        (r'\btrade[ -]?in\b', 'trade-in'),
    ) if re.search(rx, market_prices.condition_text(d.get('title','')), re.I)]
    if not market_prices.conditional_phone(d.get('title','')):
        extra_benefits = [x for x in extra_benefits if x != 'trade-in']
    if extra_benefits:
        lines.append('ℹ️ Условная выгода: ' + '; '.join(extra_benefits))
    if d["community_score"] is not None:
        lines.append(f"👍 Голоса сообщества: {d['community_score']}")
    lines.append(f"🔎 Источник: {e(d['source'])}")
    link = os.environ.get("CHANNEL_LINK", "")
    if link:
        lines += ["", "———————————————", f"📢 Ссылка для друзей: {e(link)}"]
    text = "\n".join(lines)
    if len(html.unescape(re.sub(r"<[^>]+>", "", text)).encode('utf-16-le')) <= 7900 and len(text) < 12000:
        return text
    # Assemble a fresh valid document; never slice an HTML tag, entity or attribute.
    name = e(d['name'][:150])
    direct = store_links.merchant_url(d.get('url'))
    link = f'\n🛒 <a href="{e(direct, quote=True)}">Открыть товар в магазине</a>' if direct and len(direct) < 2000 else ''
    return f"📦 <b>{name}</b>\n💰 Цена: <b>{fmt_price(d['price'])}</b>\n⚖️ Вес: {weight}\nУсловие: {e(d['cond'])}" + link


# ============================== Telegram ==============================
class TelegramError(Exception):
    def __init__(self, msg, fatal=False, permanent=False, ambiguous=False, retry_after=0):
        super().__init__(msg)
        self.fatal, self.permanent, self.ambiguous = fatal, permanent, ambiguous
        self.retry_after = retry_after


def redact(text):
    tok = os.environ.get("TG_BOT_TOKEN", "")
    return str(text).replace(tok, "***") if tok else str(text)


def photo_caption(text, store_url=None):
    plain = html.unescape(re.sub(r"<[^>]*>", "", text))
    if len(plain.encode("utf-16-le")) <= 1024 * 2:
        return {"caption": text, "parse_mode": "HTML"}
    weight_line = next((line for line in plain.splitlines() if line.startswith('⚖️ Вес:')), '')
    if store_url:
        # Keep a clickable purchase link even when the full message exceeds a caption.
        lead = plain.encode('utf-16-le')[:1100].decode('utf-16-le', errors='ignore')
        if weight_line:
            lead='\n'.join(line for line in lead.splitlines() if not line.startswith('⚖️ Вес:'))+'\n'+weight_line
        return {'caption': html.escape(lead) + '…\n🛒 <a href="' + html.escape(store_url, quote=True) + '">Открыть товар в магазине</a>', 'parse_mode': 'HTML'}
    # Rare long captions: preserve essential leading information without cutting HTML tags.
    tail=('\n'+weight_line) if weight_line else ''
    body=plain.replace(weight_line,'') if weight_line else plain
    reserve=len(tail.encode('utf-16-le'))
    caption = body.encode("utf-16-le")[:1023 * 2-reserve].decode("utf-16-le", errors="ignore") + "…"+tail
    return {"caption": caption}


def tg_send(text, session=requests, sleep=time.sleep, store_url=None, photo_url=None):
    """Отправка с retry. Остаточный риск: если ответ потерян после доставки (read timeout),
    отправка получает delivery_unknown; очередь повторяет её позже, дубль возможен."""
    token, chat = os.environ["TG_BOT_TOKEN"], os.environ["TG_CHAT_ID"]
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    preview = {"is_disabled": False}
    if store_url:
        direct = store_links.merchant_url(store_url)
        if not direct:
            raise TelegramError("нет прямой ссылки магазина", permanent=True)
        escaped = html.escape(direct, quote=True)
        if f'href="{escaped}"' not in text and direct not in text:
            text += f'\n🛒 <a href="{escaped}">Открыть товар в магазине</a>'
        # Select the deal, even when comparison references or channel links occur first.
        preview.update(url=direct, prefer_large_media=True, show_above_text=False)
    payload = {"chat_id": chat, "text": text, "parse_mode": "HTML", "link_preview_options": preview}
    photo = product_images.image_url(photo_url)
    if photo:
        url = f"https://api.telegram.org/bot{token}/sendPhoto"
        payload = {"chat_id": chat, "photo": photo, **photo_caption(text, store_url)}
    last = "неизвестная ошибка"
    for attempt in range(4):
        try:
            r = session.post(url, json=payload, timeout=(5, 20))
        except requests.exceptions.ReadTimeout:
            raise TelegramError("таймаут чтения: сообщение могло быть доставлено", ambiguous=True)
        except (requests.exceptions.ConnectionError, requests.exceptions.ConnectTimeout) as ex:
            last = redact(f"сетевая ошибка: {type(ex).__name__}")
            sleep(2 ** attempt)
            continue
        except requests.exceptions.RequestException as ex:
            raise TelegramError(redact(f"ошибка запроса: {type(ex).__name__}"), permanent=True)
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code == 200 and data.get("ok"):
            print('[Telegram] ' + ('фото доставлено' if photo else 'текст отправлен с предпросмотром ссылки'))
            return data
        desc = str(data.get("description", ""))[:200]
        if photo and r.status_code == 400 and any(part in desc.lower() for part in
                ('failed to get http', 'wrong type of the web page content', 'image_process_failed',
                 'photo_invalid', 'photo_content', 'wrong file identifier', 'webpage_media_empty',
                 'wrong remote file', 'file is too big', 'photo_invalid_dimensions')):
            print('[Telegram] фото отклонено: ' + redact(desc) + '; отправляем текст с прямой ссылкой')
            return tg_send(text, session=session, sleep=sleep, store_url=store_url)
        if r.status_code == 429:
            wait = max(1, int(data.get("parameters", {}).get("retry_after", 5))) + 1
            if wait > 60:
                raise TelegramError('Telegram rate limit: сообщение сохранено в очереди', retry_after=wait)
            last = f"429, ждём {wait} с"
            sleep(wait)
            continue
        if r.status_code >= 500:
            last = f"HTTP {r.status_code}"
            sleep(2 ** attempt)
            continue
        fatal = r.status_code in (401, 403, 404) or "chat not found" in desc.lower()
        raise TelegramError(f"Telegram HTTP {r.status_code}: {desc}", fatal=fatal, permanent=True)
    raise TelegramError(f"Telegram недоступен после повторов: {last}")


# ============================== состояние (атомарная запись) ==============================
def atomic_write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(obj, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _load(path, default):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return default


def load_state():
    st, _ = checkpoints.Store(DATA).load()
    for k, default in (("processed", {}), ("posted", {}), ("pending", {}), ("sources", {}), ("review", [])):
        st.setdefault(k, default)
    return st


def trim_state(st, now, cfg):
    for key, deal in list(st['pending'].items()):
        if not offer_queue.delivery_protected(deal) and now - (deal.get('published_ts') or deal.get('fetched_ts', 0)) > cfg['max_age_h'] * 3600:
            del st['pending'][key]
    # Confirmed publications have no TTL: an unchanged sale must not be reposted daily.
    st["processed"] = dict(sorted(st["processed"].items(), key=lambda kv: kv[1])[-5000:])
    st["review"] = st["review"][-100:]
    cache_retention.compact(st, now, cfg['max_age_h'])


def prune_history(hist, now, days):
    cutoff = now - days * 86400
    out = {k: [s for s in v if s[0] >= cutoff] for k, v in hist.items()}
    return {k: v for k, v in out.items() if v}


# ============================== основной цикл ==============================
def process(deals, state, hist, now, cfg, send, dry=False, save_state=None, save_hist=None, log=print,
            image_resolver=None, market=None, details_resolver=None, audit=None, weight_reader=None, post_observer=None, prices=None):
    """Durable outbox: save the whole work queue before the first external delivery."""
    if dry:
        state, hist, deals = copy.deepcopy(state), copy.deepcopy(hist), copy.deepcopy(deals)
    emit = (lambda *args: None) if dry or audit is None else audit
    own_weight_reader = bool(details_resolver and not weight_reader and not dry)
    if own_weight_reader:
        weight_reader = weight_lookup.Lookup(resolver=details_resolver)
    stats, per_src, waiting, fatal = Counter(), defaultdict(Counter), [], False
    save_state = (lambda s: None) if dry else (save_state or (lambda s: None))
    save_hist = (lambda h: None) if dry else (save_hist or (lambda h: None))
    state.setdefault('processed', {})
    state.setdefault('posted', {})
    state.setdefault('review', [])
    verification_cache = state.setdefault('verification_cache',verification.empty())
    assessments = state.setdefault('assessment_cache', {})
    deals = offer_queue.merge_latest(deals, state.setdefault('pending', {}))
    for d in deals:
        new_cat=classify(d['title'],d.get('tag',''))
        if d['cat'] in ('other','review','networking') and new_cat not in ('other','review'):
            d['cat']=new_cat
        cached_link=verification.cached(verification_cache,d,now).get('link')
        kit=store_links.newegg_combo_id(verification.local_link(d) or cached_link)
        if kit:d.update(cat='combo',tag='COMBO',store='Newegg',ident='newegg-combo:'+kit)
    deals = offer_queue.prioritize(deals)
    tier = tier_b.Policy(state.setdefault('tier_b',tier_b.empty()),now,hour_cap=cfg.get('tier_b_hour_cap',3),day_cap=cfg.get('tier_b_day_cap',12),log=log)
    for candidate in deals:
        if offer_queue.history_eligible(candidate,now,cfg['max_age_h']) and candidate['cat'] not in ('other','review'):
            tier.observe(candidate)
    pending = {offer_queue.pkey(d): d for d in deals}
    state['pending'] = pending
    for d in deals:
        if weight_reader and not dry:
            # A link resolved by the previous post-send check lets the weight page load before send.
            resolved=None if verification.local_link(d) else store_links.merchant_url(verification.cached(verification_cache,d,now).get('link'))
            weight_reader.request(dict(d,url=resolved) if resolved else d)
        q = d.setdefault('_queue', {'status': 'queued', 'attempts': 0, 'retry_at': 0})
        rev = offer_queue.revision(d, cfg, RULES_VERSION, PARSER_VERSION)
        if q.get('revision') != rev:
            q.update(revision=rev, retry_at=0)
        if q.get('status') == 'sending':
            # The former process may have delivered it; retain an explicit uncertainty state.
            q.update(status='delivery_unknown', retry_at=max(q.get('retry_at', 0), now + 60))
        elif q.get('status') == 'processing':
            q['status'] = 'queued'
        offer_queue.price_event(d, state, now)
    save_state(state)
    if market:
        for d in deals:
            market.add(d)

    def defer(d, key, reason, delay=120, status='queued'):
        d['_queue'].update(status=status, reason=reason, retry_at=now + delay)
        pending[key] = d
        stats['ждут'] += 1
        per_src[d['source_id']]['ждут'] += 1
        price = fmt_price(d['price']) if d.get('price') is not None else 'цена уточняется'
        emit(d, status, reason)
        waiting.append(f"  • [{d['cat']}] {d['name'][:55]} — {price} ({d['source']}): {reason}")

    for d in deals:
        sid, key = d['source_id'], offer_queue.pkey(d)
        q = d['_queue']
        if weight_reader and not dry:
            product_weight.apply(d, weight_reader.cached(d))
        product_weight.prepare(d)
        if q.get('retry_at', 0) > now:
            emit(d, q.get('status', 'queued'), q.get('reason', 'retry scheduled'))
            continue
        emit(d, 'evaluating', 'assessment in progress')
        q['status'] = 'processing'
        cached_check=verification.cached(verification_cache,d,now)
        source=cached_check.get('product')
        if not d.get('image_url') and source:
            d['image_url']=product_images.image_url(source.get('image_url'))
        if d['price'] is None and source and source.get('cond')==d.get('cond'):
            sig=discount_basis.variant_signature(d);other=discount_basis.variant_signature(source)
            variant_ok=all(not sig[k] or sig[k]==other[k] for k in ('capacity','color','network'))
            coupon=(source.get('product_meta') or {}).get('coupon') or {}
            if variant_ok and (d.get('price_kind','regular')=='regular' or coupon.get('verified') is True and coupon.get('public') is True):
                d.update(price=source['price'],product_meta=source.get('product_meta',{}),price_origin='store',cond=source['cond'],issue=None)
                pending.pop(key,None);key=offer_queue.pkey(d);pending[key]=d
        if d['cat'] in ('other', 'review') or d['price'] is None:
            reason = 'категория требует повторной классификации' if d['cat'] in ('other', 'review') else 'цена требует проверки карточки'
            assessments[offer_queue.listing_key(d)] = {'revision': q['revision'], 'rules_version': RULES_VERSION,
                'parser_version': PARSER_VERSION, 'reason': reason, 'at': now, 'status': 'insufficient_data'}
            if d.get('published_ts') and now - d['published_ts'] > cfg['max_age_h'] * 3600:
                pending.pop(key, None)
                emit(d, 'rejected', 'offer older than configured age limit')
            else:
                defer(d, key, reason, 300)
            continue
        samples = hist.setdefault(hist_key(d), [])
        earlier_stats = hist_stats(samples, now, cfg['hist_days'])
        stats_h = hist_stats(samples, now, cfg['hist_days'], exclude_pid=None if d['trust'] == 'merchant' else d['id'])
        if prices is not None:
            earlier_stats = prices.stats(d)
            stats_h = dict(earlier_stats)
        identity, peers, page = discount_basis.cached_inputs(market, d, now, verification_cache)
        stats_h.update(cached_peers=peers, cached_store_page=page)
        evidence_deal = dict(d, _evidence_identity=identity)
        ok, info = assess(evidence_deal, stats_h, cfg, now)
        if prices is not None:prices.observe(d)
        elif offer_queue.history_eligible(d, now, cfg['max_age_h']):add_sample(samples,d,now)
        per_src[sid]['оценено'] += 1
        aggregator_url = market_prices.aggregator_store_url(d)
        if aggregator_url and d['trust'] in discount_basis.TRUSTED and d.get('price_origin') == 'feed':
            info['aggregator_unverified'] = True
        tier.audit(d,info,stats_h)
        tier_rule = None
        if d['trust']=='unvetted' and not info['final']:
            info['_threshold_ok']=ok
            tier_rule,reason=tier.choose(d,info,earlier_stats)
            ok=bool(tier_rule)
            info['reason']=reason
            info['tier_b_rule']=tier_rule
            if aggregator_url and ok:info['aggregator_unverified']=True
        for family,event in tier.events:
            emit(dict(d,id=d['id']+'#policy:'+family+':'+str(now)),'policy_switch',family+': '+event)
        tier.events.clear()
        assessments[offer_queue.listing_key(d)] = {'revision': q['revision'], 'rules_version': RULES_VERSION,
            'parser_version': PARSER_VERSION, 'reason': info['reason'], 'status': info['status'], 'at': now}
        dk = dup_key(d)
        previous = publication_history.seen(state, d, dk) if ok else None
        ledger = getattr(audit, '__self__', None)
        if not dry and ledger is not None and hasattr(ledger, 'set_evidence') and info.get('basis'):
            try:
                ledger.set_evidence(d, info)
            except (ValueError, TypeError):
                log('[AUDIT] discount evidence unavailable; publication continues')
        if previous:
            publication_history.remember(state, d, previous['at'], previous['lowest_cents'])
            pending.pop(key, None)
            stats['повтор без снижения цены'] += 1
            emit(d, 'duplicate', 'confirmed publication floor: no lower price')
            continue
        if not ok:
            if info['final']:
                q.update(status='failed_permanently', reason=info['reason'])
                pending.pop(key, None)
                stats['отклонено окончательно'] += 1
                emit(d, 'rejected', info['reason'])
            else:
                defer(d, key, info['reason'], status='priority_verification' if info['priority_verification'] else 'queued')
            continue
        if stats['опубликовано'] >= cfg['max_posts']:
            q.update(status='queued', reason='лимит публикаций')
            stats['отложено лимитом'] += 1
            emit(d, 'queued', 'publication limit reached')
            continue
        # Pin a verified offer; a secondary RSS link must never replace it.
        direct = (info.get('verified_offer') or {}).get('url') or (aggregator_url if info.get('aggregator_unverified') else None)
        if not direct:
            direct=verification.local_link(d) or store_links.merchant_url(cached_check.get('link'))
        if not direct:
            defer(d, key, verification.LINK_WAIT)
            stats['ждут прямой ссылки магазина'] += 1
            continue
        d['url'] = direct
        if store_links.newegg_combo_id(direct):
            # An opaque aggregator redirect may reveal the kit only at the last mile.
            previous_hist_key = hist_key(d)
            d.update(cat='combo', tag='COMBO', store='Newegg',
                     ident='newegg-combo:' + store_links.newegg_combo_id(direct))
            dk = dup_key(d)
            if previous_hist_key != hist_key(d):
                old_samples = hist.get(previous_hist_key, [])
                old_samples[:] = [s for s in old_samples if not (s[0] == now and s[1] == d['price'] and
                                  s[2] == d['id'] and len(s) > 3 and s[3] == d['source_id'])]
                if offer_queue.history_eligible(d, now, cfg['max_age_h']):
                    add_sample(hist.setdefault(hist_key(d), []), d, now)
            if d.get('price_origin') == 'feed':
                combo_stats = hist_stats([s for s in hist.get(hist_key(d),[]) if s[0]<now],now,cfg['hist_days'])
                combo_ok, combo_info = assess(d,combo_stats,cfg,now,aggregator_price=True)
                if d['trust']=='unvetted':
                    tier.observe(d)
                    combo_info['_threshold_ok']=combo_ok
                    tier_rule,combo_info['reason']=tier.choose(d,combo_info,combo_stats)
                    combo_ok=bool(tier_rule)
                if not combo_ok or not market_prices.aggregator_conditions(d)['eligible']:
                    defer(d,key,combo_info['reason'] or 'комплект: требуется подтверждение состава и полной цены')
                    continue
                info=dict(combo_info,aggregator_unverified=True,tier_b_rule=tier_rule)
        previous = publication_history.seen(state, d, dk)
        if previous:
            publication_history.remember(state, d, previous['at'], previous['lowest_cents'])
            pending.pop(key, None)
            stats['повтор без снижения цены'] += 1
            emit(d, 'duplicate', 'confirmed publication floor after link resolution')
            log(f"[DEDUP] {d['name'][:80]}: цена {fmt_price(d['price'])} уже публиковалась или выше прежней; повтор пропущен")
            continue
        if not dry and weight_reader:
            weight_reader.request(dict(d, url=direct))
            details = weight_reader.cached(dict(d, url=direct))
            product_weight.apply(d, details)
            if not d.get('image_url'):
                d['image_url'] = product_images.image_url(details.get('image_url'))
        product_weight.prepare(d)
        if not dry and ledger is not None and hasattr(ledger,'set_evidence'):
            try:ledger.set_evidence(d,info)
            except (ValueError,TypeError):log('[AUDIT] optional final basis unavailable')
        msg = build_message(d, info)
        tier_rid = tier.reserve(d,tier_rule) if tier_rule else None
        if dry:
            if tier_rid:tier.published_offer(tier_rid)
            log(msg + '\nВ магазин: ' + direct + '\n' + '=' * 40)
            stats['опубликовано'] += 1
            continue
        q.update(status='sending', attempts=q.get('attempts', 0) + 1, retry_at=now + 60)
        save_state(state)
        emit(d, 'sending', 'outbox saved; delivery not confirmed')
        try:
            receipt = send(msg, store_url=direct, photo_url=product_images.image_url(d.get('image_url')))
        except TelegramError as ex:
            if tier_rid and not ex.ambiguous:tier.release(tier_rid)
            log(f'[ERROR] отправка не удалась: {redact(ex)}')
            stats['ошибки отправки'] += 1
            if ex.permanent and not ex.fatal and not ex.ambiguous:
                q.update(status='failed_permanently', reason=str(ex))
                pending.pop(key, None)
                emit(d, 'rejected', redact(ex))
            else:
                defer(d, key, str(ex), delay=max(getattr(ex, 'retry_after', 0), min(3600, 60 * 2 ** min(q['attempts'] - 1, 5))),
                      status='delivery_unknown' if ex.ambiguous else 'queued')
            save_state(state)
            if ex.fatal:
                fatal = True
                break
            if stats['ошибки отправки'] >= 2:
                break
            continue
        if post_observer:
            try:post_observer(d,msg,receipt)
            except Exception:log('[WEIGHT EDIT] optional capture failed; publication facts unaffected')
        if isinstance(receipt, dict) and isinstance(receipt.get('result'), dict):
            result = receipt['result']
            kind = 'photo' if result.get('photo') else 'text'
            state['last_delivery'] = {'at': now, 'kind': kind, 'message_id': result.get('message_id')}
            stats['доставлено с фото' if kind == 'photo' else 'доставлено текстом'] += 1
        if tier_rid:tier.published_offer(tier_rid)
        q.update(status='delivered', delivered_at=now)
        state['processed'][key], state['posted'][dk] = now, now
        publication_history.remember(state, d, now)
        emit(d, 'published', 'Telegram send returned successfully')
        pending.pop(key, None)
        save_state(state)
        stats['опубликовано'] += 1
        per_src[sid]['опубликовано'] += 1
    before_bound = list(pending.values())
    removed = offer_queue.bound_pending(pending)
    for d in before_bound:
        if offer_queue.pkey(d) not in pending:
            emit(d, 'queue_evicted', d.get('_queue', {}).get('reason', 'pending size limit'))
    if removed:
        stats['вытеснено из очереди'] += removed
        log(f'[QUEUE] Вытеснено {removed} кандидатов; сохранено {len(pending)}, факты доставки сохранены')
    save_state(state)
    save_hist(hist)
    tier.summary()
    if prices is not None and not dry:prices.flush()
    if own_weight_reader: weight_reader.close()
    return stats, per_src, waiting, fatal


def print_report(results, per_src, stats, waiting, hist):
    print("\n===== ИСТОЧНИКИ =====")
    for r in results:
        s = r.source
        newest = max((e["published_ts"] for e in r.entries if e["published_ts"]), default=None)
        age = f"{(time.time() - newest) / 3600:.1f} ч" if newest else "—"
        status = ("пауза опроса до " + datetime.fromtimestamp(r.next_poll, ZoneInfo('Asia/Tashkent')).strftime('%H:%M:%S') + ' Ташкент'
                  if r.next_poll else "304 (лента без изменений)" if r.not_modified
                  else f"HTTP {r.status}" if r.status else "нет ответа")
        err = f" | ОШИБКА: {redact(r.error)}" if r.error else ""
        c = per_src.get(s.id, Counter())
        details = ", ".join(f"{k} {v}" for k, v in c.items())
        print(f"[{s.id}] {status} | записей {len(r.entries)} | свежайшая {age} | {r.seconds:.1f} с{err}")
        if details:
            print(f"     {details}")
    print("\n===== ИТОГ ЗАПУСКА =====")
    for k, v in stats.most_common():
        print(f"{k}: {v}")
    print(f"товаров с историей цен: {len(hist)}")
    if waiting:
        print(f"\nНе опубликованы — причины автоматической проверки (до 15 примеров из {len(waiting)}, чередуем источники):")
        groups = {}
        for line in waiting:
            match = re.search(r'\(([^()]*)\):', line)
            groups.setdefault(match.group(1) if match else 'other', []).append(line)
        examples = []
        while groups and len(examples) < 15:
            for source in list(groups):
                examples.append(groups[source].pop(0))
                if not groups[source]:
                    del groups[source]
                if len(examples) >= 15:
                    break
        print("\n".join(examples))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--smoke" in argv:
        return smoke()
    dry, cfg, now = is_dry(), get_cfg(), time.time()
    if not dry and not (os.environ.get("TG_BOT_TOKEN") and os.environ.get("TG_CHAT_ID")):
        print("[ERROR] не заданы TG_BOT_TOKEN / TG_CHAT_ID (GitHub Secrets)")
        return 2
    runtime = runtime_info.receipt(PARSER_VERSION,RULES_VERSION,now)
    print(runtime['log_line'])
    print(f"Режим: {'DRY RUN (без отправки и сохранения)' if dry else 'боевой'}")

    checkpoint_store = checkpoints.Store(DATA)
    state, hist = checkpoint_store.load()
    for key, value in (("processed", {}), ("posted", {}), ("pending", {}), ("sources", {}), ("review", [])):
        state.setdefault(key, value)
    hist = prune_history(hist, now, cfg["hist_days"])
    srcs = S.active_sources()
    print(f"Активных источников: {len(srcs)}")
    results = S.fetch_all(srcs, {} if dry else state["sources"])

    deals = []
    for r in results:
        st = state["sources"].setdefault(r.source.id, {})
        if r.source.type in ("store", "discord") and r.not_modified:
            # Preserve the previous error/backoff state during the cache interval.
            continue
        if r.source.type in ("store", "discord") and not r.not_modified:
            st["last_attempt"] = now
        if r.source.type == "discord" and r.cursor:
            st["discord_cursor"] = r.cursor
        if r.error:
            st["errors"] = st.get("errors", 0) + 1
        else:
            st.update(errors=0, last_ok=now)
            if r.etag:
                st["etag"] = r.etag
            if r.last_modified:
                st["last_modified"] = r.last_modified
        for e in r.entries:
            deals.append(make_deal(e, r.source, now))
    if results and all(r.error for r in results):
        print_report(results, {}, Counter(), [], hist)
        print("[ERROR] все источники недоступны")
        return 1

    knowledge = None if dry else weight_knowledge.Knowledge(DATA / weight_knowledge.FILE, now)
    weights = None if dry else weight_lookup.Lookup(knowledge)
    edits = None if dry else weight_edits.Registry(DATA / weight_edits.FILE,now)
    if edits:
        for record in edits.pending():weights.request(record['product'])
    for d in deals:
        if knowledge: knowledge.remember(d)
    ledger = None if dry else offer_audit.Ledger(DATA / offer_audit.FILE, now, RULES_VERSION, redact=redact)
    if ledger: ledger.doc['runtime']=runtime
    audit = (lambda *args: None) if ledger is None else ledger.record_redacted
    for d in deals:
        audit(d, 'not_evaluated', 'seen in feed; assessment not reached')

    # дубли одной и той же записи из разных лент/запросов одного источника
    uniq = {}
    for d in deals:
        if (d['id'], d['price']) in uniq:
            audit(d, 'duplicate_in_batch', 'same listing id and price; another feed retained')
        else:
            uniq[(d['id'], d['price'])] = d
    deals = list(uniq.values())
    if ledger: ledger.flush()

    ss = (lambda s: None) if dry else (lambda s: (trim_state(s, now, cfg), checkpoint_store.save(s, hist)))
    sh = lambda h: None  # Both parts are already committed by the same atomic checkpoint.
    stats, per_src, waiting, fatal = Counter(), {}, [], False
    def verify_product(url):
        entry = S.fetch_market_product(url)
        if entry:
            source = S.Source("market-check", market_prices.shop(url), url,
                              type="store", trust="merchant", allow_undated=True)
            return make_deal(entry, source, now)
        return None
    prices = price_db.Database(price_db.GitShards(DATA / "price_db"),now)
    market = market_prices.MarketPrices(state, now, verifier=verify_product,
                                      discoverer=market_search.discover)
    try:
        stats, per_src, waiting, fatal = process(deals, state, hist, now, cfg, tg_send, dry, ss, sh,
                                               market=market, weight_reader=weights, audit=audit, post_observer=edits.observe if edits else None, prices=prices)
        if not dry:
            verification.run([*state.get('pending',{}).values(),*deals],state,market,now,prices=prices,weights=weights,classify=classify)
        if edits:edits.apply_ready(weights,os.getenv("TG_BOT_TOKEN"))
    finally:
        if not dry:prices.flush()
        if weights: weights.close()
        if ledger: ledger.flush(final=True)
        ss(state)
        sh(hist)
    print_report(results, per_src, stats, waiting, hist)
    return 1 if fatal else 0


def smoke():
    """Проверка всех источников (включая отключённые): статус, тип, число записей, свежесть."""
    print("===== SMOKE TEST ИСТОЧНИКОВ (состояние и Telegram не затрагиваются) =====")
    print("Время теста (Ташкент, UTC+5):", datetime.now(ZoneInfo("Asia/Tashkent")).strftime("%Y-%m-%d %H:%M:%S"))
    for s in S.SOURCES:
        if s.type == "reddit":
            try:
                creds = S.reddit_credentials()
            except S.ConfigError as ex:
                print(f"[{s.id}] КОНФИГ: {ex}")
                continue
            if creds is None:
                print(f"[{s.id}] пропущен: Reddit не настроен")
                continue
        r = S.fetch_one(s)
        newest = max((e["published_ts"] for e in r.entries if e["published_ts"]), default=None)
        age = f"{(time.time() - newest) / 3600:.1f} ч назад" if newest else "нет дат"
        flag = "OK " if (r.status == 200 and r.entries and not r.error) else "FAIL"
        print(f"{flag} [{s.id}] enabled={s.enabled} HTTP {r.status} | {r.content_type[:40]} | записей {len(r.entries)}"
              f" | свежайшая {age} | {r.seconds:.1f} с" + (f" | {redact(r.error)}" if r.error else ""))
        for e in r.entries[:2]:
            print("      ·", e["title"][:100])
    return 0


if __name__ == "__main__":
    sys.exit(main())
