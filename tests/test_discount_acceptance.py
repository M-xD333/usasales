"""Final owner-policy regressions. All offers/receipts are isolated fixtures."""
import copy
from unittest.mock import Mock
import pytest
import bot
import discount_basis as B
import offer_audit as A
import price_db as P
import tier_b as T
from test_bot import NOW,cfg
from test_discount_basis import offer,assess
from test_regressions import state


@pytest.mark.parametrize('trust',['curated','community','editorial','merchant','unvetted'])
@pytest.mark.parametrize('saving',[5,10])
def test_known_small_saving_never_rescued_by_trust_corrob_or_history(trust,saving):
    d=offer(f'SSD $100 (was ${100+saving})',trust)
    ok,info=assess(d)
    assert not ok and info['small_saving']
    policy=T.Policy(T.empty(),NOW)
    assert policy.choose(d,dict(info,_threshold_ok=True),{'n':1,'min':100})[0] is None


def test_shared_market_sale_is_not_mistaken_for_only_five_dollar_discount():
    d=offer('SSD $100 (was $150)')
    stats={'n':3,'median':150,'min':120,'cached_peers':[{'evidence_identity':'exact','observed_at':NOW,'price':105,'shop':'amazon.com'}]}
    d['_evidence_identity']='exact'
    ok,info=bot.assess(d,stats,cfg(),NOW)
    assert ok and not info.get('small_saving')


def test_cold_manufacturer_reference_is_not_a_market_baseline_or_percentage():
    d=offer('Corsair SSD $100 (MSRP $200)','merchant')
    ok,info=assess(d)
    assert ok and info['basis']['level']=='E0' and info['basis']['base_amount'] is None
    assert 'MSRP' in bot.build_message(d,info) and '%' not in bot.build_message(d,info)
    assert not assess(d,3,100)[0]  # Known ordinary market price defeats the reference signal.
    d=offer('Corsair SSD $95 (MSRP $100)','merchant');assert not assess(d)[0]


@pytest.mark.parametrize('trust',['curated','community','editorial'])
def test_contradiction_keeps_trusted_price_and_warning_without_percent(trust):
    d=offer('SSD $100 (was $1000)',trust)
    ok,info=assess(d,3,200)
    text=bot.build_message(d,info)
    assert ok and info['status']=='contradictory_data'
    assert '%' not in text and 'противоречит нашим данным' in text


def test_variant_price_history_never_crosses_capacity_color_connectivity_or_condition(tmp_path):
    d=offer('Google Pixel 10 Pro 256GB Obsidian Unlocked','curated')
    d.update(price=100,name=d['title'],cat='pixel')
    db=P.Database(P.GitShards(tmp_path),NOW);db.observe(d,kind='store_page')
    for title,condition in [('Google Pixel 10 Pro 128GB Obsidian Unlocked','New'),
                            ('Google Pixel 10 Pro 256GB Jade Unlocked','New'),
                            ('Google Pixel 10 Pro 256GB Obsidian Verizon','New'),
                            (d['title'],'Used')]:
        other=dict(d,title=title,name=title,cond=condition)
        assert db.stats(other)['n']==0


def test_neutral_store_confirmation_and_reservation_ids_do_not_collide():
    policy=T.Policy(T.empty(),NOW);d=offer('Samsung 990 PRO 1TB SSD $100','unvetted')
    one=policy.reserve(d,'a');policy.published_offer(one)
    other=dict(d,source_id='independent',ident='different-product')
    assert policy.reserve(other,'a')!=one
    policy.now+=1
    policy.audit(d,{'basis':{'level':'E4'},'facts':{'store_page':{'value':{'price':100}}}}, {})
    assert policy.results['neutral']==1


def test_repeated_audit_refresh_coalesces_without_losing_latest_provenance(tmp_path):
    path=tmp_path/A.FILE
    for i in range(12):
        d=offer('SSD $100');d['fetched_ts']=NOW+i
        _,info=bot.assess(d,{'n':0,'median':None},cfg(),NOW+i)
        ledger=A.Ledger(path,NOW+i,bot.RULES_VERSION)
        ledger.set_evidence(d,info);ledger.record(d,'queued','same reason');ledger.flush(final=True)
    rows=A.decode(path.read_bytes())['rows']
    assert len(rows)==1 and rows[0]['last_ts']==NOW+11
    assert rows[0]['discount_evidence']['facts']['current']['observed_at']==NOW+11


def test_unknown_phone_variant_is_stored_but_never_compared(tmp_path):
    d=offer('Google Pixel 10 Pro $100','unvetted');d.update(cat='pixel',name='Google Pixel 10 Pro')
    db=P.Database(P.GitShards(tmp_path),NOW)
    for i in range(3):
        db.now=NOW+i*86400;db.observe(d,kind='store_page')
    assert db.records and db.stats(d)['n']==0 and T.product_key(d) is None
    policy=T.Policy(T.empty(),NOW);policy.observe(d);policy.observe(dict(d,source_id='techbargains'))
    assert policy.choose(d,{'basis':{'level':'E0'}},{'n':1,'min':100})[0] is None


