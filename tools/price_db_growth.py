"""Offline retained-cohort replay, no state writes and no fabricated store URLs."""
import argparse
import json
import sys
import tempfile
import subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bot
import sources
import price_db as P


def replay(path,stress_days=0):
    cohort=json.loads(Path(path).read_text());rows=sorted(cohort['audit_rows'],key=lambda r:r['last_ts'])
    registry={s.id:s for s in sources.SOURCES};bucket=None;templates={}
    with tempfile.TemporaryDirectory() as tmp:
        db=P.Database(P.GitShards(Path(tmp)/'prices'),rows[0]['last_ts'],log=lambda _:None)
        for row in rows:
            now=row['last_ts'];new_bucket=int(now//120)
            if bucket is not None and new_bucket!=bucket:db.flush()
            db.now=now;bucket=new_bucket
            if not row.get('price'):continue
            cat=bot.classify(row['title'])
            pi=bot.parse_prices(row['title'])
            d={'cat':cat,'price':row['price'],'name':bot.extract_name(row['title'],pi.get('first_price_pos')),
               'title':row['title'],'cond':'New','url':'','source_id':row['source'],
               'store':row['store'],'published_ts':row.get('published_ts'), 'product_meta':{}}
            # Condition was not retained, so this is a storage sizing scenario only,
            # never a claim about exact-variant eligibility or real publications.
            kind='store_page' if registry.get(row['source']) and registry[row['source']].type=='store' else 'deal_feed'
            d['price_origin']='store' if kind=='store_page' else 'feed';db.observe(d,kind=kind)
            key=P.tier_b.product_key(d)
            if key and cat not in ('other','review'):templates[key]=dict(d)
        db.flush()
        days=max(1,(rows[-1]['last_ts']-rows[0]['last_ts'])/86400)
        upper=db.bytes_written+200*db.writes
        per_day=upper/days
        result={'retained_rows':len(rows),'observed_days':round(days,2),'sizing_only_incomplete':True,
                'products':len(db.records),'writes':db.writes,'raw_bytes':sum(P.raw_size(r) for r in db.records.values()),
                'serialized_git_upper_bytes':upper,'bytes_per_day_upper':round(per_day),
                'mb_per_month_upper':round(per_day*30/1e6,3),
                'mb_3_6_12_months_upper':[round(per_day*30*m/1e6,3) for m in (3,6,12)],
                'budget_mb_per_month':50,'budget_met_in_retained_sample':per_day*30<=50e6}
        if stress_days:
            daily=[];end=db.now
            for offset in range(1,stress_days+1):
                db.now=end+offset*86400;before=db.bytes_written+200*db.writes
                for d in templates.values():db.observe(dict(d,published_ts=db.now),kind='store_page')
                db.flush();daily.append(db.bytes_written+200*db.writes-before)
            steady=sum(daily[-30:])/len(daily[-30:])
            result.update(storage_stress_days=stress_days,storage_stress_products=len(templates),
                          storage_stress_note='Sizing only: repeat retained real prices daily, no eligibility or publication replay',
                          steady_bytes_day_upper=round(steady),steady_mb_month_upper=round(steady*30/1e6,3),
                          steady_mb_3_6_12_months=[round(steady*30*m/1e6,3) for m in (3,6,12)],
                          steady_budget_met=steady*30<=50e6)
        if stress_days:
            root=Path(tmp)
            def git(*args):subprocess.run(['git',*args],cwd=root,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            git('init','-q');git('config','gc.auto','0');git('config','gc.autoDetach','false');git('config','user.name','Storage benchmark');git('config','user.email','benchmark@example.invalid')
            git('add','prices');git('commit','-qm','temporary sizing baseline');git('gc','--prune=now','--quiet')
            before=sum(p.stat().st_size for p in (root/'.git/objects').rglob('*') if p.is_file())
            db.now+=86400
            for d in templates.values():db.observe(dict(d,published_ts=db.now),kind='store_page')
            db.flush();git('add','-A','prices');git('commit','-qm','temporary sizing one daily update');git('gc','--prune=now','--quiet')
            after=sum(p.stat().st_size for p in (root/'.git/objects').rglob('*') if p.is_file())
            delta=max(0,after-before)
            result.update(measured_packed_git_one_day_bytes=delta,packed_git_month_scenario_mb=round(delta*30/1e6,3))
        return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('cohort');p.add_argument('--output');p.add_argument('--stress-days',type=int,default=0);a=p.parse_args()
    result=replay(a.cohort,a.stress_days)
    if a.output:Path(a.output).write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False,indent=2))
