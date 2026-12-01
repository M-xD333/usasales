"""Bounded own-price observations, isolated from checkpoints/delivery facts.

n = distinct store+observation-day events. Repeated deal-feed listings use the
original publication day, so RSS duplicates and later replays cannot inflate n.
Store/peer observations share an event ID and are preferred over biased feeds.
last_seen advances on a persisted improvement/new day, not every identical poll.
"""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import copy
import hashlib
import json
import math
import os
import re
import statistics
import tempfile
import tier_b

MAX_BYTES=8_000_000
MAX_RECORD=64_000
KINDS={'deal_feed','store_page','peer'}
PREFIX='data/price_db/'


def encode(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
def day(ts):return datetime.fromtimestamp(ts,timezone.utc).date().isoformat()


def product_key(deal,now=None):
    base=tier_b.product_key(deal)
    if not base:
        # Retain the observation, but unknown variants never become comparisons.
        base=hashlib.sha256(json.dumps(['unknown_variant',deal.get('source_id'),deal.get('id'),deal.get('url'),deal.get('title'),deal.get('cond')],sort_keys=True).encode()).hexdigest()
    import market_prices as M
    qualifiers=sorted(set(deal.get('flags',[]))&{'cashback','membership','conditional_phone_price'})
    stamp=deal.get('published_ts')
    if stamp is None:qualifiers.append('undated_reference')
    elif now is not None and (not isinstance(stamp,(int,float)) or not 0<=now-stamp<=90*86400):
        qualifiers.append('outside_history_window')
    text=M.condition_text(deal.get('title',''))
    if M.conditional_phone(text):qualifiers.append('financial_conditions')
    for term,pattern in (('app-only',r'\bapp[ -]only\b'),('subscription',r'\b(?:subscriptions?|subscribe)\b'),
                         ('cashback',r'cash ?back'),('gift card',r'gift[ -]?cards?'),('installment',r'installments?')):
        if re.search(pattern,text,re.I):qualifiers.append(term)
    if (deal.get('product_meta') or {}).get('in_stock') is False:qualifiers.append('out_of_stock')
    if deal.get('expired'):qualifiers.append('expired')
    if deal.get('price_kind','regular')!='regular':qualifiers.append('price_kind:'+deal['price_kind']+':'+str(deal.get('code') or ''))
    return hashlib.sha256((base+json.dumps(qualifiers)).encode()).hexdigest() if qualifiers else base


def validate(record):
    if not isinstance(record,dict) or record.get('version')!=1 or not re.fullmatch(r'[0-9a-f]{64}',record.get('key','')):
        raise ValueError('invalid price_db record')
    if isinstance(record.get('last_seen'),bool) or not isinstance(record.get('last_seen'),(int,float)) or not math.isfinite(record['last_seen']):raise ValueError('invalid price_db last_seen')
    if not isinstance(record.get('points'),list) or len(record['points'])>360 or len(encode(record))>MAX_RECORD:raise ValueError('price_db record cap')
    for p in record['points']:
        if (not isinstance(p,dict) or type(p.get('cents')) is not int or not 0<p['cents']<1_000_000_000
                or not isinstance(p.get('at'),(int,float)) or not math.isfinite(p['at']) or p.get('kind') not in KINDS or not isinstance(p.get('store'),str) or len(p['store'])>64
                or not isinstance(p.get('source'),str) or len(p['source'])>64
                or not isinstance(p.get('events'),dict) or not 0<len(p['events'])<=14
                or any(not isinstance(e,str) or not re.fullmatch(r'[0-9a-f]{24}',e) or type(v) is not int or v<=0 for e,v in p['events'].items())):
            raise ValueError('invalid price_db point')
        datetime.strptime(p['date'],'%Y-%m-%d')
    return record


def compact(record,now):
    record=copy.deepcopy(record);points={}
    cutoff=day(now-90*86400);weekly=day(now-30*86400)
    for p in record['points']:
        if not cutoff<=p['date']<=day(now):continue
        p=copy.deepcopy(p)
        if p['date']<weekly:
            d=datetime.strptime(p['date'],'%Y-%m-%d').date()
            # Do not shift the boundary bucket outside the 90-day ring.
            p['date']=max(cutoff,(d-timedelta(days=d.weekday())).isoformat())
        slot=(p['date'],p['kind'],p['store'])
        if slot in points:
            old=points[slot];events=dict(old['events'])
            for e,v in p['events'].items():events[e]=min(events.get(e,v),v)
            events=dict(sorted(events.items())[:14])
            p=min((old,p),key=lambda r:r['cents']);p=dict(p,events=events,at=max(old['at'],p['at']))
        points[slot]=p
    record['points']=sorted(points.values(),key=lambda p:(p['date'],p['store'],p['kind']))[-360:]
    while len(encode(record))>MAX_RECORD and record['points']:record['points'].pop(0)
    return validate(record)


def merge_record(a,b,now):
    validate(a);validate(b)
    if a['key']!=b['key']:raise ValueError('price_db key mismatch')
    return compact(dict(a,last_seen=max(a['last_seen'],b['last_seen']),points=a['points']+b['points']),now)


def bound(records,now,cap=MAX_BYTES):
    records={k:compact(v,now) for k,v in records.items()}
    sizes={k:raw_size(v) for k,v in records.items()};total=sum(sizes.values())
    order=sorted(records,key=lambda k:(records[k]['last_seen']>=now-180*86400,len({e for p in records[k]['points'] for e in p['events']}),records[k]['last_seen'],k))
    for key in order:
        if total<=cap and records[key]['points']:continue
        total-=sizes[key];records.pop(key)
    return records


def shards(record):
    groups={}
    for point in record['points']:groups.setdefault(point['date'],[]).append(point)
    return {record['key'][:2]+'/'+record['key']+'-'+date+'.json':
            dict(version=1,key=record['key'],last_seen=max(p['at'] for p in points),points=points)
            for date,points in groups.items()}


def raw_size(record):return sum(len(encode(r)) for r in shards(record).values())


class GitShards:
    """Storage interface; one small immutable-day/weekly shard per product."""
    def __init__(self,root):self.root=Path(root)
    def load_all(self):
        out={};total=0
        for p in sorted(self.root.glob('*/*.json')):
            if p.is_symlink() or p.stat().st_size>MAX_RECORD:raise ValueError('unsafe price shard')
            total+=p.stat().st_size
            if total>MAX_BYTES*2:raise ValueError('price_db input cap')
            rec=validate(json.loads(p.read_bytes()))
            expected=shards(rec)
            if set(expected)!={p.relative_to(self.root).as_posix()}:raise ValueError('price_db path mismatch')
            if rec['key'] in out:
                old=out[rec['key']];old['points'].extend(rec['points']);old['last_seen']=max(old['last_seen'],rec['last_seen'])
            else:out[rec['key']]=rec
        return out
    def write_batch(self,changed,deleted):
        desired={name:r for record in changed.values() for name,r in shards(record).items()}
        writes=0;byte_count=0
        for key in set(changed)|set(deleted):
            for p in (self.root/key[:2]).glob(key+'-*.json'):
                if p.relative_to(self.root).as_posix() not in desired:p.unlink()
        for name,value in desired.items():
            p=self.root/name;data=encode(validate(value))
            if p.exists() and p.read_bytes()==data:continue
            p.parent.mkdir(parents=True,exist_ok=True)
            fd,temp=tempfile.mkstemp(prefix='.price-',dir=p.parent)
            try:
                with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
                os.replace(temp,p);writes+=1;byte_count+=len(data)
            finally:
                if os.path.exists(temp):os.unlink(temp)
        return writes,byte_count


class Database:
    def __init__(self,storage,now,*,cap=MAX_BYTES,log=print):
        self.storage,self.now,self.cap,self.log=storage,now,min(MAX_BYTES,cap),log
        self.disabled=False;self.writes=0;self.bytes_written=0
        try:self.records=storage.load_all()
        except (OSError,ValueError,TypeError):
            self.records={};self.disabled=True;log('[PRICE_DB] unavailable; publishing without own history')
        self.saved=copy.deepcopy(self.records)
        self.records=bound(self.records,now,self.cap)

    def stats(self,deal):
        if tier_b.product_key(deal) is None:
            return {'n':0,'median':None,'min':None,'max':None,'baseline_kind':'unknown_variant','observed_at':0}
        key=product_key(deal,self.now);points=self.records.get(key,{}).get('points',[])
        preferred=[p for p in points if p['kind'] in ('store_page','peer')]
        points=preferred or points
        # One event cannot be counted twice as both peer and store-page evidence.
        events={}
        for p in points:
            for event,cents in p['events'].items():events[event]=min(events.get(event,cents),cents)
        values=[v/100 for v in events.values()]
        return {'n':len(values),'median':statistics.median(values) if values else None,
                'min':min(values) if values else None,'max':max(values) if values else None,
                'baseline_kind':'store_page/peer' if preferred else 'deal_feed',
                'observed_at':self.records.get(key,{}).get('last_seen',0)}

    def observe(self,deal,at=None,kind=None):
        if self.disabled or deal.get('cat') in ('other','review') or isinstance(deal.get('price'),bool) or not isinstance(deal.get('price'),(int,float)):return
        key=product_key(deal,self.now);price=deal['price']
        if not key or not math.isfinite(price) or price<=0:return
        at=self.now if at is None else at
        if not 0<=self.now-at<=90*86400:return
        kind=kind or ('store_page' if deal.get('price_origin')=='store' else 'deal_feed')
        if kind not in KINDS:raise ValueError('unknown observation kind')
        import market_prices as M
        import store_links as L
        linked={M.shop(L.unwrap(u)) for u in deal.get('store_candidates',[])}-{None,''}
        store=M.shop(deal.get('url')) or (next(iter(linked)) if len(linked)==1 else None) or str(deal.get('store') or 'unknown').lower().replace(' ','')
        store={'amazon':'amazon.com','bestbuy':'bestbuy.com','newegg':'newegg.com'}.get(store,store)[:64]
        event_day=day(min(at,deal.get('published_ts') or at)) if kind=='deal_feed' else day(at)
        event=hashlib.sha256((key+'|'+store+'|'+event_day).encode()).hexdigest()[:24]
        record=self.records.setdefault(key,{'version':1,'key':key,'last_seen':at,'points':[]})
        slot=(day(at),kind,store);cents=round(price*100)
        if cents<=0:return
        point=next((p for p in record['points'] if (p['date'],p['kind'],p['store'])==slot),None)
        if point and point['cents']<=cents:return
        if point:point.update(cents=cents,source=deal.get('source_id','')[:64],events={**point['events'],event:cents},at=at)
        else:record['points'].append({'date':slot[0],'kind':kind,'store':store,'cents':cents,'source':deal.get('source_id','')[:64],'events':{event:cents},'at':at})
        record['last_seen']=max(at,record['last_seen'])
        self.records[key]=compact(record,self.now)

    def flush(self):
        if self.disabled:return
        self.records=bound(self.records,self.now,self.cap)
        changed={k:v for k,v in self.records.items() if self.saved.get(k)!=v};deleted=self.saved.keys()-self.records.keys()
        try:
            writes,byte_count=self.storage.write_batch(changed,deleted)
            self.writes+=writes;self.bytes_written+=byte_count
            self.saved=copy.deepcopy(self.records)
        except (OSError,ValueError):self.disabled=True;self.log('[PRICE_DB] save unavailable; publications continue')
        if changed or deleted:self.log(f'[PRICE_DB] writes={len(changed)}, evicted={len(deleted)}, raw_bytes={sum(raw_size(v) for v in self.records.values())}, bytes_written={self.bytes_written}')


def merge_files(local,remote,now):
    """Validate and merge shard maps before the existing Git snapshot is committed."""
    records={}
    for files in (remote,local):
        for name,data in files.items():
            if not name.startswith(PREFIX):continue
            r=validate(json.loads(data));key=r['key']
            if set(shards(r))!={name[len(PREFIX):]}:raise ValueError('price_db snapshot path')
            records[key]=merge_record(records[key],r,now) if key in records else compact(r,now)
    records=bound(records,now)
    out={k:v for k,v in local.items() if not k.startswith(PREFIX)}
    out.update({PREFIX+name:encode(r) for record in records.values() for name,r in shards(record).items()})
    return out
