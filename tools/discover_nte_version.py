"""Read-only NTE major-version discovery from its Japanese official news."""
import argparse
import datetime as dt
from html import unescape
from html.parser import HTMLParser
import json
import re
import sys
import unicodedata
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

NEWS = 'https://nte.perfectworld.com/jp/article/news/gamenews/index.html'
BROADCAST = 'https://nte.perfectworld.com/jp/article/news/gamebroad/index.html'
ARTICLE = re.compile(r'/jp/article/news/(?:gamenews|gamebroad)/[0-9]{8}/[0-9]+[.]html')
PRELOAD = re.compile(r'Ver[.]([0-9]+(?:[.][0-9]+)+) PC版事前ダウンロード開始')
JST = dt.timezone(dt.timedelta(hours=9))
TITLE = re.compile(r'Ver[.]([0-9]+(?:[.][0-9]+)+)\s*「([^」]{1,100})」\s*アップデートのお知らせ')
WINDOW = re.compile(
    r'メンテナンス時間\s*:\s*(20[0-9]{2})年([0-9]{1,2})月([0-9]{1,2})日\s*'
    r'([0-9]{1,2}):([0-9]{2})\s*[-–〜～~]\s*([0-9]{1,2}):([0-9]{2})\s*\(JST\)'
)
LIMIT = 512 * 1024


def clean(text):
    return ' '.join(unicodedata.normalize('NFKC', unescape(text)).split())


def official(url):
    actual = urlsplit(url)
    return (actual.scheme == 'https' and actual.netloc == 'nte.perfectworld.com'
            and not actual.query and not actual.fragment
            and (url in (NEWS, BROADCAST) or ARTICLE.fullmatch(actual.path) is not None))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(url):
    if not official(url):
        raise ValueError('nonofficial NTE source')
    request = Request(url, headers={'User-Agent': 'GameEventCalendar/1.0'})
    with build_opener(NoRedirect).open(request, timeout=10) as response:
        if response.headers.get_content_type() != 'text/html':
            raise ValueError('NTE source returned non-HTML')
        data = response.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError('NTE source exceeded size limit')
    return data.decode('utf-8')


class NewsParser(HTMLParser):
    def __init__(self, listing_url=NEWS):
        super().__init__()
        self.listing_url = listing_url
        self.url = None
        self.in_title = False
        self.parts = []
        self.rows = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'a':
            try:
                candidate = urljoin(self.listing_url, attrs.get('href') or '')
                self.url = candidate if (candidate != self.listing_url and official(candidate)
                                         and candidate.startswith(self.listing_url.rsplit('/',1)[0]+'/')) else None
            except ValueError:
                self.url = None
        elif self.url and tag == 'h2' and 'title' in (attrs.get('class') or '').split():
            self.in_title = True
            self.parts = []

    def handle_data(self, data):
        if self.in_title:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if self.in_title and tag == 'h2':
            self.rows.append((self.url, clean(''.join(self.parts))))
            self.in_title = False
        elif tag == 'a':
            self.url = None
            self.in_title = False


class PatchParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_title = False
        self.lang_ja = False
        self.depth = 0
        self.title = []
        self.body = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'html':
            self.lang_ja = (attrs.get('lang') or '').lower() in {'ja', 'ja-jp'}
        elif tag == 'h1' and 'articleTitle' in (attrs.get('class') or '').split():
            self.in_title = True
        elif tag == 'div':
            if self.depth:
                self.depth += 1
            elif 'articleContent' in (attrs.get('class') or '').split():
                self.depth = 1
        elif self.depth and tag in {'p', 'br', 'li'}:
            self.body.append(' ')

    def handle_endtag(self, tag):
        if tag == 'div' and self.depth:
            self.depth -= 1
        elif tag == 'h1':
            self.in_title = False
        elif self.depth and tag in {'p', 'li'}:
            self.body.append(' ')

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        elif self.depth:
            self.body.append(data)


def patch_details(html, listing_title, url):
    if not official(url) or '/gamenews/' not in url or url == NEWS:
        raise ValueError('nonofficial NTE article')
    parser = PatchParser()
    parser.feed(html)
    title = clean(''.join(parser.title))
    match = TITLE.fullmatch(title)
    if not parser.lang_ja or title != listing_title or not match:
        raise ValueError('NTE Japanese listing/article title mismatch')

    version, release_name = match.groups()
    body = clean(''.join(parser.body))
    opening = re.compile(
        r'メンテナンス完了後、\s*新?\s*Ver[.]' + re.escape(version)
        + r'\s*「' + re.escape(release_name)
        + r'」\s*(?:をお楽しみいただけます|が(?:開放|公開|配信開始)されます)'
    )
    windows = set(WINDOW.findall(body))
    if not opening.search(body) or len(windows) != 1:
        raise ValueError('no unique JST date tied to a full version rollout')
    year, month, day, start_h, start_m, end_h, end_m = map(int, next(iter(windows)))
    when = dt.date(year, month, day)
    if not dt.time(start_h, start_m) < dt.time(end_h, end_m):
        raise ValueError('invalid JST maintenance interval')
    return {
        'version': version, 'release_name': release_name, 'official_url': url,
        'region': 'JP', 'announced_release_date': when.isoformat(),
        'effective_from': None, 'evidence_kind': 'jp_patch_notes_after_maintenance',
        'scheduled_maintenance_start': dt.datetime.combine(when, dt.time(start_h, start_m), JST).isoformat(),
        'scheduled_maintenance_end': dt.datetime.combine(when, dt.time(end_h, end_m), JST).isoformat(),
    }


