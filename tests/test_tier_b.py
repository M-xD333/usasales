import copy
import json
import pytest
import tier_b as T
from test_bot import NOW
from test_discount_basis import offer


def deal(source='sd-hot',price=100):
    d=offer('Samsung 990 PRO 1TB SSD $100','unvetted')
    d.update(source_id=source,price=price)
    return d


def info(level='E0',threshold=False):
    return {'basis':{'level':level},'_threshold_ok':threshold}


def test_corrob_independent_family_not_sd_feeds():
    p=T.Policy(T.empty(),NOW)
    d=deal();p.observe(d);p.observe(deal('sd-q-ssd'))
    assert p.choose(d,info(),{})[0] is None
    p.observe(deal('techbargains',100.9))
    assert p.choose(d,info(),{})[0]=='b'
    assert p.choose(deal(price=110),info(),{})[0] is None


def test_history_low_n1_and_three_hour_twelve_day_caps():
    # Owner decision 2026-12-17: caps apply to b/c only; rule c has its own 3/day share.
    p=T.Policy(T.empty(),NOW);d=deal()
    assert p.choose(d,info(),{'n':1,'min':100})[0]=='c'
    for i in range(3):
        d['id']=str(i);assert p.choose(d,info(),{'n':1,'min':100})[0]=='c';p.reserve(d,'c')
    assert p.choose(deal('techbargains'),info(),{'n':1,'min':100}) == (None,'tier_b: дневной лимит правила c')
    assert p.choose(deal('techbargains'),info(threshold=True),{})[0]=='a'
    for i in range(9):
        d.update(source_id='family'+str(i),id=str(i+3));p.reserve(d,'b')
    assert p.choose(deal('new-family'),info(),{'n':1,'min':100}) == (None,'tier_b: общий дневной лимит')
    assert T.Policy(p.state,NOW+86401).choose(deal(),info(),{'n':1,'min':100})[0]=='c'


def test_real_discount_rule_a_is_never_blocked_by_b_c_quota():
    p=T.Policy(T.empty(),NOW)
    for i in range(12):
        d=deal('techbargains');d['id']=str(i);p.reserve(d,'c' if i<3 else 'b')
    for i in range(20):
        d=deal();d['id']='a'+str(i)
        assert p.choose(d,info(threshold=True),{})==('a','tier_b: правило a');p.published_offer(p.reserve(d,'a'))
    T.validate(p.state)
    for i in range(T.A_CEILING):
        d=deal('fam'+str(i%40));d['id']='x'+str(i)
        if len(p.state['reservations'])<T.A_CEILING:p.published_offer(p.reserve(d,'a'))
    assert p.choose(deal(),info(threshold=True),{})[0] is None
    T.validate(p.state)


def test_bad_rate_hold_restart_merge_and_half_cap_recovery():
    p=T.Policy(T.empty(),NOW);d=deal()
    for i in range(10):
        d['id']=str(i);rid=p.reserve(d,'a');p.published_offer(rid)
    p.now+=1;p.audit(d,{'basis':{'level':'C'}},{})
    assert len(p.state['families']['slickdeals']['scores'])==10
    assert p.choose(d,info(threshold=True),{})[0] is None
    restarted=T.Policy(json.loads(json.dumps(p.state)),NOW+2)
    assert restarted.choose(d,info(threshold=True),{})[0] is None
    merged=T.merge(p.state,restarted.state,NOW+2);T.validate(merged)
    retry=T.Policy(merged,NOW+7*86400+2)
    assert retry.choose(d,info(threshold=True),{})[0]=='a'
    assert retry.state['families']['slickdeals']['retry']
    retry.reserve(d,'a');assert retry.choose(d,info(threshold=True),{})[0] is None


def test_extreme_and_contradiction_never_rescued_by_history():
    p=T.Policy(T.empty(),NOW);d=deal()
    for evidence in [dict(info('C'),extreme_claim=False),dict(info(),extreme_claim=True)]:
        assert p.choose(d,evidence,{'n':1,'min':100})[0] is None


def test_key_variant_and_condition_safety():
    d=deal();key=T.product_key(d)
    for text in ['Samsung 990 PRO 2TB SSD','Samsung 990 PRO 1TB SSD white']:
        other=dict(d,title=text,name=text);assert T.product_key(other)!=key
    assert T.product_key(dict(d,cond='Used'))!=key


def test_size_cap_and_restart_schema():
    p=T.Policy(T.empty(),NOW)
    for i in range(1500):
        d=deal();d.update(asin=None,product_meta={},title='SSD model '+str(i),name='SSD model '+str(i))
        p.observe(d)
    assert len(p.state['seen'])<=1200
    assert len(json.dumps(p.state).encode())<=T.MAX_BYTES
    assert T.validate(json.loads(json.dumps(p.state)))==p.state
    with pytest.raises(ValueError):T.validate({'version':1})


def test_checkpoint_load_merge_and_real_process_ledger(tmp_path):
    import bot,checkpoints as C,state_merge,offer_audit as A
    from unittest.mock import Mock
    from test_bot import cfg
    d=deal();d.update(original=200,original_kind='was')
    state={'pending':{},'posted':{},'processed':{},'review':[]}
    ledger=A.Ledger(tmp_path/A.FILE,NOW,bot.RULES_VERSION)
    bot.process([d],state,{},NOW,cfg(),Mock(),audit=ledger.record_redacted)
    ledger.flush(final=True)
    assert any(r.get('tier_b_rule')=='a' and r['decision']=='published' for r in A.decode(ledger.path.read_bytes())['rows'])
    C.validate_state(state)
    store=C.Store(tmp_path/'state');store.save(state,{})
    loaded,_=store.load();assert loaded['tier_b']==state['tier_b']
    merged=state_merge.merge_state(state,loaded)
    assert merged['publication_history']==state['publication_history']
    assert merged['tier_b']['reservations']


def test_retry_half_daily_cap_counts_its_family_not_other_publishers():
    p=T.Policy(T.empty(),NOW);d=deal()
    p.state['families']['slickdeals']={'scores':[],'hold_until':NOW-1,'retry':True,'updated_at':NOW}
    for i in range(6):
        other=deal('other-family-'+str(i));other['id']=str(i);p.reserve(other,'a')
    assert p.choose(d,info(threshold=True),{})[0]=='a'
