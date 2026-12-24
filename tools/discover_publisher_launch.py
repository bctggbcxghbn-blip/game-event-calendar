"""Corroborate official JP launch dates with publisher-owned PR TIMES RSS.

Only the exact publisher, article identity, matching game/version/name/date,
and affirmative launch wording can turn a scheduled release into a confirmed
observation. No launch clock is inferred from a maintenance or press timestamp.
"""
import datetime as dt
from html.parser import HTMLParser
import json
import re
import unicodedata
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import xml.etree.ElementTree as ET

JST = dt.timezone(dt.timedelta(hours=9))
PUBLISHERS = {
    'genshin': ('96124', '株式会社COGNOSPHERE', '『原神』'),
    'hsr': ('96124', '株式会社COGNOSPHERE', '『崩壊：スターレイル』'),
    'nte': ('146166', 'PERFECT WORLD GAMES (SINGAPORE) PTE. LTD.', '『NTE: Neverness to Everness』'),
}
KINDS = {'genshin': 'official_release_article_and_maintenance_date',
         'hsr': 'hsr_official_release_and_maintenance', 'nte': 'jp_patch_notes_after_maintenance'}
RSS = 'http://purl.org/rss/1.0/'
DC = 'http://purl.org/dc/elements/1.1/'
LIMIT = 1_500_000


def clean(value):
    return ' '.join(unicodedata.normalize('NFKC', value).split())


def article_url(game, url):
    if not isinstance(url, str):
        return None
    try:
        p = urlsplit(url)
    except ValueError:
        return None
    cid = PUBLISHERS[game][0].zfill(9)
    if (p.scheme == 'https' and p.netloc in ('prtimes.jp', 'prtimes.com')
            and not p.query and not p.fragment
            and re.fullmatch(r'/main/html/rd/p/[0-9]{9}\.' + cid + r'\.html', p.path)):
        return 'https://prtimes.com' + p.path
    return None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(url):
    request = Request(url, headers={'User-Agent': 'GameEventCalendar/1.0'})
    # One bounded retry for transient fetch errors; never accept a redirect
    # or invalid response merely because a previous request failed.
    for attempt in range(2):
        try:
            with build_opener(NoRedirect).open(request, timeout=12) as response:
                if response.geturl() != url:
                    raise ValueError('publisher redirect')
                data = response.read(LIMIT + 1)
            if len(data) > LIMIT:
                raise ValueError('oversized publisher response')
            return data
        except (OSError, TimeoutError):
            if attempt:
                raise


def stamp(value):
    try:
        t = dt.datetime.fromisoformat(value)
        return t.astimezone(JST) if t.utcoffset() is not None else None
    except (ValueError, TypeError, OverflowError):
        return None


class Article(HTMLParser):
    def __init__(self):
        super().__init__()
        self.japanese = False
        self.in_ld = False
        self.ld = []
        self.snippets = []
        self.body = False
        self.in_p = False
        self.intro = []
        self.done = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'html':
            self.japanese = attrs.get('lang', '').lower() in ('ja', 'ja-jp')
        if tag == 'script' and attrs.get('type') == 'application/ld+json':
            self.in_ld = True
            self.ld = []
        if attrs.get('id') == 'press-release-body':
            self.body = True
        if self.body and not self.done:
            if tag == 'p':
                self.in_p = True
            elif tag in ('h1','h2','h3','h4','h5','h6'):
                self.done = True

    def handle_endtag(self, tag):
        if tag == 'script' and self.in_ld:
            self.in_ld = False
            self.snippets.append(''.join(self.ld))
        if tag == 'p' and self.in_p:
            self.in_p = False
            if clean(''.join(self.intro)):
                self.done = True
            else:
                self.intro = []

    def handle_data(self, text):
        if self.in_ld:
            self.ld.append(text)
        if self.in_p and not self.done:
            self.intro.append(text)


def launch_text(game, row, body):
    day = dt.date.fromisoformat(row['announced_release_date'])
    date = rf'{day.year}年0?{day.month}月0?{day.day}日(?:\([^)]{{1,3}}\))?'
    version = re.escape('Ver.' + row['version'] + '「' + clean(row['release_name']) + '」')
    title = re.escape(clean(PUBLISHERS[game][2]))
    if game == 'genshin':
        # The publisher sometimes omits the year in the first paragraph;
        # the article and RSS publication date must still agree exactly.
        md = rf'(?:{day.year}年)?0?{day.month}月0?{day.day}日(?:\([^)]{{1,3}}\))?'
        pattern = rf'『原神(?:\(げんしん\))?』において、\s*本日\s*{md}\s*に\s*{version}をリリースしました'
    elif game == 'hsr':
        pattern = rf'{title}において、\s*{date}\s*より、\s*{version}へアップデートしたことをお知らせ'
    else:
        pattern = rf'{title}(?:\(以下、[^)]*\))?の最新アップデート\s*{version}が本日\s*{date}\s*より配信開始することをお知らせ'
    return re.search(pattern, clean(body)) is not None


