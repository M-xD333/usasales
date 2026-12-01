"""Local evidence, independent of publication eligibility. Never performs I/O.

MSRP is a manufacturer claim, never a market baseline. Missing evidence is E0,
not C. Monetary inputs are already final prices; coupons are not applied here.
"""
import re
import math
import hashlib
import json


def variant_signature(deal):
    text = deal.get('title', '').lower()
    return {'capacity': sorted(re.findall(r'\b\d+(?:\.\d+)?\s*(?:gb|tb)\b', text)),
            'color': sorted(set(re.findall(r'\b(?:black|white|blue|red|green|silver|gold|gray|grey|obsidian|porcelain|hazel|jade|moonstone|rose quartz)\b', text))),
            'network': sorted(set(re.findall(r'\b(?:wi[ -]?fi|cellular|lte|5g|unlocked)\b', text))),
            'condition': deal.get('cond', 'unknown')}


def exact_key(deal, identity=None):
    import market_prices
    identity = identity or market_prices.product_identity(deal)
    if not identity or deal.get('cat') == 'combo':
        return None
    return hashlib.sha256(json.dumps([identity, variant_signature(deal)], sort_keys=True).encode()).hexdigest()


def cached_inputs(market, deal, now, cache=None):
    """Read cache only. A network error never becomes a store-page fact."""
    import market_prices
    identity = market_prices.product_identity(deal)
    key = exact_key(deal, identity)
    peers = []
    page = None
    if not key or not market:
        return key, peers, page
    for q in market.state.get('quotes', {}).values():
        if identity not in q.get('keys', [q.get('key')]):
            continue
        other = {'title': q.get('title', ''), 'cond': 'New'}
        if exact_key(other, identity) != key:
            continue
        q = dict(q, evidence_identity=key)
        if market_prices.shop(deal.get('url')) == q.get('shop'):
            page = q
        else:
            peers.append(q)
    if cache:
        import background_verification as V
        rec=V.cached(cache,deal,now);raw=rec.get('product')
        if raw and exact_key(raw)==key and raw.get('cond')==deal.get('cond') and market_prices.purchase_conditions(raw)['eligible']:
            meta=raw.get('product_meta') or {}
            if meta.get('currency')=='USD':
                page={'evidence_identity':key,'price':raw['price'],'observed_at':rec['at'],
                      'url':raw['url'],'text_span':raw.get('title',''),
                      'was':raw.get('original') if raw.get('original_kind')!='MSRP' else None,
                      'msrp':raw.get('original_kind')=='MSRP'}
    return key, peers, page


def validate_evidence(value):
    if not isinstance(value, dict) or set(value) != {'facts', 'basis', 'status', 'extreme_claim'}:
        raise ValueError('invalid discount evidence')
    if len(json.dumps(value, allow_nan=False).encode()) > 12000:
        raise ValueError('discount evidence size limit')
    facts, basis = value['facts'], value['basis']
    if not isinstance(facts, dict) or set(facts) != {'current','seller_was','own_history','peer_quotes','store_page'}:
        raise ValueError('invalid discount facts')
    if not isinstance(basis, dict) or basis.get('level') not in {'E0','E1','E2','E3','E4','C'}:
        raise ValueError('invalid evidence level')
    if value['status'] not in {'supported','insufficient_data','contradictory_data'} or type(value['extreme_claim']) is not bool:
        raise ValueError('invalid evidence status')
    if not isinstance(facts['peer_quotes'], list) or len(facts['peer_quotes']) > 5:
        raise ValueError('invalid peer facts')
    for f in [facts[k] for k in ('current','seller_was','own_history','store_page')] + facts['peer_quotes']:
        if f is not None and (not isinstance(f, dict) or not isinstance(f.get('observed_at'), (int,float))
                              or any(not isinstance(f.get(k),str) or len(f[k]) > 512 for k in ('source','source_kind','text_span'))):
            raise ValueError('invalid fact provenance')
    return value

TRUSTED = frozenset(('curated', 'community', 'editorial', 'merchant'))
CONDITIONAL = re.compile(r'cashback|cash back|gift card|trade[ -]?in|subscri(?:ptions?|be)|installments?|app[ -]only|bill credits?|/(?:mo|month)\b', re.I)


def positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def fact(value, source, kind, at, span):
    return {'value': value, 'source': source, 'source_kind': kind,
            'observed_at': at, 'text_span': span[:500]}


