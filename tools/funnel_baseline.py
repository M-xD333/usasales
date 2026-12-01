"""Bounded read-only cohort capture. Coverage gaps stay explicit; no state writes."""
import gzip,json,time
from pathlib import Path
from collections import Counter


def capture(root,end=None):
    root=Path(root);end=time.time() if end is None else end;cutoff=end-7*86400
    audit=json.loads(gzip.decompress((root/'data/offer_audit.json.gz').read_bytes()))
    state=json.loads((root/'data/checkpoint.json').read_text())['state']
    latest={}
    for row in audit['rows']:
        if not cutoff<=row['last_ts']<=end:continue
        key=(row.get('listing',row['id']),row.get('price'))
        old=latest.get(key)
        if old is None or (row['last_ts'],row.get('seq',0))>(old['last_ts'],old.get('seq',0)):latest[key]=row
    rows=list(latest.values())
    return {'window':{'start':cutoff,'end':end,'days':7,'complete':audit.get('truncated_before',0)<=cutoff,
                     'truncated_before':audit.get('truncated_before',0),'started_at':audit.get('started_at'),
                     'note':'Counts describe retained observations, not a complete seven-day intake.'},
            'audit_rows':rows,'queue':list(state.get('pending',{}).values()),
            'summary':{'offers':len(rows),'decisions':dict(Counter(r['decision'] for r in rows)),
                       'categories':dict(Counter(r['category'] for r in rows)),
                       'other_review':dict(Counter(r['category'] for r in rows if r['category'] in ('other','review')))}}

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--root',default='.');p.add_argument('--output',required=True);a=p.parse_args()
    result=capture(a.root);Path(a.output).write_text(json.dumps(result,ensure_ascii=False)+'\n');print(json.dumps({'window':result['window'],'summary':result['summary']}))
