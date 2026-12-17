"""One bounded post-publication verification phase; no schedules or sending.

Only this module starts store/peer/link network work after process() returns.
Failure means unknown. Checkpoint caches carry local inputs to the next pass.
"""
import copy
import hashlib
import json
import math
import multiprocessing as MP
import os
from pathlib import Path
import signal
import tempfile
import time
import store_links as L
import market_prices as M

MAX_BYTES=500_000
MAX_ENTRIES=64
BUDGET=8.0


def empty():return {'version':1,'entries':{},'cursor':'','cursor_at':0}


def local_link(deal):
    direct=L.unwrap(deal.get('url'))
    if direct:return direct
    candidates={L.unwrap(u) for u in deal.get('store_candidates',[])}-{None,''}
    return next(iter(candidates)) if len(candidates)==1 else None


LINK_WAIT='ждут прямой ссылки магазина'


def waiting_link(deal):
    return (deal.get('_queue') or {}).get('reason')==LINK_WAIT and not local_link(deal)


def key(deal):
    import discount_basis as B
    direct=local_link(deal)
    value=direct or json.dumps([deal.get('url'),deal.get('store_candidates',[]),deal.get('discuss')],sort_keys=True)
    return hashlib.sha256(json.dumps([value,deal.get('name'),B.variant_signature(deal)],sort_keys=True).encode()).hexdigest()


def validate(cache):
    if not isinstance(cache,dict) or cache.get('version')!=1 or not isinstance(cache.get('entries'),dict):raise ValueError('invalid verification cache')
    if len(cache['entries'])>MAX_ENTRIES or len(json.dumps(cache,allow_nan=False).encode())>MAX_BYTES:raise ValueError('verification cache cap')
    if not isinstance(cache.get('cursor',''),str) or len(cache.get('cursor','')) not in (0,64):raise ValueError('verification cursor')
    if not isinstance(cache.get('cursor_at',0),(int,float)) or not math.isfinite(cache.get('cursor_at',0)):raise ValueError('verification cursor time')
    for k,r in cache['entries'].items():
        if len(k)!=64 or not isinstance(r,dict) or not isinstance(r.get('at'),(int,float)) or not math.isfinite(r['at']):raise ValueError('verification record')
        if r.get('status') not in ('confirmed','unknown'):raise ValueError('verification status')
        if r.get('link') is not None and L.merchant_url(r['link'])!=r['link']:raise ValueError('verification link')
        if not isinstance(r.get('reason',''),str) or len(r.get('reason',''))>120:raise ValueError('verification reason')
        if 'product' in r:
            p=r['product']
            if not isinstance(p,dict) or len(json.dumps(p).encode())>16000:raise ValueError('verification product cap')
            import product_weight as W
            W.validate(p)
            if isinstance(p.get('product_meta'),dict):W.validate(p['product_meta'])
            if not M.number(p.get('price')) or p['price']<=0 or not L.merchant_url(p.get('url')):raise ValueError('verification price/product URL')
    return cache


def compact(cache,now):
    entries={k:v for k,v in cache['entries'].items() if now-v['at']<=86400}
    entries=dict(sorted(entries.items(),key=lambda kv:kv[1]['at'])[-MAX_ENTRIES:])
    while len(json.dumps(entries).encode())>MAX_BYTES-100 and entries:entries.pop(next(iter(entries)))
    return validate({'version':1,'entries':entries,'cursor':cache.get('cursor',''),'cursor_at':cache.get('cursor_at',0)})


def merge(a,b,now):
    try:validate(a)
    except (ValueError,TypeError):a=empty()
    try:validate(b)
    except (ValueError,TypeError):b=empty()
    latest=max((a,b),key=lambda c:c.get('cursor_at',0))
    return compact({'version':1,'entries':{k:copy.deepcopy(max((c['entries'][k] for c in (a,b) if k in c['entries']),key=lambda r:r['at'])) for k in a['entries'].keys()|b['entries'].keys()},
                    'cursor':latest.get('cursor',''),'cursor_at':latest.get('cursor_at',0)},now)


def cached(cache,deal,now):
    try:
        rec=cache.get('entries',{}).get(key(deal),{})
        return rec if 0<=now-rec.get('at',0)<=900 else {}
    except (AttributeError,ValueError,TypeError):return {}


