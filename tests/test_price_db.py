import copy
import json
import pytest
import price_db as P
from test_tier_b import deal
from test_bot import NOW


def database(tmp_path,cap=P.MAX_BYTES):return P.Database(P.GitShards(tmp_path/'prices'),NOW,cap=cap)


def test_restart_distinct_events_dedup_and_three_observations(tmp_path):
    db=database(tmp_path);d=deal();d.update(price_origin='feed',published_ts=NOW)
    for source in ('sd-hot','sd-q-ssd','techbargains'):
        d['source_id']=source;db.observe(d)
    assert db.stats(d)['n']==1
    db.now+=86400;db.observe(d)
    assert db.stats(d)['n']==1  # replay of the original listing is not a new event
    for i in (1,2):
        db.now=NOW+i*86400;d['published_ts']=db.now;db.observe(d,kind='store_page')
    assert db.stats(d)['n']==2  # store/peer preferred; original feed is not a third real store check
    db.now=NOW+3*86400;db.observe(d,kind='store_page');assert db.stats(d)['n']==3
    db.flush();fresh=P.Database(db.storage,db.now)
    assert fresh.stats(d)==db.stats(d)


def test_thousand_repeats_write_at_most_two_files_per_day(tmp_path):
    db=database(tmp_path);d=deal();db.observe(d);db.flush()
    for _ in range(1000):db.observe(d);db.flush()
    assert db.writes==1
    d['price']=90;db.observe(d);db.flush();assert db.writes==2
    db.now+=86400;db.observe(d);db.flush();assert db.writes==3


def test_cap_eviction_and_variant_separation(tmp_path):
    db=database(tmp_path,cap=800)
    for i in range(12):
        d=deal();d.update(title='Samsung SSD '+str(i)+'TB',name='Samsung SSD '+str(i)+'TB')
        db.observe(d)
    db.flush()
    assert sum(p.stat().st_size for p in db.storage.root.glob('*/*.json'))<=800
    assert len(db.records)<12
    before=list(db.records.values());db.now+=181*86400;db.flush();assert not db.records
    assert not list(db.storage.root.glob('*/*.json'))


def test_weekly_compaction_preserves_real_event_prices_and_median(tmp_path):
    db=database(tmp_path);d=deal()
    for i in range(7):
        db.now=NOW+i*86400;d['price']=100+i*10;db.observe(d,kind='store_page')
    db.now=NOW+40*86400;db.flush()
    assert db.stats(d)['n']==7 and db.stats(d)['median']==130
    assert len(next(iter(db.records.values()))['points'])<=2


def test_merge_daily_lowest_and_restart_schema(tmp_path):
    a=database(tmp_path/'a');b=database(tmp_path/'b');d=deal()
    a.observe(d);d['price']=90;b.observe(d)
    ra=next(iter(a.records.values()));rb=next(iter(b.records.values()))
    merged=P.merge_record(ra,rb,NOW)
    assert merged['points'][0]['cents']==9000
    key=merged['key'];name=P.PREFIX+next(iter(P.shards(merged)))
    files=P.merge_files({name:P.encode(ra)},{name:P.encode(rb)},NOW)
    assert json.loads(files[name])==merged
    bad=copy.deepcopy(merged);bad['points'][0]['cents']=-1
    with pytest.raises(ValueError):P.validate(bad)


def test_failed_backend_disables_only_history(tmp_path):
    class Broken:
        def load_all(self):raise OSError('unavailable')
    db=P.Database(Broken(),NOW);db.observe(deal());db.flush()
    assert db.disabled and db.stats(deal())['n']==0


def test_process_uses_db_without_changing_legacy_history_and_dry_does_not_flush(tmp_path):
    import bot
    from unittest.mock import Mock
    from test_bot import cfg
    db=database(tmp_path);d=deal();d.update(trust='merchant',price_origin='store',original=None)
    d['price']=200
    for i in (3,2,1):db.observe(d,at=NOW-i*86400)
    d['price']=100
    send=Mock();state={'pending':{},'posted':{},'processed':{},'review':[]}
    bot.process([d],state,{},NOW,cfg(),send,prices=db)
    send.assert_called_once()
    assert 'медиан' in send.call_args.args[0]
    db2=database(tmp_path/'dry')
    bot.process([dict(d,trust='curated')],{'pending':{},'posted':{},'processed':{},'review':[]},{},NOW,cfg(),Mock(),prices=db2,dry=True)
    assert db2.writes==0 and not list(db2.storage.root.glob('*/*.json'))


def test_conditional_and_out_of_stock_prices_never_mix_into_regular_baseline(tmp_path):
    db=database(tmp_path);d=deal();db.observe(d,kind='store_page')
    conditional=dict(d,title=d['title']+' with trade-in',flags=['conditional_phone_price'],price=10)
    db.observe(conditional,kind='store_page')
    out=dict(d,product_meta={'in_stock':False},price=20);db.observe(out,kind='store_page')
    assert db.stats(d)['min']==100
    assert db.stats(conditional)['min']==10 and db.stats(out)['min']==20
