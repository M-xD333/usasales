from unittest.mock import Mock

import discord_signals as D

ON = {'DISCORD_SIGNALS_ENABLED': '1', 'DISCORD_BOT_TOKEN': 'secret-token', 'DISCORD_SIGNALS_CHANNEL_ID': '1583078039296811039'}


def msg(i, content, url, title=None):
    return {'id': str(i), 'content': content,
            'embeds': [{'url': url, 'title': title or content, 'fields': [{'name': 'Author', 'value': 'someone'}]}],
            'reactions': [{'emoji': {'name': 'up'}, 'count': 9}]}


NEWEGG = msg(1583100000000000001,
             '[Case] Zalman CUBIX-GO TG Black - micro-ATX PC Case - $49.99 (New Product Launch Deal)',
             'https://www.newegg.com/p/N82E16811000000?utm_source=reddit')
SHORT = msg(1583100000000000002, '[Thermal Grease] COXBYTE LTP-30 Liquid Thermal Pad - $19.99', 'https://a.co/d/abcdEFG')


def test_off_by_default_makes_no_request():  # noqa
    s = Mock()
    r = D.fetch(session=s, env={'DISCORD_BOT_TOKEN': 'x', 'DISCORD_SIGNALS_CHANNEL_ID': '1583078039296811039'})
    assert r['enabled'] is False and r['signals'] == []
    s.get.assert_not_called()


def test_enabled_without_token_or_channel_makes_no_request():
    s = Mock()
    assert D.fetch(session=s, env={'DISCORD_SIGNALS_ENABLED': '1'})['signals'] == []
    s.get.assert_not_called()


def test_bot_auth_cursor_and_token_not_leaked():
    s = Mock()
    s.get.return_value.status_code = 200
    s.get.return_value.json.return_value = [SHORT, NEWEGG]
    r = D.fetch(after='1583100000000000000', session=s, env=ON)
    kw = s.get.call_args.kwargs
    assert kw['headers']['Authorization'] == 'Bot secret-token'
    assert kw['params'] == {'limit': 50, 'after': '1583100000000000000'}
    assert s.get.call_args.args[0].endswith('/channels/1583078039296811039/messages')
    assert 'secret-token' not in str(r)
    assert r['cursor'] == '1583100000000000002'
    assert [x['message_id'] for x in r['signals']] == ['1583100000000000001', '1583100000000000002']


def test_signal_fields_are_unverified_and_do_not_copy_reactions():
    s = D.signal(NEWEGG)
    assert s['merchant_url'].startswith('https://www.newegg.com/p/N82E16811000000')
    assert s['stated_price'] == 49.99 and s['category_hint'] == 'case'
    assert s['verified'] is False and s['origin'] == 'discord_follow'
    assert 'reactions' not in s and 'score' not in s and 'community_score' not in s


def test_short_link_is_candidate_not_merchant_url():
    s = D.signal(SHORT)
    assert s['merchant_url'] is None and s['store_candidates'] == ['https://a.co/d/abcdEFG']


def test_ambiguous_price_is_unknown_and_reddit_links_dropped():
    m = msg(1583100000000000003, '[GPU] Card - $499.99 or $449.99 with code', 'https://redd.it/abc')
    s = D.signal(m)
    assert s['stated_price'] is None and s['store_candidates'] == []


def test_rate_limit_and_errors_keep_cursor():
    s = Mock()
    s.get.return_value.status_code = 429
    s.get.return_value.headers = {'Retry-After': '3'}
    r = D.fetch(after='1583100000000000005', session=s, env=ON)
    assert r['cursor'] == '1583100000000000005' and r['retry_after'] == '3' and r['signals'] == []
    s.get.return_value.status_code = 403
    assert D.fetch(after='1583100000000000005', session=s, env=ON)['cursor'] == '1583100000000000005'


def test_invalid_messages_ignored():
    assert D.signal({'id': 'x', 'content': 'a'}) is None
    assert D.signal({'id': '1583100000000000009', 'content': '', 'embeds': []}) is None


