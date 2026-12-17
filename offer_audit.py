"""Bounded best-effort decision evidence, never publication/deduplication state."""
import copy
import gzip
import hashlib
import io
import json
import math
import os
from pathlib import Path
import tempfile
import time
import zlib
import product_weight as W
import market_prices as M
import store_links
import discount_basis

FILE = 'offer_audit.json.gz'
MAX_BYTES = 1_500_000
MAX_RAW = 24_000_000
MAX_ROWS = 25_000
TTL = 14 * 86400
# Off-topic offers (other/review) and same-listing feed duplicates carry no decision value per row:
# they are kept as per-day counters of unique listings (2026-12-17, they were 40%+ of the capped ledger).
NOISE_CATEGORIES = ('other', 'review')
ROUTINE_MERCHANT = ('прямой каталог: нужна скидка', 'экономия не больше $10')
DELIVERY = ('published', 'sending', 'delivery_unknown', 'policy_switch')
SUMMARY_DAYS = 15
# 128-bit identifiers: random hex does not compress and was ~25% of the gzip cap.
HASH = 32
MAX_BUCKETS = 300
MAX_SEEN_DAY = 20_000
SEEN_DAYS = 2
LIMITS = {'id':64,'listing':64,'key':80,'source':64,'store':64,'store_basis':12,'candidate_key':80,
          'category':32,'title':160,'decision':32,'reason':240,'was_kind':16,'trust':16}


def material_evidence(value):
    """Refresh times/display ages are not new price/decision events."""
    if isinstance(value,dict):
        return {k:material_evidence(v) for k,v in value.items() if k not in ('observed_at','label_ru')}
    if isinstance(value,list):return [material_evidence(v) for v in value]
    return value


def number(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)


def noise(row):
    """True when a row is only volume, not a decision worth a full record."""
    if row.get('decision') in DELIVERY or row.get('tier_b'):return False
    # A store catalog listing at its ordinary price is a price observation (kept in price_db), not a deal.
    if row.get('trust')=='merchant' and str(row.get('reason','')).startswith(ROUTINE_MERCHANT):return True
    if row.get('discount_evidence'):return False
    return row.get('category') in NOISE_CATEGORIES or row.get('decision')=='duplicate_in_batch'


def important(row):
    """Rows trimmed last when the size cap binds."""
    return row.get('decision') in DELIVERY+('duplicate',) or bool(row.get('tier_b'))


def bucket(row):
    return '|'.join(str(row.get(k,''))[:n] for k,n in (('category',16),('decision',20),('trust',12),('reason',60)))


