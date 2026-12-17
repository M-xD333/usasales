"""Bounded autonomous raw-feed policy. Only local inputs; no delivery facts.

The reservation brake counts attempts conservatively, including ambiguous sends.
It cannot reopen a publication floor and never edits messages or schedules work.
"""
import copy
import hashlib
import json
import math
import re

MAX_BYTES = 350_000
MAX_SEEN = 1200
# Rule c (price not above an earlier sighting) is the weakest signal: its own small daily share.
C_DAY_CAP = 3
# Validation allows 100 reservations; rule a stays below that.
A_CEILING = 90


def family(source):
    source = source.lower()
    if source.startswith('sd-') or 'slickdeals' in source:return 'slickdeals'
    # The Discord Follow channel is a crosspost of r/buildapcsales: one family, not an independent second.
    if 'buildapcsales' in source or source.startswith('discord-bapcs'):return 'buildapcsales'
    for word in ('techbargains','bensbargains','9to5toys','tomshardware'):
        if word in source:return word
    return source[:64]


def product_key(deal):
    """Conservative full retail name, including capacity/color/connectivity/condition.

    Strong identifiers may be absent from RSS. Exact normalized names permit
    corroboration; fuzzy title matching never merges an unknown variant.
    """
    import discount_basis as B
    import product_weight as W
    if W.bundle(deal):
        import store_links
        ids={store_links.newegg_combo_id(u) for u in [deal.get('url'),*deal.get('store_candidates',[])]}
        ids.discard(None)
        if len(ids)==1:return hashlib.sha256(('combo:'+next(iter(ids))+'|'+deal.get('cond','unknown')).encode()).hexdigest()
        targets={store_links.unwrap(u) for u in [deal.get('url'),*deal.get('store_candidates',[])]}-{None,''}
        import market_prices as M
        if len(targets)==1:
            target=next(iter(targets))
            if M.shop(target) in ('amazon.com','newegg.com','bestbuy.com'):
                return hashlib.sha256(json.dumps(['bundle',M.canonical_url(target),B.variant_signature(deal)],sort_keys=True).encode()).hexdigest()
        return None
    key = B.exact_key(deal)
    if key:return key
    if deal.get('cat') in ('phone','pixel','tablet'):
        sig=B.variant_signature(deal)
        if not all(sig[k] for k in ('capacity','color','network')):return None
    asin=deal.get('asin')
    if isinstance(asin,str) and re.fullmatch(r'[A-Z0-9]{10}',asin,re.I):
        return hashlib.sha256(json.dumps(['asin:'+asin.upper(),B.variant_signature(deal)],sort_keys=True).encode()).hexdigest()
    name = re.sub(r'[^a-z0-9]+',' ',deal.get('name','').lower()).strip()
    if len(name.split()) < 3 or not re.search(r'\d',name):return None
    return hashlib.sha256((name+'|'+deal.get('cond','unknown')).encode()).hexdigest()


def empty():return {'version':1,'seen':{},'reservations':{},'audits':{},'families':{},'completed':{}}


def validate(doc):
    if not isinstance(doc,dict) or doc.get('version')!=1:raise ValueError('invalid tier_b version')
    if any(not isinstance(doc.get(k),dict) for k in ('seen','reservations','audits','families','completed')):
        raise ValueError('invalid tier_b maps')
    if len(json.dumps(doc,allow_nan=False).encode()) > MAX_BYTES:raise ValueError('tier_b cap')
    if len(doc['seen'])>MAX_SEEN or len(doc['reservations'])>100 or len(doc['audits'])>200 or len(doc['families'])>50:
        raise ValueError('tier_b row cap')
    if len(doc['completed'])>200 or any(not _num(v) for v in doc['completed'].values()):raise ValueError('tier_b completed')
    for key, records in doc['seen'].items():
        if len(key)>64 or not isinstance(records,dict) or len(records)>50:raise ValueError('tier_b seen')
        for f,r in records.items():
            if len(f)>64 or not isinstance(r,dict) or not _num(r.get('at')) or not _num(r.get('price')) or r['price']<=0:
                raise ValueError('tier_b observation')
    for record in list(doc['reservations'].values())+list(doc['audits'].values()):
        if not isinstance(record,dict) or not _num(record.get('at')) or not isinstance(record.get('family'),str):
            raise ValueError('tier_b record')
    for f,rec in doc['families'].items():
        if len(f)>64 or not isinstance(rec,dict) or not isinstance(rec.get('scores',[]),list) or len(rec.get('scores',[]))>30:
            raise ValueError('tier_b scores')
        if any(s.get('result') not in ('good','bad','neutral') or not _num(s.get('at')) for s in rec.get('scores',[])):
            raise ValueError('tier_b score')
        if not _num(rec.get('hold_until',0)):raise ValueError('tier_b hold')
    return doc