def verify_article(game, row, url, title, published, content):
    page = Article()
    page.feed(content.decode('utf-8') if isinstance(content, bytes) else content)
    if not page.japanese or not launch_text(game, row, ''.join(page.intro)):
        return False
    news = []
    for snippet in page.snippets:
        data = json.loads(snippet)
        for obj in data if isinstance(data, list) else [data]:
            if isinstance(obj, dict) and obj.get('@type') == 'NewsArticle':
                news.append(obj)
    if len(news) != 1:
        return False
    item = news[0]
    # PR TIMES article metadata is a local JST wall-clock; the RSS gives the
    # explicit offset and must agree second-for-second.
    p = item.get('datePublished')
    try:
        pt = dt.datetime.fromisoformat(p)
        pt = pt.replace(tzinfo=JST) if pt.tzinfo is None else pt.astimezone(JST)
    except (TypeError, ValueError, OverflowError):
        return False
    return (item.get('author', {}).get('name') == PUBLISHERS[game][1]
            and item.get('publisher', {}).get('name') == 'PR TIMES'
            and article_url(game, item.get('mainEntityOfPage', {}).get('@id')) == url
            and item.get('headline') == title and pt == published)


def corroborate(game, outcome, now, get=fetch):
    if (game not in PUBLISHERS or outcome.get('game') != game or outcome.get('errors')
            or outcome.get('read_only') is not True or outcome.get('changed') is not False):
        return outcome
    now = now.astimezone(JST)
    # A pending release already due takes precedence over an older candidate;
    # do not confuse a future preview with a completed release.
    upcoming = outcome.get('next')
    if isinstance(upcoming, dict) and upcoming.get('status') == 'availability_unconfirmed':
        row = upcoming
    else:
        row = outcome.get('candidate')
    if outcome.get('status') not in ('current_estimate','unverified','undetermined'):
        return outcome
    if (not isinstance(row, dict) or row.get('evidence_kind') != KINDS[game]
            or row.get('region') != 'JP' or not row.get('release_name')
            or row.get('effective_from') is not None):
        return outcome
    try:
        day = dt.date.fromisoformat(row['announced_release_date'])
        start = stamp(row.get('scheduled_maintenance_start'))
        threshold = stamp(row.get('scheduled_maintenance_end')) if game == 'nte' else start
        if (start is None or threshold is None or start.date() != day or threshold.date() != day
                or not start <= threshold <= now or day > now.date()):
            return outcome
        cid, author, game_title = PUBLISHERS[game]
        xml = get(f'https://prtimes.com/companyrdf.php?company_id={cid}')
        root = ET.fromstring(xml)
        hits = []
        for item in root.findall(f'{{{RSS}}}item'):
            title = item.findtext(f'{{{RSS}}}title', '')
            published = stamp(item.findtext(f'{{{DC}}}date'))
            url = article_url(game, item.findtext(f'{{{RSS}}}link'))
            if (not title.startswith(game_title) or published is None or published.date() != day
                    or not threshold <= published <= now or not url
                    or item.findtext(f'{{{DC}}}corp') != author):
                continue
            desc = item.findtext(f'{{{RSS}}}description', '')
            # Feed is only a discovery filter; full verified article confirms.
            version_token = r'Ver[.]' + re.escape(row['version']) + r'「'
            # RSS descriptions may truncate the release name. Require the
            # exact version token at discovery; the entire named release and
            # affirmative wording are still mandatory in the actual article.
            if not re.search(version_token, title + '\n' + desc):
                continue
            hits.append((url, title, published))
        hits = list(dict.fromkeys(hits))
        if len(hits) > 12:
            raise ValueError('unexpected publisher candidates')
        verified = [(url, published) for url, title, published in hits
                    if verify_article(game, row, url, title, published, get(url))]
        if len(verified) != 1:
            return outcome
        url, published = verified[0]
        candidate = dict(row, status='official', evidence_kind='publisher_confirmed_launch',
                         source_url=url, publisher_published_at=published.isoformat(),
                         availability_confirmed_at=now.isoformat(), playable_from=None)
        upcoming = outcome.get('next')
        if isinstance(upcoming, dict) and upcoming.get('version') == row['version']:
            upcoming = None
        return dict(outcome, status='current', candidate=candidate, next=upcoming)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ET.ParseError, OverflowError):
        # Preserve original source-specific conservative result on failure.
        return dict(outcome, publisher_launch_error='source_unavailable_or_invalid')
