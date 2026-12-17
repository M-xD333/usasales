"""2026-12-17: off-topic/feed-duplicate/routine catalog rows become per-day counters;
deliveries, publication-floor duplicates and tier_b grants are trimmed last."""
import copy
import gzip
import json
import random
import pytest
import offer_audit as A
from test_bot import NOW
from test_newegg_aggregator import candidate


def other(i=0):
    d = candidate('unvetted'); d.update(id='other%d' % i, cat='other', title='Waffle maker %d $19' % i)
    return d


def summary(path):
    return A.decode(path.read_bytes())['summary']['days']


def test_off_topic_rows_are_counted_once_per_listing_and_day(tmp_path):
    path = tmp_path / A.FILE
    for t in (NOW, NOW + 120, NOW + 240):
        log = A.Ledger(path, t, 16); log.record(other(), 'queued', 'категория требует повторной классификации')
        log.record(other(1), 'duplicate_in_batch', 'same listing id and price; another feed retained')
        log.flush(final=True)
    doc = A.decode(path.read_bytes())
    assert doc['rows'] == []
    counts = doc['summary']['days'][str(int(NOW // 86400))]
    assert sum(counts.values()) == 2
    assert counts['other|queued|unvetted|категория требует повторной классификации'] == 1


def test_routine_catalog_price_is_counted_but_published_merchant_row_stays(tmp_path):
    path = tmp_path / A.FILE; log = A.Ledger(path, NOW, 16)
    d = candidate('merchant'); d.update(id='cat1', cat='ram')
    log.record(d, 'queued', 'прямой каталог: нужна скидка не менее 25% и $20; обычная цена')
    hot = dict(d, id='cat2'); log.record(hot, 'published', 'Telegram send returned successfully')
    log.flush(final=True)
    rows = A.decode(path.read_bytes())['rows']
    assert [r['decision'] for r in rows] == ['published']
    assert sum(summary(path)[str(int(NOW // 86400))].values()) == 1


def test_in_scope_unvetted_and_tier_b_rows_are_not_counters(tmp_path):
    path = tmp_path / A.FILE; log = A.Ledger(path, NOW, 16)
    d = candidate('unvetted'); d.update(cat='ssd')
    log.record(d, 'queued', 'ждут прямой ссылки магазина'); log.flush(final=True)
    assert [r['reason'] for r in A.decode(path.read_bytes())['rows']] == ['ждут прямой ссылки магазина']


def test_size_cap_drops_routine_rows_before_deliveries(tmp_path):
    log = A.Ledger(tmp_path / A.FILE, NOW, 16)
    d = candidate('curated'); d.update(cat='ssd')
    log.record(d, 'queued', 'x'); template = next(iter(log.pending.values()))
    rows = []; rng = random.Random(3)
    for i in range(4000):
        noise = rng.randbytes(200).hex()
        rows.append(dict(template, id='q%031d' % i, listing='l%031d' % i, ts=NOW - 5000 + i, last_ts=NOW - 5000 + i,
                         title=noise[:160], reason=noise[:200]))
    old_published = dict(template, id='p' * 32, listing='p' * 32, ts=NOW - 9000, last_ts=NOW - 9000, decision='published')
    doc, data = A.compact(dict(log.doc, rows=[old_published] + rows), NOW, limit=150_000)
    kept = A.decode(data)['rows']
    assert any(r['id'] == 'p' * 32 for r in kept) and len(kept) < 4001
    assert doc['dropped_capacity'] > 0 and doc['truncated_before'] > NOW - 9000


def test_merge_takes_max_counts_union_seen_and_reads_old_format(tmp_path):
    a, b = tmp_path / 'a.gz', tmp_path / 'b.gz'
    la = A.Ledger(a, NOW, 16); la.record(other(1), 'queued', 'r'); la.flush(final=True)
    lb = A.Ledger(b, NOW, 16); lb.record(other(1), 'queued', 'r'); lb.record(other(2), 'queued', 'r'); lb.flush(final=True)
    merged = A.decode(A.merge_bytes(a.read_bytes(), b.read_bytes(), NOW))
    day = str(int(NOW // 86400))
    assert sum(merged['summary']['days'][day].values()) == 2 and len(merged['summary']['seen'][day]) == 2
    legacy = {'version': 1, 'started_at': NOW, 'truncated_before': 0, 'dropped_capacity': 0, 'rows': []}
    data = gzip.compress(json.dumps(legacy).encode())
    assert 'summary' not in A.decode(data)
    assert A.decode(A.merge_bytes(data, a.read_bytes(), NOW))['summary']['days'][day]


@pytest.mark.parametrize('bad', [{'days': {}}, {'days': {'x': {}}, 'seen': {}},
                                 {'days': {'1': {'k': -1}}, 'seen': {}}, {'days': {}, 'seen': {'1': ['short']}}])
def test_invalid_summary_is_rejected_not_reset(bad):
    doc = {'version': 1, 'started_at': NOW, 'truncated_before': 0, 'dropped_capacity': 0, 'rows': [], 'summary': bad}
    with pytest.raises(ValueError):
        A.decode(gzip.compress(json.dumps(doc).encode()))


def test_summary_expires_with_ttl_and_restart_keeps_it(tmp_path):
    path = tmp_path / A.FILE
    log = A.Ledger(path, NOW, 16); log.record(other(), 'queued', 'r'); log.flush(final=True)
    again = A.Ledger(path, NOW + 3600, 16); again.flush(final=True)
    assert summary(path)
    late = A.Ledger(path, NOW + A.TTL + 2 * 86400, 16); late.flush(final=True)
    assert summary(path) == {}