def _num(v):return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)


def merge(a,b,now):
    validate(a);validate(b);out=empty()
    for field in ('reservations','audits'):
        for key in a[field].keys()|b[field].keys():
            out[field][key]=copy.deepcopy(max((d[field][key] for d in (a,b) if key in d[field]),key=lambda r:r['at']))
    for key in a['seen'].keys()|b['seen'].keys():
        out['seen'][key]={}
        for f in a['seen'].get(key,{}).keys()|b['seen'].get(key,{}).keys():
            out['seen'][key][f]=copy.deepcopy(max((d['seen'][key][f] for d in (a,b) if f in d['seen'].get(key,{})),key=lambda r:r['at']))
    for f in a['families'].keys()|b['families'].keys():
        records=[d['families'][f] for d in (a,b) if f in d['families']]
        rec=copy.deepcopy(max(records,key=lambda r:r.get('updated_at',0)))
        scores={s['id']:s for r in records for s in r.get('scores',[])}
        rec['scores']=sorted(scores.values(),key=lambda s:s['at'])[-30:]
        rec['hold_until']=max(r.get('hold_until',0) for r in records)
        out['families'][f]=rec
    out['completed']={k:max(d['completed'].get(k,0) for d in (a,b)) for k in a['completed'].keys()|b['completed'].keys()}
    audited=set(out['completed'])|{s['id'] for rec in out['families'].values() for s in rec.get('scores',[])}
    out['audits']={k:r for k,r in out['audits'].items() if k not in audited}
    policy=Policy(out,now);return policy.state


