"""Japanese WuWa gacha notices. Never infer banner clocks from maintenance."""
from __future__ import annotations

import datetime as dt
import hashlib
from html.parser import HTMLParser
import re

from .discover_wuwa_version import ARTICLES, JST, normal, read_json, select_notices, parse_notice

NOTICE = re.compile(r'『鳴潮』\s*Ver\.?\s*(\d+\.\d+)\s*共鳴者・武器集音\(イベント\)\s*第[一二三四1234]期')
COLLAB_TITLE = '『鳴潮』×『サイバーパンク: エッジランナーズ』コラボ集音 復刻情報'
COLLAB_IMAGE = 'https://hw-media-cdn-mingchao.kurogame.com/object/1796832000000/wtb23kjflv0qazy3a2-1796905331909.jpg'
# The official JP image under #5882 has four individually labeled sections,
# each explicitly dated after Ver.4.0 update through 2027-02-01 12:59 JST.
# Reviewed raw JPEG SHA256: 71921382e2c4de6ed5dd8f526dfd40311e4b2aeb6137760f0557579fc429a09f.
# The timestamped CDN resource key identifies this reviewed image. Do not reuse
# this transcription for another article or asset.
COLLAB = (('共鳴者', 'ルーシー'), ('共鳴者', 'レベッカ'),
          ('武器', 'スペクトラル・トリガー'), ('武器', 'スカル・ポッパー'))
HEAD = re.compile(r'^(共鳴者|武器)集音\((?:イベント|コラボ)\)\s*(?:[—―-]+\s*)?「[^」]+」\s*$', re.M)
STAMP = r'(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*(\d{1,2}):(\d{2})'
PERIOD = re.compile(r'✦開催期間✦\s*(?:Ver\.?\s*(\d+\.\d+)\s*(?:の)?アップデート後|' + STAMP + r')\s*[~〜–－-]\s*' + STAMP + r'\s*\(日本標準時\)')


class ArticleHTML(HTMLParser):
    def __init__(self, body):
        super().__init__(convert_charrefs=True)
        self.parts, self.images = [], set()
        self.feed(body)

    def handle_starttag(self, tag, attrs):
        if tag in ('p', 'div', 'br', 'li', 'h1', 'h2', 'h3'):
            self.parts.append('\n')
        if tag == 'img':
            self.images.add(dict(attrs).get('src'))

    def handle_endtag(self, tag):
        if tag in ('p', 'div', 'li', 'h1', 'h2', 'h3'):
            self.parts.append('\n')

    def handle_data(self, value):
        self.parts.append(value)

    @property
    def text(self):
        return '\n'.join(normal(line).strip() for line in ''.join(self.parts).splitlines())


def event(aid, typ, name, start, end, start_clock=None, end_clock=None, collab=False):
    if start > end or (end - start).days > 120:
        raise ValueError('invalid banner period')
    digest = hashlib.sha256((typ + name).encode()).hexdigest()[:16]
    row = dict(id=f'wuwa-official-{aid}-{digest}', game='wuwa',
               kind=f'{typ}集音' + ('（コラボ）' if collab else '（イベント）'),
               name=name, start=start.isoformat(), end=end.isoformat(),
               official_url=ARTICLES + str(aid),
               source_status='公式日本語告知・開始時刻未確定' if start_clock is None else '公式日本語告知・JST確認済み',
               time_zone='JST')
    if start_clock:
        row['start_time'] = start_clock
    if end_clock:
        row['end_time'] = end_clock
    return row


def article_identity(article, aid, title):
    if article.get('articleId') != aid or normal(article.get('articleTitle')).strip() != title:
        raise ValueError('article identity mismatch')
    return ArticleHTML(article['articleContent'])


