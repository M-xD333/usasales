import pytest
from unittest.mock import Mock
import bot
import offer_audit as A
from test_bot import NOW, cfg
from test_discount_basis import offer, assess

@pytest.mark.parametrize('saving',[0,5,10,14])
@pytest.mark.parametrize('category',['ram','mouse','headset','charger'])
def test_direct_catalog_small_dollar_savings_never_publish(saving,category):
    d=offer('Corsair item $10', 'merchant')
    d.update(cat=category,original=10+saving,original_kind='was')
    ok,info=assess(d)
    assert not ok and not info['final']
    assert info.get('small_saving') or 'прямой каталог' in info['reason']


def test_percent_and_dollar_threshold_both_required_and_msrp_is_not_baseline():
    d=offer('Corsair SSD $195 (was $200)','merchant')
    assert not assess(d)[0]
    d=offer('Corsair SSD $100 (MSRP $200)','merchant')
    ok,info=assess(d)
    assert ok and info['basis']['base_amount'] is None
    assert 'MSRP' in bot.build_message(d,info) and '%' not in bot.build_message(d,info)
    assert not assess(d,3,100)[0]
    d=offer('Corsair SSD $100 (was $200)','merchant')
    assert assess(d)[0]
    d=offer('Corsair SSD $100','merchant')
    assert assess(d,3,200)[0]
    assert not assess(d,2,200)[0]


def test_hot_curated_offer_still_publishes_price_only():
    d=offer('Corsair SSD $100','curated')
    assert assess(d)[0]


def test_real_runtime_audit_wrapper_keeps_evidence_and_redacts(tmp_path):
    log=A.Ledger(tmp_path/A.FILE,NOW,bot.RULES_VERSION,redact=lambda t:t.replace('secret','[redacted]'))
    d=offer('SSD $100','curated');send=Mock()
    bot.process([d],{'pending':{},'posted':{},'processed':{},'review':[]},{},NOW,cfg(),send,audit=log.record_redacted)
    assert send.called
    log.flush(final=True)
    rows=A.decode(log.path.read_bytes())['rows']
    assert any(r['decision']=='published' and r['discount_evidence']['basis']['level']=='E0' for r in rows)
    log.record_redacted(d,'queued','secret')
    assert next(iter(log.pending.values()))['reason']=='[redacted]'