class Policy:
    def __init__(self,state,now,*,hour_cap=3,day_cap=12,log=print):
        validate(state);self.state=state;self.now=now;self.log=log
        self.hour_cap=max(1,min(3,int(hour_cap)));self.day_cap=max(1,min(12,int(day_cap)))
        self.published=0;self.results={'good':0,'bad':0,'neutral':0}
        self.events=[]
        self.compact()

    def compact(self):
        s=self.state
        for key,records in list(s['seen'].items()):
            s['seen'][key]={f:r for f,r in records.items() if self.now-r['at']<=21600}
            if not s['seen'][key]:s['seen'].pop(key)
        s['seen']=dict(sorted(s['seen'].items(),key=lambda kv:max(r['at'] for r in kv[1].values()))[-MAX_SEEN:])
        s['reservations']={k:r for k,r in s['reservations'].items() if self.now-r['at']<86400}
        s['audits']={k:r for k,r in s['audits'].items() if self.now-r['at']<=72*3600}
        s['completed']={k:v for k,v in s['completed'].items() if self.now-v<=72*3600}
        while len(json.dumps(s).encode())>MAX_BYTES and s['seen']:s['seen'].pop(next(iter(s['seen'])))

    def observe(self,deal):
        key=product_key(deal)
        if key and _num(deal.get('price')) and deal['price']>0:
            self.state['seen'].setdefault(key,{})[family(deal['source_id'])]={'price':deal['price'],'at':self.now}
        self.compact()

    def choose(self,deal,info,history):
        basis=info.get('basis',{})
        if info.get('final'):return None,info.get('reason') or 'tier_b: предложение непригодно'
        if basis.get('level')=='C':return None,'tier_b: противоречивые данные'
        if info.get('extreme_claim'):return None,'tier_b: заявленная скидка больше 85%'
        if info.get('small_saving'):return None,'tier_b: экономия не больше $10'
        f=family(deal['source_id']);rec=self.state['families'].setdefault(f,{'scores':[],'hold_until':0,'retry':False,'updated_at':self.now})
        if rec['hold_until']>self.now:return None,'tier_b: источник на hold'
        if rec['hold_until'] and not rec.get('retry'):
            rec.update(retry=True,updated_at=self.now)
            self.events.append((f,'hold окончен, повтор с половинными лимитами'))
            self.log('[TIER_B] '+f+': hold окончен, повтор с половинными лимитами')
        reservations=list(self.state['reservations'].values())
        rule='a' if info.get('_threshold_ok') else None
        key=product_key(deal)
        records=self.state['seen'].get(key,{}) if key else {}
        matching=[r for r in records.values() if 0<=self.now-r['at']<=21600 and abs(r['price']-deal['price'])<=deal['price']*.01]
        if not rule and len(matching)>=2:rule='b'
        if not rule and key and history.get('n',0)>=1 and _num(history.get('min')) and deal['price']<=history['min']:rule='c'
        if not rule:return None,'tier_b: ждут оснований a/b/c'
        if rule=='a':
            # A discount that meets both category thresholds is a real deal: the b/c quota never blocks it.
            # Only a storage-safety ceiling far above observed volume applies.
            if len(reservations)>=A_CEILING:return None,'tier_b: предохранитель числа резерваций'
            if rec.get('retry'):
                # A family back from a bad-rate hold stays on half caps for every rule.
                own=[r for r in reservations if r['family']==f]
                if len(own)>=max(1,self.day_cap//2):return None,'tier_b: половинный дневной лимит семьи'
                if sum(self.now-r['at']<3600 for r in own)>=max(1,self.hour_cap//2):return None,'tier_b: часовой лимит семьи'
            return rule,'tier_b: правило a'
        weak=[r for r in reservations if r.get('rule')!='a']
        cap=max(1,self.hour_cap//2) if rec.get('retry') else self.hour_cap
        daily=max(1,self.day_cap//2) if rec.get('retry') else self.day_cap
        if len(weak)>=self.day_cap:return None,'tier_b: общий дневной лимит'
        if rule=='c' and sum(r.get('rule')=='c' for r in weak)>=C_DAY_CAP:
            return None,'tier_b: дневной лимит правила c'
        if rec.get('retry') and sum(r['family']==f for r in weak)>=daily:
            return None,'tier_b: половинный дневной лимит семьи'
        if sum(r['family']==f and self.now-r['at']<3600 for r in weak)>=cap:
            return None,'tier_b: часовой лимит семьи'
        return rule,'tier_b: правило '+rule

    def reserve(self,deal,rule):
        key=product_key(deal);f=family(deal['source_id'])
        rid=hashlib.sha256(json.dumps([self.now,f,key,deal.get('ident'),deal['id'],deal['price']]).encode()).hexdigest()
        record={'at':self.now,'family':f,'key':key,'price':deal['price'],'rule':rule}
        self.state['reservations'][rid]=record
        return rid

    def release(self,rid):self.state['reservations'].pop(rid,None)

    def published_offer(self,rid):
        self.state['audits'][rid]=dict(self.state['reservations'][rid]);self.published+=1
        while len(self.state['audits'])>200:  # validation cap; the oldest pending audit yields
            self.state['audits'].pop(min(self.state['audits'],key=lambda k:self.state['audits'][k]['at']))

    def audit(self,deal,info,history):
        key=product_key(deal)
        if not key:return
        basis=info.get('basis',{})
        comparable=history.get('median') if history.get('n',0)>=3 else None
        if not _num(comparable) and basis.get('base_kind') in ('peer','store_page'):
            comparable=basis.get('base_amount')
        confirmed_only=basis.get('level')=='E4' and bool(info.get('facts',{}).get('store_page'))
        if not _num(comparable) and basis.get('level')!='C' and not confirmed_only:return
        for rid,r in list(self.state['audits'].items()):
            if r['key']!=key or not 0<self.now-r['at']<=72*3600:continue
            result=('bad' if basis.get('level')=='C' or (_num(comparable) and r['price']>comparable*1.05)
                    else 'good' if _num(comparable) and r['price']<=comparable else 'neutral')
            f=r['family'];rec=self.state['families'].setdefault(f,{'scores':[],'hold_until':0,'retry':False})
            scores={s['id']:s for s in rec['scores']};scores[rid]={'id':rid,'result':result,'at':self.now}
            rec.update(scores=sorted(scores.values(),key=lambda s:s['at'])[-30:],updated_at=self.now)
            self.results[result]+=1;self.state['audits'].pop(rid)
            self.state['completed'][rid]=self.now
            if len(rec['scores'])>=10 and sum(s['result']=='bad' for s in rec['scores'])/len(rec['scores'])>.4:
                if rec.get('hold_until',0)<=self.now:
                    rec.update(hold_until=self.now+7*86400,retry=False)
                    self.events.append((f,'bad_rate>40%, hold 7 дней'))
                    self.log('[TIER_B] '+f+': bad_rate>40%, hold 7 дней')

    def summary(self):
        held=','.join(f for f,r in self.state['families'].items() if r.get('hold_until',0)>self.now) or 'нет'
        self.log(f"tier_b published {self.published}, audited {sum(self.results.values())}, good {self.results['good']}, bad {self.results['bad']}, families on hold: {held}")
