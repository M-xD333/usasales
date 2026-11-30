"""All values/receipts below reuse existing isolated test fixtures, never live posts."""
import ast
import copy
import hashlib
from pathlib import Path
from unittest.mock import Mock
import pytest
import bot
import product_weight as W
import weight_policy as P
import weight_edits as E
import weight_knowledge as K
from test_package_weight import fields,deal,NOW
from test_weight_edits import registry,TEXT
from test_bestbuy_aggregator import candidate,run


def test_owner_gates_block_environment_and_preview(monkeypatch,tmp_path):
    assert P.read()=={'o5_owner_approved':False,'late_edit_owner_approved':False}
    monkeypatch.setenv('WEIGHT_ESTIMATES','1');monkeypatch.setenv('LATE_WEIGHT_EDITS','on')
    monkeypatch.setattr(E,'settings',lambda:{'mode':'on','public_preview_verified':True})
    assert not P.estimates_enabled() and E.mode()=='off'
    assert W.display_deal({'cat':'case'})=='не указан'
    r=registry(tmp_path);lookup=Mock();lookup.get.return_value=fields('1 kg');session=Mock()
    assert r.apply_ready(lookup,'secret',session,selected='canary',preflight=lambda _:True)==[]
    session.post.assert_not_called();lookup.get.assert_not_called()


def test_invalid_policy_never_grants_approval(monkeypatch,tmp_path):
    path=tmp_path/'policy.json';monkeypatch.setattr(P,'PATH',path);monkeypatch.setenv('WEIGHT_ESTIMATES','1')
    for text in ('[]','null','not json','{"o5_owner_approved":"true"}'):
        path.write_text(text);assert not P.estimates_enabled() and not P.late_edits_approved()


def test_upc_untyped_weight_cannot_enter_runtime_cache(tmp_path):
    # Same untyped provider field/value as the existing UPC probe fixture.
    d=deal();W.apply(d,{'provider_weight':'1 lb','unit_mass_kg':W.kilograms('1 lb')})
    assert not W.status(d)['found'] and W.display_deal(d)=='не указан'
    knowledge=K.Knowledge(tmp_path/K.FILE,NOW);knowledge.remember(d)
    assert knowledge.lookup(d)=={} and knowledge.doc['rows']=={}
    for name in ('bot.py','weight_lookup.py','weight_knowledge.py','product_weight.py'):
        tree=ast.parse(Path(name).read_text())
        imports=[n.module or '' for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)]
        imports += [a.name for n in ast.walk(tree) if isinstance(n,ast.Import) for a in n.names]
        assert not any('upc_free_probe' in n for n in imports)
        assert 'api.upcitemdb.com' not in Path(name).read_text()


def test_bestbuy_unavailable_label_does_not_guess_network_or_history():
    stats,sender=run(candidate());assert stats['опубликовано']==1
    message=sender.call_args.args[0]
    assert 'Цена из агрегатора, не проверена на странице Best Buy' in message
    assert 'HTTP 403' not in message and 'ReadTimeout' not in message and '0/2' not in message
    assert 'Вес: не указан' in message


@pytest.mark.parametrize('kind,expected',[
 ('pkg','1 кг (с упаковкой)'),('net','0.5 кг (без упаковки)'),
 ('estimate','≈ 0.05-0.3 кг (оценка по категории)'),
 ('sum','≈ сумма: 1.5 кг (комплектующие)'),('unknown','не указан')])
def test_weight_display_kinds_are_exclusive(monkeypatch,kind,expected):
    # Mock approval only to exercise the estimate formatter. Actual config stays locked.
    monkeypatch.setattr(P,'read',lambda:{'o5_owner_approved':True});monkeypatch.setenv('WEIGHT_ESTIMATES','1')
    d=deal()
    if kind=='pkg':W.apply(d,fields('1 kg','500 g'))
    if kind=='net':W.apply(d,fields(net='500 g'))
    if kind=='unknown':d['cat']='other'
    if kind=='sum':d.update(cat='combo',weight_components=[fields(net='1 kg'),fields(net='500 g')])
    actual=W.display_deal(d);assert actual==expected
    info=bot.assess(d,{'n':0,'median':None},__import__('test_regressions').cfg(),NOW)[1]
    message=bot.build_message(d,info);assert message.count('⚖️ Вес:')==1
    assert '⚖️ Вес: '+expected in message


