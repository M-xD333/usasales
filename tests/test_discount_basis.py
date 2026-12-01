"""Synthetic unit fixtures only; no Telegram/store requests."""
import copy
import pytest
import bot
import discount_basis as B
from test_regressions import approved

NOW = 1_800_000_000


def offer(title='SSD $100', trust='curated'):
    d = approved(title)
    d.update(trust=trust, published_ts=NOW-60)
    return d


def assess(d, n=0, median=None):
    return bot.assess(d, {'n': n, 'median': median, 'min': median}, bot.get_cfg(), NOW)


@pytest.mark.parametrize('trust', sorted(B.TRUSTED - {'merchant'}))
def test_e0_trusted_price_only(trust):
    d=offer(trust=trust)
    ok, info=assess(d)
    text=bot.build_message(d, info)
    assert ok and info['basis']['level']=='E0'
    assert '%' not in text and 'не подтвержден' not in text
    assert info['status']=='insufficient_data'


def test_e1_claim_and_provenance():
    d=offer('SSD $100 (was $200)')
    ok, info=assess(d)
    assert ok and info['basis']['level']=='E1'
    assert 'по заявлению агрегатора, магазином не проверено' in bot.build_message(d,info)
    assert set(('source','source_kind','observed_at','text_span')) <= info['facts']['seller_was'].keys()


@pytest.mark.parametrize('trust', ['curated','unvetted'])
def test_contradicted_claim_never_displays_percent(trust):
    d=offer('SSD $100 (was $1000)',trust)
    ok, info=assess(d,3,200)
    assert ok == (trust=='curated')
    assert info['basis']['level']=='C'
    assert '%' not in bot.build_message(d,info)


@pytest.mark.parametrize('n',[0,1,2])
def test_small_history_no_claim(n):
    d=offer(); _,info=assess(d,n,200)
    text=bot.build_message(d,info)
    assert 'медиан' not in text and 'Минимум' not in text


def test_history_n3_and_no_double_coupon():
    d=offer('SSD $100 with $20 coupon (was $200)')
    ok,info=assess(d,3,160)
    assert ok and d['price']==80 and info['basis']['saving']==80
    assert info['basis']['pct']==50
    assert info['basis']['level']=='E2'


@pytest.mark.parametrize('condition',['cashback','gift card','subscription','app-only','installment','trade-in'])
def test_conditional_benefits_have_no_unconditional_percent(condition):
    d=offer('SSD $100 (was $200) '+condition)
    _,info=assess(d)
    assert info['basis']['pct'] is None and '%' not in bot.build_message(d,info)


def test_partial_bundle_and_msrp():
    d=offer('SSD $100 (was $200)');d['cat']='combo'
    _,info=assess(d)
    assert info['basis']['pct'] is None and '%' not in bot.build_message(d,info)
    d=offer('GPU $100 (MSRP $1000)')
    _,info=assess(d)
    assert info['basis']['level']=='E0' and info['basis']['base_amount'] is None
    assert 'MSRP' in bot.build_message(d,info) and '%' not in bot.build_message(d,info)


@pytest.mark.parametrize('trust', ['unvetted',*sorted(B.TRUSTED)])
def test_extreme_policy(trust):
    d=offer('SSD $10 (was $100)',trust)
    ok,info=assess(d)
    assert ok == (trust in B.TRUSTED)
    if ok:assert 'Возможна ошибка цены' in bot.build_message(d,info)


@pytest.mark.parametrize('variant',['256GB-black-WiFi-New','128GB-blue-WiFi-New','128GB-black-Cellular-New','128GB-black-WiFi-Used',None])
def test_peer_exact_variants_and_unknown(variant):
    d=offer();d['_evidence_identity']='128GB-black-WiFi-New'
    quote={'evidence_identity':variant,'observed_at':NOW-60,'price':200,'shop':'amazon.com'}
    info=B.evaluate(d,{},NOW,peers=[quote])
    assert info['basis']['level']=='E0'
    assert not info['facts']['peer_quotes']


def test_peer_store_and_unknown_errors():
    d=offer();d['_evidence_identity']='exact-variant'
    quote={'evidence_identity':'exact-variant','observed_at':NOW-60,'price':200,'shop':'amazon.com'}
    assert B.evaluate(d,{},NOW,peers=[quote])['basis']['level']=='E3'
    page=dict(quote,price=100,was=150,url=d['url'])
    assert B.evaluate(d,{},NOW,store_page=page)['basis']['level']=='E4'
    for page in [None,{'error':'403'},{'error':'ReadTimeout'}]:
        assert B.evaluate(d,{},NOW,store_page=page)['basis']['level']=='E0'


def test_explicit_97_percent_is_extreme_even_without_was_amount():
    d=offer('SSD $10 (97% off)', 'unvetted')
    assert not assess(d)[0]
    d['trust']='curated'
    ok,info=assess(d)
    assert ok and info['extreme_claim']
    assert 'Возможна ошибка цены' in bot.build_message(d,info)


def test_audit_evidence_restart_merge_and_validation(tmp_path):
    import offer_audit as A
    d=offer();_,info=assess(d)
    log=A.Ledger(tmp_path/A.FILE,NOW,bot.RULES_VERSION)
    log.set_evidence(d,info);log.record(d,'queued','fixture');log.flush(final=True)
    loaded=A.decode(log.path.read_bytes())
    assert loaded['rows'][0]['discount_evidence']['basis']['level']=='E0'
    merged=A.decode(A.merge_bytes(log.path.read_bytes(),log.path.read_bytes(),now=NOW))
    assert merged['rows'][0]['discount_evidence']==loaded['rows'][0]['discount_evidence']
    bad=copy.deepcopy(loaded['rows'][0]['discount_evidence']);bad['basis']['level']='FAKE'
    with pytest.raises(ValueError):B.validate_evidence(bad)
