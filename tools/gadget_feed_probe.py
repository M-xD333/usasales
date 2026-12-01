"""Explicit, one-shot, read-only feed audit; never sends messages."""
import json
from pathlib import Path
from feed_probe import inspect
from sources import _sd_search

TERMS = ('ipad', 'tablet', 'airpods', 'headphones', 'smartwatch', 'tv',
         'camera', 'speaker', 'kindle', 'echo')

if __name__ == '__main__':
    endpoints = [(f'sd-q-{t}', _sd_search(t).url) for t in TERMS]
    endpoints.append(('9to5toys-steals', 'https://9to5toys.com/steals/feed'))
    rows = [inspect(name, url) for name, url in endpoints]
    Path('/tmp/gadget-feed-probe.json').write_text(json.dumps({'rows': rows}, ensure_ascii=False) + '\n')
    for row in rows:
        print(json.dumps({k: row.get(k) for k in ('name', 'http', 'entries', 'error')}))