def parse_banner(article, aid, title, launch_dates):
    version = NOTICE.fullmatch(title)[1]
    body = article_identity(article, aid, title).text
    heads = list(HEAD.finditer(body))
    result = []
    for i, heading in enumerate(heads):
        section = body[heading.end():heads[i+1].start() if i+1 < len(heads) else len(body)]
        typ = heading[1]
        names = set(re.findall(r'イベント期間中、\s*星5' + typ + r'「([^」]+)」', section))
        periods = {m.groups() for m in PERIOD.finditer(section)}
        if len(names) != 1 or len(periods) != 1:
            continue
        name, fields = names.pop(), periods.pop()
        after, explicit, end_fields = fields[0], fields[1:6], fields[6:11]
        end = dt.datetime(*map(int, end_fields))
        if after:
            if after != version or after not in launch_dates:
                continue
            start, start_clock = launch_dates[after], None
        else:
            start_dt = dt.datetime(*map(int, explicit))
            start, start_clock = start_dt.date(), start_dt.strftime('%H:%M')
        result.append(event(aid, typ, name, start, end.date(), start_clock, end.strftime('%H:%M')))
    return result


def parse_collab(article, aid, title, launch_dates):
    body = article_identity(article, aid, title)
    if (aid != 5882 or title != COLLAB_TITLE or COLLAB_IMAGE not in body.images
            or launch_dates.get('4.0') != dt.date(2026, 12, 22)):
        return []
    return [event(aid, typ, name, launch_dates['4.0'], dt.date(2027, 2, 1),
                  end_clock='12:59', collab=True) for typ, name in COLLAB]


def collect(now, fetch=read_json):
    now = now.astimezone(JST)
    feed = fetch('MainMenu.json')
    notices, launches = select_notices(feed, now)
    articles = {}
    for item in feed['article']:
        aid = item.get('articleId')
        if type(aid) is not int or aid <= 0:
            continue
        title = normal(item.get('articleTitle')).strip()
        if not NOTICE.fullmatch(title) and not (aid == 5882 and title == COLLAB_TITLE):
            continue
        publication = dt.datetime.strptime(item['startTime'], '%Y-%m-%d %H:%M:%S').date()
        if not now.date() - dt.timedelta(days=65) <= publication <= now.date():
            continue
        if aid in articles and articles[aid] != title:
            raise ValueError('conflicting notice titles')
        articles[aid] = title
    # Fetch only the maintenance notices necessary for still-relevant banners.
    # Expired banners must not make a new update depend on unrelated older
    # maintenance articles; preserving prior rows is the caller's job.
    bodies = {}
    required_versions = set()
    for aid, title in sorted(articles.items()):
        if aid == 5882 and now.date() > dt.date(2027, 2, 1):
            continue
        article = fetch(f'article/{aid}.json')
        body = article_identity(article, aid, title)
        bodies[aid] = article
        if aid == 5882:
            required_versions.add('4.0')
        else:
            for match in PERIOD.finditer(body.text):
                fields = match.groups()
                if fields[0] and dt.datetime(*map(int, fields[6:11])).date() >= now.date():
                    required_versions.add(fields[0])
    launch_dates = {}
    for aid, version, title in notices:
        # Both maintenance date and independent official release announcement
        # must agree. Maintenance is NOT proof of actual playable start time.
        if version not in required_versions or version not in launches:
            continue
        row = parse_notice(fetch(f'article/{aid}.json'), aid, version, title)
        end = dt.datetime.fromisoformat(row['scheduled_maintenance_end']).date()
        dates = {(m, d) for m, d, _ in launches[version]}
        if dates == {(end.month, end.day)}:
            if version in launch_dates and launch_dates[version] != end:
                raise ValueError('conflicting version start dates')
            launch_dates[version] = end

    result = []
    for aid, article in sorted(bodies.items()):
        title = articles[aid]
        rows = (parse_banner(article, aid, title, launch_dates) if NOTICE.fullmatch(title)
                else parse_collab(article, aid, title, launch_dates))
        result.extend(row for row in rows if dt.date.fromisoformat(row['end']) >= now.date())
    return result