# ---- integration with the source loop ----
import time

import checkpoints as C
import sources as S
import state_merge as M
import tier_b


def test_source_inactive_without_flag_and_token():
    ids = lambda env: {s.id for s in S.active_sources(env, log=lambda *_: None)}
    assert 'discord-bapcs' not in ids({})
    assert 'discord-bapcs' not in ids({'DISCORD_SIGNALS_ENABLED': '1'})
    assert 'discord-bapcs' not in ids({'DISCORD_BOT_TOKEN': 'x'})
    assert 'discord-bapcs' in ids({'DISCORD_SIGNALS_ENABLED': '1', 'DISCORD_BOT_TOKEN': 'x'})
    assert 'discord-bapcs' not in ids({'DISCORD_SIGNALS_ENABLED': '1', 'DISCORD_BOT_TOKEN': 'x', 'DISABLE_SOURCES': 'discord-bapcs'})


def test_fetch_discord_respects_interval_and_carries_cursor():
    src = next(s for s in S.SOURCES if s.id == 'discord-bapcs')
    s = Mock()
    r = S.fetch_discord(src, {'last_attempt': time.time()}, session=s, env=ON)
    assert r.not_modified and not s.get.called
    s.get.return_value.status_code = 200
    s.get.return_value.json.return_value = [dict(NEWEGG, timestamp='2026-12-17T05:00:00+00:00')]
    r = S.fetch_discord(src, {'discord_cursor': '1583100000000000000'}, session=s, env=ON)
    assert r.cursor == '1583100000000000001' and not r.error
    e = r.entries[0]
    assert e['item_id'] == 'discord:1583100000000000001' and e['community_score'] is None
    assert e['url'].startswith('https://www.newegg.com/p/') and e['published_ts'] == 1797483600.0


def test_discord_deal_is_unvetted_feed_price():
    import bot
    src = next(s for s in S.SOURCES if s.id == 'discord-bapcs')
    d = bot.make_deal(D.entry(D.signal(NEWEGG)), src, 1797483600.0)
    assert d['trust'] == 'unvetted' and d['price'] == 49.99 and d['price_origin'] == 'feed'
    assert d['community_score'] is None and d['discuss'] == ''


def test_discord_and_reddit_are_one_tier_b_family():
    assert tier_b.family('discord-bapcs') == tier_b.family('reddit-buildapcsales') == 'buildapcsales'
    assert tier_b.family('sd-hot') == 'slickdeals'


def test_cursor_validate_and_merge_never_moves_back():
    st = {'sources': {'discord-bapcs': {'last_attempt': 5, 'discord_cursor': 'bad'}}}
    C.validate_state(st)
    assert 'discord_cursor' not in st['sources']['discord-bapcs']
    remote = {'sources': {'discord-bapcs': {'last_attempt': 10, 'discord_cursor': '1583100000000000001'}}}
    local = {'sources': {'discord-bapcs': {'last_attempt': 20, 'discord_cursor': '1583100000000000009'}}}
    assert M.merge_state(remote, local)['sources']['discord-bapcs']['discord_cursor'] == '1583100000000000009'
    remote['sources']['discord-bapcs']['last_attempt'] = 30
    assert M.merge_state(remote, local)['sources']['discord-bapcs']['discord_cursor'] == '1583100000000000009'


def test_polls_every_five_minutes_and_backs_off_after_error():
    src = next(s for s in S.SOURCES if s.id == 'discord-bapcs')
    s = Mock(); s.get.return_value.status_code = 200; s.get.return_value.json.return_value = []
    assert S.fetch_discord(src, {'last_attempt': time.time() - 290}, session=s, env=ON).not_modified
    assert not S.fetch_discord(src, {'last_attempt': time.time() - 310}, session=s, env=ON).not_modified
    assert S.fetch_discord(src, {'last_attempt': time.time() - 310, 'errors': 1}, session=s, env=ON).not_modified
