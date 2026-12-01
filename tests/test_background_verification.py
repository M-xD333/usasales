from pathlib import Path
import time
from unittest.mock import Mock,patch
import bot
import background_verification as V
import market_prices as M
import checkpoints as C
import state_merge
import store_links
from test_bot import NOW,cfg
from test_regressions import approved,state


def test_send_precedes_all_verification_network_and_unknown_is_not_c(tmp_path):
    events=tmp_path/'events'
    def verifier(url):
        with events.open('a') as f:f.write('verify\n')
        return None  # Represents 403 or timeout: never contradicted evidence.
    d=approved('SSD $100');s=state();market=M.MarketPrices(s,NOW,verifier=verifier)
    def send(*a,**kw):
        with events.open('a') as f:f.write('send\n')
    with patch.object(market,'prepare',side_effect=AssertionError('pre-send network')):
        bot.process([d],s,{},NOW,cfg(),send,market=market)
    assert events.read_text().splitlines()==['send']
    V.run([d],s,market,NOW,budget=.3)
    assert events.read_text().splitlines()[0]=='send'
    assert 'verify' in events.read_text()
    assert all(r['status']=='unknown' for r in s['verification_cache']['entries'].values())


def test_hanging_verifier_is_bounded_and_cache_restarts(tmp_path):
    d=approved('SSD $100');s=state()
    market=M.MarketPrices(s,NOW,verifier=lambda url:time.sleep(5))
    start=time.monotonic();V.run([d],s,market,NOW,budget=.1)
    assert time.monotonic()-start<.8
    assert V.cached(s['verification_cache'],d,NOW)['status']=='unknown'
    C.validate_state(s);store=C.Store(tmp_path);store.save(s,{})
    restored,_=store.load();assert restored['verification_cache']==s['verification_cache']
    assert state_merge.merge_state(s,restored)['verification_cache']==s['verification_cache']


def test_unresolved_link_is_queued_without_resolver_network():
    d=approved();d.update(url='https://slickdeals.net/f/opaque',store_candidates=[])
    send=Mock();s=state()
    with patch('store_links.resolve_store_url',side_effect=AssertionError('must not resolve over network')):
        bot.process([d],s,{},NOW,cfg(),send)
    send.assert_not_called();assert s['pending']


def test_bestbuy_only_real_site_product_paths():
    assert store_links.merchant_url('https://www.bestbuy.com/site/widget/1234567.p?skuId=1234567')
    for path in ('/site/reviews/1/B0EXAMPLE','/site/reviews/123.p','/site/widget','/product/widget/123.p','/site/%72eviews/123.p'):
        assert store_links.merchant_url('https://www.bestbuy.com'+path) is None


def test_cached_link_can_publish_without_http():
    d=approved();d.update(url='https://slickdeals.net/f/opaque',store_candidates=[])
    s=state();s['verification_cache']=V.empty()
    s['verification_cache']['entries'][V.key(d)]={'at':NOW,'status':'unknown','reason':'link_only','link':'https://www.amazon.com/dp/B012345678'}
    send=Mock()
    bot.process([d],s,{},NOW,cfg(),send)
    send.assert_called_once()


def test_cached_contradiction_older_than_fresh_offer_is_unknown():
    import discount_basis as B
    d=approved('SSD $100');d['_evidence_identity']='known';d['fetched_ts']=NOW
    old={'evidence_identity':'known','price':150,'observed_at':NOW-60,'url':d['url']}
    assert B.evaluate(d,{},NOW,store_page=old)['basis']['level']=='E0'


def test_invalid_optional_cache_preserves_delivery_facts():
    s=state();s['posted']={'known':123};s['verification_cache']={'broken':True}
    C.validate_state(s)
    assert s['posted']=={'known':123} and s['verification_cache']==V.empty()
    assert V.merge({'broken':True},V.empty(),NOW)==V.empty()
