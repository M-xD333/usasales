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


def test_off_by_default_makes_no_request():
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