def _worker(path,deals,market,cache,now,budget):
    deadline=time.monotonic()+budget
    def expired(*_):raise TimeoutError('post-check deadline')
    signal.signal(signal.SIGALRM,expired);signal.setitimer(signal.ITIMER_REAL,budget)
    market.deadline=deadline;market.remaining=min(market.remaining,8)
    def save():
        value={'cache':compact(cache,now),'market':market.state}
        data=json.dumps(value,allow_nan=False).encode()
        if len(data)>2_000_000:value['market']={};data=json.dumps(value).encode()
        tmp=str(path)+'.tmp';Path(tmp).write_bytes(data);os.replace(tmp,path)
    try:
        for deal in deals[:8]:
            if time.monotonic()>=deadline:break
            k=key(deal);rec={'at':now,'status':'unknown','reason':'page_unavailable','link':None}
            cache.update(cursor=k,cursor_at=now)
            cache['entries'][k]=rec
            save()  # A killed request leaves unknown, never contradiction.
            direct=local_link(deal)
            if not direct:
                direct=L.resolve_store_url(deal.get('url'),tuple(deal.get('store_candidates') or ()),deal.get('discuss',''),budget=min(2,max(0,deadline-time.monotonic())))
            if direct:
                rec['link']=direct
                market.verify(direct,force_refresh=True)
                product=market.raw_verified.get(M.canonical_url(direct))
                if product and M.number(product.get('price')) and product['price']>0 and len(json.dumps(product).encode())<=16000:
                    rec.update(status='confirmed',reason='parsed_store_page',product=product)
            save()
        if time.monotonic()<deadline:
            market.prepare(deals)
            for deal in deals[:4]:
                if time.monotonic()>=deadline:break
                market.compare(deal,0,0)
                save()
    except BaseException:
        try:save()
        except BaseException:pass
    finally:signal.setitimer(signal.ITIMER_REAL,0)


def order_targets(deals,cache,now):
    unique={}
    for d in deals:
        if d.get('cat') in ('other','review') or d.get('expired'):continue
        k=key(d)
        # A fresh feed copy of the same offer must not hide its queued link-wait state.
        if k not in unique or not waiting_link(unique[k]):unique[k]=d
    ordered=sorted(unique)
    cursor=cache.get('cursor','')
    ordered=[k for k in ordered if k>cursor]+[k for k in ordered if k<=cursor]
    targets=[unique[k] for k in ordered]
    targets=[d for d in targets if now-cache['entries'].get(key(d),{}).get('at',0)>=600]
    # Offers that already passed assessment and wait only for a direct link go first, newest first;
    # the cursor order is kept for the rest (stable sort).
    targets.sort(key=lambda d:(0,-(d.get('published_ts') or 0)) if waiting_link(d) else (1,0))
    return targets


def run(deals,state,market,now,*,prices=None,weights=None,budget=BUDGET,log=print,classify=None):
    if not market:return
    try:cache=compact(state.setdefault('verification_cache',empty()),now)
    except (AttributeError,ValueError,TypeError):
        cache=empty();log('[VERIFY] invalid optional cache ignored; delivery facts preserved')
    targets=order_targets(deals,cache,now)
    if not targets:return
    context=MP.get_context('fork' if 'fork' in MP.get_all_start_methods() else 'spawn')
    with tempfile.TemporaryDirectory(prefix='usasales-post-check-') as tmp:
        path=Path(tmp)/'result.json';process=context.Process(target=_worker,args=(path,targets,market,copy.deepcopy(cache),now,budget),daemon=True)
        try:
            process.start();deadline=time.monotonic()+budget+.2
            if weights:weights.poll()
            while process.is_alive() and time.monotonic()<deadline:
                process.join(timeout=.05)
                if weights:weights.poll()
            if process.is_alive():process.terminate()
            process.join(timeout=.1)
            if process.is_alive():
                process.kill();process.join(timeout=.1)
            if path.exists() and path.stat().st_size<=2_000_000:
                value=json.loads(path.read_bytes());cache=validate(value['cache'])
                if value.get('market'):
                    # Only optional market fields return from the child, never delivery facts.
                    market.state.clear();market.state.update(value['market'])
        except Exception:log('[VERIFY] unknown: optional background results unavailable')
        finally:
            if process.is_alive():process.terminate()
    state['verification_cache']=cache
    if prices:
        for rec in cache['entries'].values():
            if rec.get('product'):prices.observe(rec['product'],at=rec['at'],kind='store_page')
        if classify:
            for q in market.state.get('quotes',{}).values():
                meta={'brand':q.get('brand'),'mpn':q.get('mpn'),'gtins':q.get('gtins',[]),'in_stock':True}
                product={'cat':classify(q['title']),'title':q['title'],'name':q['title'],'cond':'New',
                         'url':q['url'],'price':q['price'],'price_origin':'store','price_kind':'regular',
                         'source_id':q['shop'],'product_meta':meta,'published_ts':q['observed_at']}
                prices.observe(product,at=q['observed_at'],kind='peer')
        prices.flush()
    unknown=sum(r['status']=='unknown' for r in cache['entries'].values())
    log(f'[VERIFY] post-send cache={len(cache["entries"])}, unknown={unknown}; deadline={budget:g}s')
