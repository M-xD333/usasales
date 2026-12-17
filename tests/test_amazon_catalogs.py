"""Amazon category catalogs added after the competitor comparison (2026-12-17)."""
import time
from unittest.mock import Mock

import bot
import direct_stores as D
import sources
from test_bot import NOW

NEW = {'amazon-cases', 'amazon-coolers', 'amazon-motherboards', 'amazon-gpu', 'amazon-cpu', 'amazon-ram',
       'amazon-ssd', 'amazon-psu', 'amazon-monitors', 'amazon-mice', 'amazon-keyboards', 'amazon-headsets'}


def test_new_amazon_catalogs_use_proven_search_format():
    found = {s.id: s for s in sources.SOURCES if s.id in NEW}
    assert set(found) == NEW
    for s in found.values():
        assert s.type == 'store' and s.trust == 'merchant' and s.enabled and s.allow_undated
        assert s.url.startswith('https://www.amazon.com/s?k=')
    assert NEW <= {s.id for s in sources.active_sources({})}
    assert len({s.id for s in sources.SOURCES}) == len(sources.SOURCES)


def test_case_card_becomes_merchant_deal_with_seller_was_price():
    html = '''<div data-component-type="s-search-result" data-asin="B0CASE1234">
      <h2>NZXT H5 Flow (2024) Compact ATX Mid-Tower PC Gaming Case</h2>
      <span class="a-price"><span class="a-offscreen">$69.99</span></span>
      <span class="a-price a-text-price"><span class="a-offscreen">$99.99</span></span></div>'''
    source = next(s for s in sources.SOURCES if s.id == 'amazon-cases')
    [e] = D.parse_catalog(html, source.url)
    d = bot.make_deal(e, source, NOW)
    assert d['cat'] == 'case' and d['price'] == 69.99 and d['original'] == 99.99
    assert d['trust'] == 'merchant' and d['url'] == 'https://www.amazon.com/dp/B0CASE1234'


def test_store_poll_interval_has_stable_per_source_offset():
    calls = []
    session = Mock()
    session.get.side_effect = lambda *a, **k: calls.append(1) or Mock(status_code=503, headers={}, text='')
    s = next(x for x in sources.SOURCES if x.id == 'amazon-cases')
    now = time.time()
    assert sources.fetch_store(s, {'last_attempt': now - 899}, session=session).not_modified
    assert not calls
    assert not sources.fetch_store(s, {'last_attempt': now - 1081}, session=session).not_modified
    assert calls
