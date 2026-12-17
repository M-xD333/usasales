"""Best Buy Products API adapter and new Amazon catalog sources.

The payload below is synthetic: field names follow the official documentation
(https://bestbuyapis.github.io/api-documentation/), no real API response was
available without a key. Replace with a captured response after the first run.
"""
import json
from unittest.mock import Mock

import requests

import bestbuy_api as B
import bot
import sources
from test_bot import NOW

KEY = 'secret-test-key-123'
GOOD = {'sku': 6614151, 'name': 'ASUS - TUF Gaming B850M-PLUS (Socket AM5) AMD B850 Micro ATX DDR5 Motherboard',
        'salePrice': 129.99, 'regularPrice': 189.99, 'onSale': True,
        'url': 'https://www.bestbuy.com/site/asus-tuf-gaming-b850m-plus/6614151.p?skuId=6614151',
        'image': 'https://pisces.bbystatic.com/image2/BestBuy_US/images/products/6614/6614151_sd.jpg',
        'upc': '197105726839', 'modelNumber': 'TUF GAMING B850M-PLUS', 'manufacturer': 'ASUS',
        'onlineAvailability': True, 'condition': 'New', 'priceRestriction': None, 'freeShipping': True}


def payload(*items):
    return {'from': 1, 'to': len(items), 'total': len(items), 'products': list(items)}


def response(status=200, body=None):
    r = Mock(status_code=status)
    r.json.return_value = body if body is not None else payload(GOOD)
    return r


def test_no_key_means_no_request_and_sources_inactive():
    session = Mock()
    out = B.fetch('motherboard', key='', session=session)
    assert out['enabled'] is False and out['entries'] == []
    session.get.assert_not_called()
    ids = {s.id for s in sources.active_sources({})}
    assert not any(i.startswith('bestbuy-') for i in ids)
    ids = {s.id for s in sources.active_sources({'BESTBUY_API_KEY': KEY})}
    assert {'bestbuy-motherboard', 'bestbuy-graphics-card'} <= ids


def test_query_is_on_sale_keyword_search_sorted_by_saving():
    session = Mock(); session.get.return_value = response()
    B.fetch('graphics card', key=KEY, session=session)
    url, kw = session.get.call_args[0][0], session.get.call_args[1]
    assert url == 'https://api.bestbuy.com/v1/products(search=graphics&search=card&onSale=true)'
    assert kw['params']['apiKey'] == KEY and kw['params']['sort'] == 'percentSavings.dsc'
    assert kw['allow_redirects'] is False


def test_normalize_uses_best_buy_own_prices_and_strict_url():
    out = B.normalize(payload(GOOD))
    [e] = out['entries']
    assert e['store_price'] == 129.99 and e['store_original'] == 189.99
    assert e['url'] == 'https://www.bestbuy.com/site/asus-tuf-gaming-b850m-plus/6614151.p?skuId=6614151'
    assert e['item_id'] == 'bestbuy:6614151'
    meta = e['product_meta']
    assert meta['seller'] == 'Best Buy' and meta['gtins'] == ['197105726839'] and meta['shipping'] == 0
    assert e['image_url'].startswith('https://pisces.bbystatic.com/')


def test_hidden_offline_used_or_unclear_items_are_skipped_not_guessed():
    bad = [dict(GOOD, priceRestriction='ICR'), dict(GOOD, onlineAvailability=False),
           dict(GOOD, condition='Refurbished'), dict(GOOD, url='https://api.bestbuy.com/click/-/6614151/pdp'),
           dict(GOOD, url='https://www.bestbuy.com/site/reviews/x/6614151.p'), dict(GOOD, salePrice=None),
           dict(GOOD, salePrice='129.99')]
    out = B.normalize(payload(*bad))
    assert out['entries'] == []
    assert set(out['notes']) == {'price_hidden_until_cart', 'not_available_online', 'not_new',
                                 'no_strict_product_url', 'no_price'}


def test_regular_price_not_above_sale_is_not_a_discount():
    [e] = B.normalize(payload(dict(GOOD, regularPrice=129.99)))['entries']
    assert e['store_original'] is None


def test_errors_never_leak_the_key():
    session = Mock()
    session.get.side_effect = requests.ConnectionError('https://api.bestbuy.com/v1/products?apiKey=' + KEY)
    out = B.fetch('motherboard', key=KEY, session=session)
    assert KEY not in json.dumps(out)
    session.get.side_effect = None; session.get.return_value = response(403)
    out = B.fetch('motherboard', key=KEY, session=session)
    assert out['notes'] == ['HTTP 403'] and KEY not in json.dumps(out)
    bad = response(); bad.json.side_effect = ValueError('bad'); session.get.return_value = bad
    assert B.fetch('motherboard', key=KEY, session=session)['notes'] == ['invalid JSON response']


def test_fetch_store_dispatches_to_api_and_reports_without_key(monkeypatch):
    monkeypatch.setenv('BESTBUY_API_KEY', KEY)
    source = next(s for s in sources.SOURCES if s.id == 'bestbuy-motherboard')
    session = Mock(); session.get.return_value = response()
    res = sources.fetch_store(source, {}, session=session)
    assert res.status == 200 and not res.error and len(res.entries) == 1
    session.get.return_value = response(429)
    res = sources.fetch_store(source, {}, session=session)
    assert res.error == 'Best Buy API: HTTP 429' and KEY not in res.error


def test_best_buy_entry_becomes_store_deal_with_category_and_direct_link():
    source = next(s for s in sources.SOURCES if s.id == 'bestbuy-motherboard')
    [e] = B.normalize(payload(GOOD))['entries']
    d = bot.make_deal(e, source, NOW)
    assert d['cat'] == 'mobo' and d['price'] == 129.99 and d['original'] == 189.99
    assert d['trust'] == 'merchant' and d['store'] == 'Best Buy'
    assert d['url'].startswith('https://www.bestbuy.com/site/')


def test_new_amazon_catalogs_use_proven_search_format_and_spread_polls():
    new = [s for s in sources.SOURCES if s.id in {'amazon-cases', 'amazon-coolers', 'amazon-motherboards',
                                                  'amazon-gpu', 'amazon-ram', 'amazon-ssd', 'amazon-psu'}]
    assert len(new) == 7
    for s in new:
        assert s.type == 'store' and s.trust == 'merchant' and s.enabled
        assert s.url.startswith('https://www.amazon.com/s?k=')
    assert len({s.id for s in sources.SOURCES}) == len(sources.SOURCES)


def test_store_poll_interval_has_stable_per_source_offset(monkeypatch):
    calls = []
    session = Mock(); session.get.side_effect = lambda *a, **k: calls.append(1) or Mock(status_code=503, headers={}, text='')
    s = next(x for x in sources.SOURCES if x.id == 'amazon-cases')
    import time as T
    now = T.time()
    assert sources.fetch_store(s, {'last_attempt': now - 899}, session=session).not_modified
    assert not calls
    assert not sources.fetch_store(s, {'last_attempt': now - 1081}, session=session).not_modified
    assert calls