@pytest.mark.parametrize('age,expected',[(E.WINDOW-1,1),(E.WINDOW,0),(E.WINDOW+1,0),(-1,0)])
def test_canary_24_hour_window_strict(monkeypatch,tmp_path,age,expected):
    monkeypatch.setattr(P,'late_edits_approved',lambda:True)
    saved=registry(tmp_path);clock=lambda:NOW+age
    r=E.Registry(saved.path,NOW+age,clock=clock)
    session=Mock();session.post.return_value.status_code=200;session.post.return_value.json.return_value={'ok':True}
    lookup=Mock();lookup.get.return_value=fields('1 kg')
    r.apply_ready(lookup,'secret',session,selected='canary',preflight=lambda _:True)
    assert session.post.call_count==expected
    r.apply_ready(lookup,'secret',session,selected='canary',preflight=lambda _:True)
    assert session.post.call_count==expected


def test_preflight_crossing_deadline_prevents_attempt(monkeypatch,tmp_path):
    monkeypatch.setattr(P,'late_edits_approved',lambda:True)
    saved=registry(tmp_path);clock=[NOW+E.WINDOW-1]
    r=E.Registry(saved.path,clock[0],clock=lambda:clock[0]);lookup=Mock();lookup.get.return_value=fields('1 kg');session=Mock()
    def preflight(_):clock[0]=NOW+E.WINDOW;return True
    r.apply_ready(lookup,'secret',session,selected='canary',preflight=preflight)
    session.post.assert_not_called();assert not r.doc['canary_done']


def test_edit_requires_valid_measured_provenance(tmp_path):
    row=registry(tmp_path).pending()[0]
    assert E.replacement(row,{'weight_pkg_kg':1}) is None
    invalid=fields('1 kg');invalid['weight_pkg_provenance']['ts']='unknown'
    assert E.replacement(row,invalid) is None
    assert E.replacement(row,{'provider_weight':'1 lb'}) is None


def test_edit_changes_exact_weight_line_not_title_price_or_link(tmp_path):
    row=copy.deepcopy(registry(tmp_path).pending()[0]);old=E.weight_line(TEXT)
    row['payload']=TEXT.replace('Pixel 10 Pro','Pixel 10 Pro '+old)
    row['hash']=hashlib.sha256(row['payload'].encode()).hexdigest()
    new=E.replacement(row,fields('1 kg'));assert new is not None
    before=row['payload'].splitlines();after=new.splitlines()
    changed=[i for i,(a,b) in enumerate(zip(before,after)) if a!=b]
    assert len(changed)==1 and before[changed[0]].startswith('⚖️ Вес:')
    assert before[0]==after[0] and before[1]==after[1] and before[-1]==after[-1]
    row['payload'] += ' changed';assert E.replacement(row,fields('1 kg')) is None


def test_locked_o5_does_not_request_category_estimates(monkeypatch):
    import weight_lookup
    monkeypatch.setenv('WEIGHT_ESTIMATES','1')
    knowledge=Mock();knowledge.lookup.return_value={}
    lookup=weight_lookup.Lookup(knowledge=knowledge)
    result=lookup.get(deal());assert result.get('weight_estimate_range_kg') is None
    knowledge.estimate.assert_not_called()


def test_stale_cycle_timestamp_cannot_extend_real_24_hour_window(monkeypatch,tmp_path):
    monkeypatch.setattr(P,'late_edits_approved',lambda:True)
    saved=registry(tmp_path)
    monkeypatch.setattr(E.time,'time',lambda:NOW+E.WINDOW)
    # main passes its earlier cycle timestamp; actual wall clock must control expiry.
    r=E.Registry(saved.path,NOW+E.WINDOW-1)
    lookup=Mock();lookup.get.return_value=fields('1 kg');session=Mock()
    r.apply_ready(lookup,'secret',session,selected='canary',preflight=lambda _:True)
    session.post.assert_not_called();lookup.get.assert_not_called()