def evaluate(deal, history, now, *, peers=(), store_page=None):
    price = deal['price']
    source = deal.get('source_id', '')
    span = deal.get('title', '')
    kind = 'store_page' if deal.get('price_origin') == 'store' else 'deal_feed'
    at = deal.get('fetched_ts') or deal.get('published_ts') or now
    original = deal.get('original')
    percent = re.search(r'\b(\d{1,2})\s*%\s*(?:off|discount)\b', span, re.I)
    if not positive(original) and percent and 0 < int(percent[1]) < 100:
        original = price / (1-int(percent[1])/100)
    seller_was = fact(original, source, kind, at, span) if positive(original) else None
    facts = {'current': fact(price, source, kind, at, span), 'seller_was': seller_was,
             'own_history': None, 'peer_quotes': [], 'store_page': None}
    basis = {'level': 'E0', 'pct': None, 'saving': None, 'base_kind': None,
             'base_amount': None, 'label_ru': '', 'contradictions': []}
    n, median = history.get('n', 0), history.get('median')
    if n >= 3 and positive(median):
        facts['own_history'] = fact({'n': n, 'median': median}, 'own_history',
                                   'own_history', history.get('observed_at', now), 'comparable observations')
    is_msrp = str(deal.get('original_kind', '')).upper() == 'MSRP'
    claimed_pct = (original-price)/original*100 if positive(original) and original > price else 0
    # A conservative contradiction rule needs actual comparable data, never missing pages.
    if not is_msrp and positive(original) and facts['own_history'] and original > 3*median:
        basis.update(level='C', contradictions=['claimed_was_gt_3x_own_median'],
                     label_ru='заявленная старая цена противоречит нашим данным')
    elif positive(original) and original > price and not is_msrp:
        basis.update(level='E1', base_kind='seller_claim', base_amount=original,
                     label_ru=f'−{claimed_pct:.0f}% по заявлению агрегатора, магазином не проверено')
    if basis['level'] != 'C' and facts['own_history'] and median > price:
        pct = (median-price)/median*100
        basis.update(level='E2', base_kind='own_history', base_amount=median,
                     label_ru=f'ниже медианы наших наблюдений на {pct:.0f}% (медиана ${median:,.2f}, {n} замеров)')
    # Callers provide cached, exact-variant quotes only; unknown identity is never inferred.
    identity = deal.get('_evidence_identity')
    if identity:
        for quote in list(peers)[:5]:
            if (quote.get('evidence_identity') == identity and positive(quote.get('price'))
                    and 0 <= now-quote.get('observed_at', 0) <= 900):
                facts['peer_quotes'].append(fact(quote['price'], quote.get('shop', ''), 'peer',
                                                quote['observed_at'], quote.get('title', '')))
    if basis['level'] != 'C' and facts['peer_quotes']:
        qs = facts['peer_quotes']
        base = min(q['value'] for q in qs)
        refs = ', '.join(f"в {q['source']} ${q['value']:,.2f} ({int((now-q['observed_at'])/60)} мин назад)" for q in qs[:3])
        basis.update(level='E3', base_kind='peer', base_amount=base, label_ru=refs)
    if store_page and abs(store_page.get('price',price)-price)>.01 and store_page.get('observed_at',0)<deal.get('fetched_ts',0):
        store_page=None  # An older cached page cannot disprove a newly observed hot price.
    if (store_page and identity and store_page.get('evidence_identity') == identity
            and positive(store_page.get('price')) and 0 <= now-store_page.get('observed_at', 0) <= 900):
        facts['store_page'] = fact(store_page, store_page.get('url', ''), 'store_page',
                                   store_page['observed_at'], store_page.get('text_span', ''))
        if abs(store_page['price']-price) > .01:
            basis.update(level='C', base_kind=None, base_amount=None,
                         contradictions=['cached_store_price_differs'],
                         label_ru='заявленная старая цена противоречит нашим данным')
        elif basis['level'] != 'C':
            was = store_page.get('was')
            if positive(was) and was > price and not store_page.get('msrp'):
                pct = (was-price)/was*100
                basis.update(level='E4', base_kind='store_page', base_amount=was,
                             label_ru=f'${price:,.2f} вместо ${was:,.2f} (−{pct:.0f}%) по данным магазина')
            elif basis['level'] == 'E0':
                basis.update(level='E4')
    import market_prices as M
    clean_span = M.condition_text(span)
    clean_span = re.sub(r'\b(?:no|without)\s+(?:a\s+)?trade[ -]?in(?:\s+(?:is\s+)?(?:required|needed|necessary))?', '', clean_span, flags=re.I)
    clean_span = re.sub(r'\btrade[ -]?in\s+(?:is\s+)?not\s+required\b', '', clean_span, flags=re.I)
    safe_percent = not (CONDITIONAL.search(clean_span) or set(deal.get('flags', [])) & {'cashback', 'membership', 'conditional_phone_price'})
    import product_weight as W
    if W.bundle(deal) and not deal.get('_bundle_fully_identified'):
        safe_percent = False
    base = basis['base_amount']
    if basis['level'] != 'C' and safe_percent and positive(base) and base > price:
        basis.update(pct=(base-price)/base*100, saving=base-price)
    elif not safe_percent:
        # Keep the underlying facts, but do not turn conditional benefits into a %.
        basis.update(pct=None, saving=None)
        if basis['level'] != 'C':
            basis['label_ru'] = ''
    if is_msrp and basis['level'] == 'E0':
        basis['msrp'] = original  # Explicit label only, never an E1/market baseline.
    return {'facts': facts, 'basis': basis, 'extreme_claim': claimed_pct > 85+1e-9,
            'status': 'contradictory_data' if basis['level'] == 'C' else
                      'supported' if basis['level'] != 'E0' else 'insufficient_data'}
