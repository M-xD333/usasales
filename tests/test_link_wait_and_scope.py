"""Dec 2026 queue diagnosis: curated offers waited for a direct link and aged out;
in-scope gadgets were 'other' while games/power tools consumed tier_b quota."""
import json
import pytest

import background_verification as V
import bot

SD = 'https://slickdeals.net/f/20546622-metal-gear?utm_source=rss'
CLICK = 'https://slickdeals.net/click?lno=6&u3=opaque'


def deal(n, reason='', ts=1000, cat='mouse'):
    return {'url': SD + str(n), 'discuss': SD + str(n), 'store_candidates': [CLICK + str(n)], 'name': 'Mouse %d' % n,
            'title': 'Mouse %d' % n, 'cat': cat, 'published_ts': ts, '_queue': {'status': 'queued', 'reason': reason}}


def test_link_waiting_offers_are_verified_first_newest_first():
    plain = [deal(i) for i in range(20)]
    old, new = deal(50, V.LINK_WAIT, ts=100), deal(51, V.LINK_WAIT, ts=900)
    targets = V.order_targets([*plain, old, new], V.empty(), 10_000)
    assert targets[:2] == [new, old]
    assert len(targets) == 22


def test_fresh_feed_copy_does_not_hide_link_wait_state():
    queued = deal(1, V.LINK_WAIT)
    fresh = dict(queued, _queue={})
    targets = V.order_targets([*[deal(i) for i in range(2, 12)], queued, fresh], V.empty(), 10_000)
    assert targets[0] is queued


def test_other_and_recently_checked_offers_are_still_skipped():
    waiting = deal(1, V.LINK_WAIT, cat='other')
    recent = deal(2, V.LINK_WAIT)
    cache = V.empty(); cache['entries'][V.key(recent)] = {'at': 9_900, 'status': 'unknown', 'reason': 'page_unavailable', 'link': None}
    assert V.order_targets([waiting, recent], cache, 10_000) == []


def test_post_send_check_follows_feed_click_links(monkeypatch, tmp_path):
    seen = []

    def resolve(url, candidates=(), discuss_url='', session=None, budget=15):
        seen.append(tuple(candidates)); return None
    monkeypatch.setattr(V.L, 'resolve_store_url', resolve)

    class Market:
        remaining = 8; deadline = None; state = {}; raw_verified = {}
        def prepare(self, deals): pass
        def compare(self, *a): pass
    V._worker(tmp_path / 'r.json', [deal(1, V.LINK_WAIT)], Market(), V.empty(), 10_000, 2)
    assert seen == [(CLICK + '1',)]
    entries = json.loads((tmp_path / 'r.json').read_text())['cache']['entries']
    assert [r['status'] for r in entries.values()] == ['unknown']  # unresolved link is unknown, never C


@pytest.mark.parametrize('title,cat', [
    ('Amazfit T-Rex 3 Smartwatch, 48mm, GPS $209.47', 'smartwatch'),
    ('65" Panasonic W85 Series QD-Mini LED 4K UHD Google TV (TN-65W85CPS) $499.99 + Free Shipping', 'tv'),
    ('Apple AirPods 5 with Active Noise Cancellation and Wireless Charging Case, Spatial Audio -$104 - Amazon', 'headset'),
    ('Hollyland LARK A2 Wireless Lavalier Microphone w/ AI Noise Cancellation (2TX + 1RX + Charging Case) $26.99', 'microphone'),
    ('Antec C6 Curve Air Tempered Glass ATX Mid-Tower Case: White $32, Black $38', 'case'),
    ('49" Samsung Odyssey G91SD Dual QHD 5120x1440 144Hz Curved OLED Monitor $750', 'monitor'),
    ('PlayStation 5 Pro Console $649', 'console'),
    ('PlayStation 5 Digital Edition $399', 'console'),
    ('Nintendo Switch 2 + Mario Kart World Bundle $499', 'console'),
    ('140W 4-Port GaN USB-C Charger w/ Foldable Plug $21', 'charger'),
    ('TP-Link Deco X55 AX3000 Mesh WiFi System 3-Pack $129', 'networking'),
    ('Ghost of Yotei Complete Edition (PlayStation 5) - $49.99', 'other'),
    ('Sonic Frontiers (PS5) $13 + Free S&H', 'other'),
    ('Borderlands 4 - PlayStation 5 or Xbox Series X - $19.97', 'other'),
    ('LEGO: City Undercover (Nintendo Switch Digital Download) $4.50', 'other'),
    ('KraftSense 14" 20V Electric Snow Shovel with 2x5.0Ah Batteries & Charger $132.99', 'other'),
    ('DEWALT 20V MAX Cordless Drill / Impact Driver Set w/ 2 Batteries, Charger $128', 'other'),
    ('Women Wedding Guest Dress Floral Mesh Mermaid Dress $17.15', 'other'),
    ('Apple AirPods Pro 3 charging case replacement $49', 'other'),
    ('Spigen phone case for iPhone 17 $12', 'other'),
])
def test_primary_product_scope(title, cat):
    assert bot.classify(title) == cat


def test_weight_prefetch_uses_link_resolved_by_previous_check():
    from test_regressions import approved, state, cfg, NOW
    d = approved(); d.update(url=SD + 'w', discuss=SD + 'w', store_candidates=[CLICK + 'w'])
    st = state(); st['verification_cache'] = V.empty()
    amazon = 'https://www.amazon.com/dp/B012345678'
    st['verification_cache']['entries'][V.key(d)] = {'at': NOW, 'status': 'unknown', 'reason': 'page_unavailable', 'link': amazon}

    class Reader:
        def __init__(self): self.urls = []
        def request(self, deal): self.urls.append(deal.get('url'))
        def cached(self, deal): return {'weight_missing_reason': 'lookup_pending_or_budget_exhausted'}
    reader = Reader()
    bot.process([d], st, {}, NOW, cfg(), lambda *a, **k: None, weight_reader=reader)
    assert reader.urls and reader.urls[0] == amazon