def absorb(doc, rows):
    """Count noise rows once per UTC day and listing; return the rest. Pure; doc is changed in place."""
    summary=doc.setdefault('summary',{'days':{},'seen':{}})
    batch=set();keep=[]
    for row in rows:
        if not noise(row):keep.append(row);continue
        day=str(int(row['ts']//86400));tag=row['listing'][:12]
        seen=summary['seen'].setdefault(day,[])
        if (day,tag) in batch:continue
        batch.add((day,tag))
        if tag in seen:continue
        seen.append(tag)
        counts=summary['days'].setdefault(day,{});k=bucket(row)
        if k in counts or len(counts)<MAX_BUCKETS:counts[k]=counts.get(k,0)+1
        else:counts['overflow']=counts.get('overflow',0)+1
    return keep


def _trim_summary(summary, now):
    today=int(now//86400)
    summary['days']={d:c for d,c in summary['days'].items() if today-SUMMARY_DAYS<int(d)<=today+1}
    summary['seen']={d:v[-MAX_SEEN_DAY:] for d,v in summary['seen'].items() if today-SEEN_DAYS<int(d)<=today+1}
    return summary


def validate_summary(summary):
    if not isinstance(summary,dict) or set(summary)!={'days','seen'}:raise ValueError('invalid audit summary')
    days,seen=summary['days'],summary['seen']
    if not isinstance(days,dict) or not isinstance(seen,dict) or len(days)>SUMMARY_DAYS+2 or len(seen)>SEEN_DAYS+2:
        raise ValueError('invalid audit summary')
    for d,counts in days.items():
        if not d.isdigit() or not isinstance(counts,dict) or len(counts)>MAX_BUCKETS+1:raise ValueError('invalid audit summary day')
        if any(not isinstance(k,str) or len(k)>120 or type(v) is not int or v<0 for k,v in counts.items()):
            raise ValueError('invalid audit summary count')
    for d,tags in seen.items():
        if not d.isdigit() or not isinstance(tags,list) or len(tags)>MAX_SEEN_DAY:raise ValueError('invalid audit summary seen')
        if any(not isinstance(t,str) or len(t)!=12 for t in tags):raise ValueError('invalid audit summary seen')
    return summary


def decode(data):
    if len(data)>MAX_BYTES: raise ValueError('audit compressed size limit')
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as f: raw=f.read(MAX_RAW+1)
    except zlib.error as ex: raise ValueError('invalid compressed audit') from ex
    if len(raw)>MAX_RAW: raise ValueError('audit decompressed size limit')
    doc=json.loads(raw)
    if not isinstance(doc,dict) or doc.get('version')!=1 or not isinstance(doc.get('rows'),list):
        raise ValueError('invalid audit schema')
    if len(doc['rows'])>MAX_ROWS: raise ValueError('audit row limit')
    for row in doc['rows']:
        if 'tier_b' in row and (row['tier_b'] is not True or row.get('tier_b_rule') not in ('a','b','c')):
            raise ValueError('invalid tier_b audit rule')
        if row.get('discount_evidence') is not None:
            discount_basis.validate_evidence(row['discount_evidence'])
        status=row.get('weight_status')
        if status is not None and (not isinstance(status,dict) or type(status.get('found')) is not bool or status.get('kind') not in ('pkg','net','unknown') or any(not isinstance(status.get(k),str) or len(status[k])>512 for k in ('source','missing_reason'))):
            raise ValueError('invalid audit weight status')
        if not isinstance(row,dict) or any(not isinstance(row.get(k),str) or len(row[k])>n for k,n in LIMITS.items()):
            raise ValueError('invalid audit row')
        if any(not number(row.get(k)) for k in ('ts','last_ts','seq','rules_version')):
            raise ValueError('invalid audit timestamp/version')
        if any(row.get(k) is not None and not number(row[k]) for k in ('price','was','seen_ts','published_ts')):
            raise ValueError('invalid audit price/time')
    if 'summary' in doc:validate_summary(doc['summary'])
    runtime=doc.get('runtime')
    if runtime is not None and (not isinstance(runtime,dict) or not number(runtime.get('at')) or not isinstance(runtime.get('log_line'),str) or len(runtime['log_line'])>250):
        raise ValueError('invalid runtime receipt')
    if any(not number(doc.get(k)) for k in ('started_at','truncated_before','dropped_capacity')):
        raise ValueError('invalid audit coverage metadata')
    return doc


def _pack(doc):
    raw=json.dumps(doc,ensure_ascii=False,separators=(',',':')).encode()
    return gzip.compress(raw,compresslevel=6,mtime=0),len(raw)


def compact(doc, now, limit=MAX_BYTES):
    doc=copy.deepcopy(doc);cutoff=now-TTL
    rows=[r for r in doc['rows'] if cutoff<=r['last_ts']<=now+1]
    for r in rows: r['ts']=max(r['ts'],cutoff)
    rows=absorb(doc,rows);_trim_summary(doc['summary'],now)
    # Least important and oldest first: the cap removes routine queue states before deliveries/holds.
    rows.sort(key=lambda r:(important(r),r['last_ts'],r['id']))
    removed=rows[:-MAX_ROWS] if len(rows)>MAX_ROWS else []
    rows=rows[-MAX_ROWS:]
    def candidate(skip):
        dropped=removed+rows[:skip]
        kept=sorted(rows[skip:],key=lambda r:(r['last_ts'],r['id']))
        return dict(doc,rows=kept,
                    dropped_capacity=doc.get('dropped_capacity',0)+len(dropped),
                    truncated_before=max([doc.get('truncated_before',0)]+[r['last_ts'] for r in dropped]))
    result=candidate(0);data,raw_size=_pack(result)
    if len(data)>limit or raw_size>MAX_RAW:
        low,high=0,len(rows)
        while low<high:
            middle=(low+high)//2
            packed,unpacked_size=_pack(candidate(middle))
            if len(packed)<=limit and unpacked_size<=MAX_RAW: high=middle
            else: low=middle+1
        result=candidate(low);data,raw_size=_pack(result)
    if len(data)>limit or raw_size>MAX_RAW: raise ValueError('audit metadata exceeds size limit')
    return result,data


def merge_bytes(remote, local, now=None):
    a,b=decode(remote),decode(local);rows={}
    for row in a['rows']+b['rows']:
        old=rows.get(row['id'])
        if old is None or (row['last_ts'],row['seq'])>=(old['last_ts'],old['seq']): rows[row['id']]=row
    doc={'version':1,'started_at':min(a['started_at'],b['started_at']),
         'truncated_before':max(a.get('truncated_before',0),b.get('truncated_before',0)),
         'dropped_capacity':max(a.get('dropped_capacity',0),b.get('dropped_capacity',0)), 'rows':list(rows.values())}
    days={};seen={}
    for d in (a,b):
        summary=d.get('summary') or {'days':{},'seen':{}}
        for day,counts in summary['days'].items():
            target=days.setdefault(day,{})
            for k,v in counts.items():target[k]=max(target.get(k,0),v)
        for day,tags in summary['seen'].items():
            target=seen.setdefault(day,[]);known=set(target)
            target.extend(t for t in tags if t not in known)
    doc['summary']={'days':days,'seen':seen}
    runtime=max((d['runtime'] for d in (a,b) if isinstance(d.get('runtime'),dict)),key=lambda r:r['at'],default=None)
    if runtime:doc['runtime']=runtime
    return compact(doc,time.time() if now is None else now)[1]


class Ledger:
    def __init__(self,path,now,rules_version,log=print,redact=lambda text: text):
        self.path,self.now,self.rules,self.log=Path(path),now,rules_version,log
        self.redact = redact
        self.pending={};self.objects={};self.seq=0;self.disabled=False;self.evidence={}
        self.doc={'version':1,'started_at':now,'truncated_before':0,'dropped_capacity':0,'rows':[]}
        try:
            if self.path.is_symlink(): raise ValueError('audit path is a symlink')
            if self.path.exists():
                if self.path.stat().st_size>MAX_BYTES: raise ValueError('audit size limit')
                self.doc=decode(self.path.read_bytes())
        except (OSError,ValueError,EOFError) as ex:
            self.disabled=True;self.log('[AUDIT] unavailable: '+type(ex).__name__)

    def set_evidence(self, d, info):
        payload = {k: copy.deepcopy(info[k]) for k in ('facts','basis','status','extreme_claim')}
        self.evidence[id(d)] = discount_basis.validate_evidence(payload)
        if info.get('tier_b_rule') in ('a','b','c'):
            self.evidence[id(d)]['tier_b_rule_internal'] = info['tier_b_rule']

    def record_redacted(self, d, decision, reason=''):
        self.record(d, decision, self.redact(reason))

    def record(self,d,decision,reason=''):
        if self.disabled:return
        try:
            self.seq+=1
            source=str(d.get('source_id',''));item=str(d.get('id',''))
            listing=hashlib.sha256((source+'\0'+item).encode()).hexdigest()[:HASH]
            # Resolve to a public product key only when the primary URL is actually known.
            url=M.canonical_url(d.get('url'))
            asin=None if W.bundle(d) else d.get('asin')
            key=('asin:'+asin.upper()) if isinstance(asin,str) and len(asin)==10 else (
                 'url:'+hashlib.sha256(url.encode()).hexdigest()[:HASH] if url else 'listing:'+listing)
            candidates = {M.canonical_url(store_links.unwrap(u)) for u in d.get('store_candidates', []) if isinstance(u,str)}
            candidates = {u for u in candidates if u and M.shop(u) and store_links.merchant_url(u)}
            candidate_key = ('url:'+hashlib.sha256(next(iter(candidates)).encode()).hexdigest()[:HASH]) if len(candidates)==1 else ''
            merchant = url if store_links.merchant_url(url) else (next(iter(candidates)) if len(candidates)==1 else '')
            if id(d) not in self.objects:
                rid=hashlib.sha256((listing+'\0'+str(self.now)+'\0'+str(d.get('price'))).encode()).hexdigest()[:HASH]
                self.objects[id(d)]=(d,rid)
            rid=self.objects[id(d)][1]
            row={'id':rid,'listing':listing,'key':key,'candidate_key':candidate_key,'ts':self.now,'last_ts':self.now,'seq':self.seq,
                 'seen_ts':d.get('fetched_ts'),'published_ts':d.get('published_ts'),
                 'source':source,'store':M.shop(merchant) or d.get('store') or 'unknown',
                 'store_basis':('url' if merchant==url else 'advertised') if merchant else 'declared' if d.get('store') else 'unknown',
                 'category':d.get('cat','unknown'),'price':d.get('price'),'was':d.get('original'),
                 'was_kind':d.get('original_kind') or 'n/a','trust':d.get('trust','unknown'),
                 'title':d.get('title',''),'decision':decision,'reason':reason,'rules_version':self.rules}
            row['weight_status']=W.status(d)
            if id(d) in self.evidence:
                evidence=dict(self.evidence[id(d)])
                rule=evidence.pop('tier_b_rule_internal',None)
                row['discount_evidence'] = evidence
                if rule:row.update(tier_b=True,tier_b_rule=rule)
            for k,n in LIMITS.items():row[k]=str(row.get(k,''))[:n]
            for k in ('price','was','seen_ts','published_ts'):
                if not number(row.get(k)):row[k]=None
            self.pending[rid]=row
            if decision in ('sending','published','delivery_unknown'):self.flush()
        except Exception as ex:
            self.disabled=True;self.log('[AUDIT] record failed: '+type(ex).__name__)

    def flush(self,final=False):
        if self.disabled:return
        try:
            rows={r['id']:r for r in self.doc['rows']};rows.update(self.pending)
            if final:
                # Preserve transitions/deliveries; coalesce unchanged per-listing decisions only within one UTC day.
                last={};out=[]
                for row in sorted(rows.values(),key=lambda r:(r['ts'],r['id'])):
                    if row['decision']=='evaluating':row=dict(row,decision='interrupted',reason='assessment did not finish')
                    k=(row['listing'],int(row['ts']//86400))
                    prev=last.get(k)
                    fields=('key','candidate_key','category','title','price','was','was_kind','trust','decision','reason','rules_version','store','store_basis','weight_status','tier_b','tier_b_rule')
                    same_evidence=(not prev or not prev.get('discount_evidence') or not row.get('discount_evidence')
                                   or material_evidence(prev['discount_evidence'])==material_evidence(row['discount_evidence']))
                    if prev and same_evidence and row['decision'] not in ('published','sending','delivery_unknown','policy_switch') and all(prev.get(f)==row.get(f) for f in fields):
                        prev['last_ts']=max(prev['last_ts'],row['last_ts']);prev['seen_ts']=row['seen_ts']
                        if row.get('discount_evidence'):prev['discount_evidence']=row['discount_evidence']
                    else:out.append(row);last[k]=row
                rows={r['id']:r for r in out}
            doc=dict(self.doc,rows=list(rows.values()));doc,data=compact(doc,self.now)
            self.path.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.path.parent,suffix='.tmp',delete=False) as f:
                tmp=Path(f.name);f.write(data);f.flush();os.fsync(f.fileno())
            try:os.replace(tmp,self.path)
            finally:tmp.unlink(missing_ok=True)
            self.doc=doc
            if final:self.pending.clear();self.objects.clear()
        except Exception as ex:
            self.disabled=True;self.log('[AUDIT] write failed: '+type(ex).__name__)