def preload_details(source, listing_title, url):
    if not official(url) or '/gamebroad/' not in url or url == BROADCAST:
        raise ValueError('nonofficial NTE predownload article')
    parser = PatchParser(); parser.feed(source)
    title = clean(''.join(parser.title))
    match = PRELOAD.fullmatch(title)
    if not parser.lang_ja or title != listing_title or not match:
        raise ValueError('NTE predownload identity mismatch')
    version = match[1]
    body = clean(''.join(parser.body))
    name = re.search(r'Ver[.]' + re.escape(version) + r'「([^」]+)」のPC版事前ダウンロード', body)
    windows = set(re.compile(WINDOW.pattern.replace('メンテナンス時間','アップデートメンテナンス日時')).findall(body))
    if not name or len(windows) != 1:
        raise ValueError('NTE predownload maintenance scope unverified')
    year, month, day, sh, sm, eh, em = map(int, windows.pop())
    start = dt.datetime(year, month, day, sh, sm, tzinfo=JST)
    end = dt.datetime(year, month, day, eh, em, tzinfo=JST)
    if end <= start:
        raise ValueError('invalid NTE predownload maintenance interval')
    return dict(version=version, release_name=name[1], region='JP', official_url=url,
                announced_release_date=start.date().isoformat(),
                scheduled_maintenance_start=start.isoformat(), scheduled_maintenance_end=end.isoformat(),
                effective_from=None, evidence_kind='nte_official_predownload_schedule')


def latest_preload(get):
    listing = NewsParser(BROADCAST); listing.feed(get(BROADCAST))
    rows = list(dict.fromkeys((url,title) for url,title in listing.rows if PRELOAD.fullmatch(title)))
    if not rows:
        return None
    if len(rows)>8:
        raise ValueError('unexpected NTE predownload article count')
    items = [preload_details(get(url), title, url) for url,title in rows]
    newest = max(items,key=lambda item:tuple(map(int,item['version'].split('.'))))
    if sum(item['version']==newest['version'] for item in items)!=1:
        raise ValueError('conflicting NTE predownload articles')
    return newest

def discover(*, now=None, get=fetch, get_broadcast=None):
    now = (now or dt.datetime.now(JST)).astimezone(JST)
    if get_broadcast is None and get is fetch:
        get_broadcast = fetch
    result = {
        'game': 'nte', 'status': 'unverified', 'checked_at': now.isoformat(),
        'read_only': True, 'changed': False, 'listing_url': NEWS,
        'candidate': None, 'next': None, 'errors': [],
    }
    try:
        listing = NewsParser()
        listing.feed(get(NEWS))
        # Literal title match excludes weekly maintenance and version-themed promos.
        rows = list(dict.fromkeys((url, title) for url, title in listing.rows
                                 if TITLE.fullmatch(title)))
        if not rows or len(rows) > 8:
            raise ValueError('unexpected full version article count')
        articles = [patch_details(get(url), title, url) for url, title in rows]
        versions = {}
        for item in articles:
            key = tuple(map(int, item['version'].split('.')))
            if key in versions and any(item[field] != versions[key][field]
                                       for field in ('release_name', 'announced_release_date')):
                raise ValueError('conflicting release evidence')
            versions.setdefault(key, item)
        ordered = sorted(versions.items())
        dates = [item['announced_release_date'] for _, item in ordered]
        if dates != sorted(set(dates)):
            raise ValueError('dates and version sequence conflict')
        released = [item for _, item in ordered if item['announced_release_date'] < now.date().isoformat()]
        pending = [item for _, item in ordered if item['announced_release_date'] >= now.date().isoformat()]
        if pending:
            result['next'] = dict(pending[0], status='preview')
        # On launch day, a maintenance notice alone cannot confirm actual availability.
        if released and not (pending and pending[0]['announced_release_date'] == now.date().isoformat()):
            result['candidate'] = dict(released[-1], status='current_estimate')
            result['status'] = 'current_estimate'
        elif pending and not released:
            result['status'] = 'preview'
        preload = latest_preload(get_broadcast) if get_broadcast is not None else None
        if preload:
            key = tuple(map(int, preload['version'].split('.')))
            if key in versions:
                if any(preload[field] != versions[key][field] for field in ('release_name','announced_release_date','scheduled_maintenance_start','scheduled_maintenance_end')):
                    raise ValueError('NTE predownload and patch dates conflict')
            elif key > ordered[-1][0]:
                if preload['announced_release_date'] <= ordered[-1][1]['announced_release_date']:
                    raise ValueError('NTE predownload version date conflict')
                result['next'] = dict(preload, status='preview')
                if preload['announced_release_date'] <= now.date().isoformat():
                    result.update(status='unverified',candidate=None)

    except (OSError, ValueError) as exc:
        result.update(status='unverified', candidate=None, next=None, errors=[str(exc)])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true', required=True,
                        help='print discovery JSON without writing any data')
    parser.parse_args(argv)
    print(json.dumps(discover(), ensure_ascii=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
