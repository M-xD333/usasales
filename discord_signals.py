"""Read-only Discord signal adapter; OFF unless DISCORD_SIGNALS_ENABLED=1 and a Bot token are set.

Reads only the owner's own destination channel, which receives posts through the official
Channel Following (Follow) of a source announcement channel. Uses a Bot token from the
environment, never a user token. A message becomes a short-lived *signal* (title, stated price,
direct merchant URL if any). It is never a publishable deal by itself: the caller must verify the
merchant page independently and build its own card. Discord text, embeds, images and reactions
are not copied anywhere, and reactions are not community votes.
"""
import os
import re
from datetime import datetime

import requests

import store_links

API = 'https://discord.com/api/v10'
MIN_INTERVAL_SECONDS = 300  # owner request 2026-12-17: every 5 min; 1800 s after an error
DEFAULT_CHANNEL_ID = '1583078039296811039'  # owner's #deals-feed (Follow of Build a PC Sales #buildapcsales)
BATCH_LIMIT = 50
_SNOWFLAKE = re.compile(r'[0-9]{15,22}')
_PRICE = re.compile(r'\$\s?([0-9]{1,3}(?:,[0-9]{3})*(?:\.[0-9]{2})?|[0-9]+(?:\.[0-9]{2})?)')
_CATEGORY = re.compile(r'^\s*\[([^\]]{1,40})\]')
_URL = re.compile(r'https?://[^\s<>()"]+')


def enabled(env=None):
    env = os.environ if env is None else env
    return str(env.get('DISCORD_SIGNALS_ENABLED', '0')).strip().lower() in ('1', 'true', 'yes')


def configured(env=None):
    env = os.environ if env is None else env
    return enabled(env) and bool(str(env.get('DISCORD_BOT_TOKEN') or '').strip())


def valid_cursor(value):
    return value is None or bool(_SNOWFLAKE.fullmatch(str(value)))


def _timestamp(value):
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()
    except (TypeError, ValueError):
        return None


def _price(text):
    """Return the single stated price, or None when absent or ambiguous."""
    values = {float(m.replace(',', '')) for m in _PRICE.findall(text or '')}
    return values.pop() if len(values) == 1 else None


def signal(message):
    """Turn one Discord message dict into a signal, or None when nothing usable is present."""
    if not isinstance(message, dict) or not _SNOWFLAKE.fullmatch(str(message.get('id', ''))):
        return None
    embeds = [e for e in message.get('embeds') or [] if isinstance(e, dict)]
    title = (str(message.get('content') or '').split('\n', 1)[0].strip()
             or next((str(e.get('title') or '').strip() for e in embeds if e.get('title')), ''))
    if not title:
        return None
    links = [str(e.get('url')) for e in embeds if e.get('url')] + _URL.findall(str(message.get('content') or ''))
    merchant = next((u for u in map(store_links.merchant_url, links) if u), None)
    candidates = [u for u in dict.fromkeys(links) if store_links.web_url(u)
                  and not store_links.on_domain(u, ('reddit.com', 'redd.it', 'discord.com', 'discord.gg'))]
    cat = _CATEGORY.match(title)
    return {
        'message_id': str(message['id']),
        'title': title[:300],
        'category_hint': cat.group(1).strip().lower() if cat else None,
        'stated_price': _price(title),
        'published_ts': _timestamp(message.get('timestamp')),
        'merchant_url': merchant,
        # Short or unknown links (a.co, amzn.to) are kept for later resolution; no network here.
        'store_candidates': candidates[:5],
        'origin': 'discord_follow',
        'verified': False,
    }


def fetch(channel_id=None, after=None, token=None, session=requests, env=None):
    """One bounded GET of new messages after the cursor. Returns signals and the next cursor."""
    env = os.environ if env is None else env
    if not enabled(env):
        return {'enabled': False, 'signals': [], 'cursor': after, 'notes': ['DISCORD_SIGNALS_ENABLED off; no request']}
    token = token if token is not None else env.get('DISCORD_BOT_TOKEN')
    channel_id = str(channel_id if channel_id is not None else (env.get('DISCORD_SIGNALS_CHANNEL_ID') or DEFAULT_CHANNEL_ID))
    if not token or not _SNOWFLAKE.fullmatch(channel_id):
        return {'enabled': True, 'signals': [], 'cursor': after, 'notes': ['token or channel id missing; no request']}
    if after is not None and not _SNOWFLAKE.fullmatch(str(after)):
        raise ValueError('invalid cursor')
    params = {'limit': BATCH_LIMIT}
    if after:
        params['after'] = str(after)
    try:
        r = session.get(API + '/channels/' + channel_id + '/messages', params=params,
                        headers={'Authorization': 'Bot ' + token, 'User-Agent': 'usasales-signals (read-only, 1.0)'},
                        timeout=(3, 7), allow_redirects=False)
        if r.status_code == 429:
            return {'enabled': True, 'signals': [], 'cursor': after, 'notes': ['HTTP 429'],
                    'retry_after': r.headers.get('Retry-After')}
        if r.status_code != 200:
            return {'enabled': True, 'signals': [], 'cursor': after, 'notes': ['HTTP ' + str(r.status_code)]}
        data = r.json()
        if not isinstance(data, list):
            raise ValueError('unexpected payload')
    except (requests.RequestException, ValueError):
        return {'enabled': True, 'signals': [], 'cursor': after, 'notes': ['Discord request/response unavailable']}
    ids = [int(m['id']) for m in data if isinstance(m, dict) and _SNOWFLAKE.fullmatch(str(m.get('id', '')))]
    cursor = str(max(ids + ([int(after)] if after else []))) if ids else after
    signals = [s for s in (signal(m) for m in sorted(data, key=lambda m: int(m.get('id', 0)) if isinstance(m, dict) and _SNOWFLAKE.fullmatch(str(m.get('id', ''))) else 0)) if s]
    return {'enabled': True, 'signals': signals, 'cursor': cursor, 'notes': []}


def entry(sig):
    """Map a signal to a normalized feed entry: an unverified hint, price taken only from the title."""
    url = sig.get('merchant_url') or next(iter(sig.get('store_candidates') or []), '')
    return {'item_id': 'discord:' + sig['message_id'], 'url': url, 'discuss_url': '',
            'store_candidates': list(sig.get('store_candidates') or []), 'image_url': None,
            'title': sig['title'], 'summary': '', 'published_ts': sig.get('published_ts'),
            'expired': bool(re.search(r'\b(expired|sold out|out of stock|oos)\b', sig['title'], re.I)),
            'community_score': None, 'flair': ''}
