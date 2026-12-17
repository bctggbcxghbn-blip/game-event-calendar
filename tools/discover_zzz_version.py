"""Read-only Japanese ZZZ version check using the publisher's Steam news."""
import argparse
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import json
import re
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

APP_ID = 4162040
CLAN_ID = '46096005'
CLAN_STEAM_ID = '103582791475617413'
NEWS_ROOT = f'https://store.steampowered.com/news/app/{APP_ID}'
LIST_URL = NEWS_ROOT + '?l=japanese'
JST = timezone(timedelta(hours=9))
GID = re.compile(r'[0-9]{16,20}')
TITLE = re.compile(r'Ver\.([0-9]{1,3}\.[0-9]{1,3})「([^「」\n]{1,120})」アップデート詳細')
TIME = r'(20[0-9]{2}/[0-9]{2}/[0-9]{2} [0-9]{2}:[0-9]{2})\s*[（(]JST[）)]'
MAX_HTML = 2 * 1024 * 1024


class NewsData(HTMLParser):
    def __init__(self, attribute, page):
        super().__init__()
        self.feed_values = []
        self.attribute = attribute
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        if tag == 'div':
            self.feed_values.extend(v for k, v in attrs if k == self.attribute)

    def read(self):
        if len(self.feed_values) != 1:
            raise ValueError('Steam news data missing or duplicated')
        return json.loads(self.feed_values[0])


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, 'Unexpected Steam redirect', headers, fp)


def fetch(url):
    parts = urlsplit(url)
    if (parts.scheme, parts.netloc, parts.query, parts.fragment) != (
        'https', 'store.steampowered.com', 'l=japanese', '',
    ) or not re.fullmatch(rf'/news/app/{APP_ID}(?:/view/[0-9]{{16,20}})?', parts.path):
        raise ValueError('Not a Japanese ZZZ Steam news URL')
    req = Request(url, headers={'User-Agent': 'GameEventCalendar/1.0'})
    with build_opener(NoRedirect()).open(req, timeout=12) as response:
        data = response.read(MAX_HTML + 1)
    if len(data) > MAX_HTML:
        raise ValueError('Steam news data exceeds size limit')
    return data.decode('utf-8')


def record(event):
    announcement = event.get('announcement_body')
    gid = event.get('gid')
    if (
        type(gid) is not str or not GID.fullmatch(gid)
        or event.get('appid') != APP_ID or event.get('clan_steamid') != CLAN_STEAM_ID
        or event.get('published') != 1 or event.get('hidden') != 0 or event.get('unlisted') != 0
        or event.get('event_type') not in {14, 28}
        or not isinstance(announcement, dict)
        or announcement.get('clanid') != CLAN_ID
        or announcement.get('language') != 10
        or announcement.get('event_gid') != gid
        or announcement.get('hidden') != 0
    ):
        return None
    title = event.get('event_name')
    if not isinstance(title, str) or title != announcement.get('headline'):
        return None
    match = TITLE.fullmatch(title)
    if not match:
        return None
    version, name = match.groups()
    body = announcement.get('body')
    if not isinstance(body, str):
        raise ValueError('Missing Japanese update article')
    start = re.findall(r'[【〖]アップデート開始日時[】〗]\s*' + TIME, body)
    end = re.findall(r'Ver\.' + re.escape(version) + r'は\s*' + TIME + r'\s*をもって終了', body)
    if len(set(start)) != 1 or len(set(end)) != 1:
        raise ValueError('Missing or conflicting dates in Japanese update article')
    timestamp = lambda value: datetime.strptime(value, '%Y/%m/%d %H:%M').replace(tzinfo=JST)
    maintenance, expiry = timestamp(start[0]), timestamp(end[0])
    if not timedelta(days=0) < expiry - maintenance <= timedelta(days=120):
        raise ValueError('Invalid Japanese update period')
    return {
        'article_id': gid,
        'version': version,
        'release_name': name,
        'region': 'JP',
        'release_date': maintenance.date().isoformat(),
        'maintenance_start': maintenance.isoformat(),
        'playable_from': None,
        'expires_at': expiry.isoformat(),
        'source_url': f'{NEWS_ROOT}/view/{gid}?l=japanese',
    }


def select_version(list_html, get_page, now):
    data = NewsData('data-initialevents', list_html).read()
    if not isinstance(data, dict) or data.get('forwardComplete') is not True:
        raise ValueError('Latest Steam news page incomplete')
    docs = data.get('documents')
    events = data.get('events')
    if not isinstance(docs, list) or not isinstance(events, list) or len(events) > 100:
        raise ValueError('Unexpected Steam news listing shape')
    known = {
        (e.get('unique_id'), e.get('event_type'))
        for e in docs
        if isinstance(e, dict) and e.get('appid') == APP_ID and str(e.get('clanid')) == CLAN_ID
        and isinstance(e.get('unique_id'), str) and type(e.get('event_type')) is int
    }
    now = now.astimezone(JST)
    active = []
    for event in events:
        if not isinstance(event, dict):
            continue
        gid, event_type = event.get('gid'), event.get('event_type')
        if not isinstance(gid, str) or type(event_type) is not int or (gid, event_type) not in known:
            continue
        row = record(event)
        if row is None:
            continue
        expiry = datetime.fromisoformat(row['expires_at'])
        release_day = datetime.fromisoformat(row['release_date']).date()
        # Same-day maintenance can overrun. The publisher's posted schedule
        # does not establish an exact playable time.
        if release_day < now.date() and now < expiry:
            active.append(row)

    if len(active) != 1:
        return None
    expected = active[0]
    article = NewsData('data-partnereventstore', get_page(expected['source_url'])).read()
    if not isinstance(article, list) or len(article) != 1 or not isinstance(article[0], dict):
        raise ValueError('Unexpected ZZZ article data')
    if record(article[0]) != expected:
        raise ValueError('Japanese ZZZ listing and article disagree')
    return expected


def run_dry(now=None, get_page=fetch):
    now = now or datetime.now(JST)
    result = {'game': 'zzz', 'read_only': True, 'changed': False, 'status': 'unverified',
              'checked_at': now.isoformat(), 'listing_url': LIST_URL, 'candidate': None}
    try:
        candidate = select_version(get_page(LIST_URL), get_page, now)
    except (OSError, ValueError, TypeError):
        result['reason'] = 'Japanese publisher news unavailable or ambiguous'
        return result
    if candidate is None:
        result['reason'] = 'No single confirmed active version in Japanese publisher news'
        return result
    result['status'] = 'current_estimate'
    result['candidate'] = candidate
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', required=True, action='store_true')
    parser.parse_args()
    print(json.dumps(run_dry(), ensure_ascii=False))


if __name__ == '__main__':
    main()