def test_same_store_event_through_direct_and_aggregator_urls_is_one_observation(tmp_path):
    d=offer('Samsung 990 PRO 1TB SSD $100');d['published_ts']=NOW
    db=P.Database(P.GitShards(tmp_path),NOW);db.observe(d)
    other=dict(d,source_id='other-family',url='https://slickdeals.net/f/offer',store='',store_candidates=[d['url']])
    db.observe(other)
    assert db.stats(d)['n']==1


def test_stale_and_undated_references_do_not_pollute_fresh_history(tmp_path):
    d=offer('Samsung 990 PRO 1TB SSD $100');d['published_ts']=NOW
    db=P.Database(P.GitShards(tmp_path),NOW)
    db.observe(dict(d,published_ts=NOW-181*86400,price=500))
    db.observe(dict(d,published_ts=None,price=600))
    assert db.records and db.stats(d)['n']==0


@pytest.mark.parametrize('cue',['Subscribe & Save','app only','cash back'])
def test_conditional_spelling_variants_do_not_produce_percent_or_mix_history(tmp_path,cue):
    d=offer('SSD $100 (was $200) '+cue)
    ok,info=assess(d);assert ok and '%' not in bot.build_message(d,info)
    db=P.Database(P.GitShards(tmp_path),NOW);db.observe(d)
    plain=offer('SSD $100 (was $200)')
    assert db.stats(plain)['n']==0
    import market_prices as M
    assert not M.purchase_conditions(d)['eligible']


@pytest.mark.parametrize('suffix',['/mo','/month','per month'])
def test_periodic_payment_is_not_the_product_cash_price(suffix):
    assert bot.parse_prices('Google Pixel 10 Pro $25'+suffix)['price'] is None
    d=offer('Google Pixel 10 Pro $25'+suffix)
    assert 'conditional_phone_price' in d['flags'] and not assess(d)[0]
    result=bot.parse_prices('SSD $500 or $25'+suffix)
    assert result['price']==500


@pytest.mark.parametrize('cue',['no subscription required','membership-free','without rebate required'])
def test_negated_conditions_preserve_real_cash_discount(cue):
    import market_prices as M
    d=offer('SSD $100 (was $200) '+cue)
    ok,info=assess(d)
    assert ok and info['basis']['pct']==50 and M.purchase_conditions(d)['eligible']
    assert 'нужна подписка' not in bot.build_message(d,info)


def test_generic_bundle_never_compared_with_its_component_or_prints_partial_percent(tmp_path):
    import market_prices as M
    d=offer('CPU and RAM bundle $100 (was $200)');d['cat']='cpu'
    d['product_meta']={'brand':'Intel','mpn':'CPU-123'}
    assert M.product_identity(d) is None
    ok,info=assess(d);text=bot.build_message(d,info)
    assert ok and '%' not in text and 'Цена комплекта' in text
    db=P.Database(P.GitShards(tmp_path),NOW);db.observe(d)
    single=dict(d,title='Intel CPU 123',name='Intel CPU 123')
    assert db.stats(single)['n']==0


def test_bad_seller_reference_does_not_discard_large_real_merchant_reduction():
    d=offer('Corsair SSD $100 (was $1000)','merchant')
    ok,info=assess(d,3,200)
    assert ok and info['basis']['level']=='C' and '%' not in bot.build_message(d,info)
    d['price']=195
    assert not assess(d,3,200)[0]


def test_queued_other_category_is_reclassified_without_new_feed():
    d=offer('Apple iPad Air M4 128GB Wi-Fi $500');d['cat']='other'
    s=state();s['pending']={bot.offer_queue.pkey(d):d};send=Mock()
    bot.process([],s,{},NOW,cfg(),send)
    send.assert_called_once();assert '[TABLET]' in send.call_args.args[0]


def test_stored_old_phone_flags_cannot_bypass_monthly_payment_guard():
    d=offer('Google Pixel 10 Pro $25/month');d.update(price=25,flags=[])
    assert not assess(d)[0]


def test_source_percent_in_product_name_does_not_leak_into_contradicted_post():
    d=offer('$100 | Samsung SSD (50% off) (was $1000)')
    ok,info=assess(d,3,200);text=bot.build_message(d,info)
    assert ok and '%' not in text and '$1,000' not in text and 'противоречит' in text


def test_currency_rounding_does_not_leak_ten_dollar_deals_or_reject_exact_threshold():
    d=offer('SSD $8.02 (was $18.02)')
    assert not assess(d)[0]
    d=offer('SSD $100 (30% off)','unvetted')
    assert assess(d)[0]
