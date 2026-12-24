"""Read-only WuWa version discovery from the official Japanese website data."""
import argparse
import datetime as dt
import html
import json
import re
import unicodedata
from urllib.request import Request, urlopen

BASE = 'https://hw-media-cdn-mingchao.kurogame.com/akiwebsite/website2.0/json/G152/jp/'
ARTICLES = 'https://wutheringwaves.kurogames.com/jp/main/news/detail/'
TITLE = re.compile(r'『鳴潮』\s*Ver\.?\s*(\d+\.\d+(?:\.\d+)?)\s*メンテナンスのお知らせ', re.I)
LAUNCH = re.compile(r'Ver\.?\s*(\d+\.\d+(?:\.\d+)?)「([^」]{1,120})」が、\s*(\d{1,2})月(\d{1,2})日に配信開始!')
STAMP = r'(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*(\d{1,2}):(\d{2})'
WINDOW = re.compile(
    r'メンテナンス日時\s*:\s*' + STAMP + r'\s*[~〜～–－-]\s*' + STAMP
    + r'\s*\(\s*(UTC\s*\+\s*8|日本標準時)\s*\)'
)
JST = dt.timezone(dt.timedelta(hours=9))
MAX_BYTES = 2 * 1024 * 1024
MAX_ARTICLES = 4


def normal(value):
    return unicodedata.normalize('NFKC', html.unescape(value or ''))


def read_json(path, opener=urlopen):
    if path != 'MainMenu.json' and not re.fullmatch(r'article/[1-9][0-9]{0,11}\.json', path):
        raise ValueError('invalid official feed path')
    url = BASE + path
    with opener(Request(url, headers={'User-Agent': 'GameEventCalendar/1.0'}), timeout=8) as response:
        if response.geturl() != url:
            raise ValueError('unexpected redirect')
        payload = response.read(MAX_BYTES + 1)
    if len(payload) > MAX_BYTES:
        raise ValueError('response too large')
    obj = json.loads(payload)
    if not isinstance(obj, dict):
        raise ValueError('expected object')
    return obj


def select_notices(feed, now, include_names=False):
    articles = feed['article']
    if not isinstance(articles, list):
        raise ValueError('expected article list')
    notices, launches = {}, {}
    for item in articles:
        if not isinstance(item, dict):
            continue
        title = normal(item.get('articleTitle')).strip()
        match, launch = TITLE.fullmatch(title), LAUNCH.fullmatch(title)
        aid = item.get('articleId')
        if not (match or launch) or type(aid) is not int or not 0 < aid < 10**12:
            continue
        # CMS publication date is not an effective date.
        publication = dt.datetime.strptime(item['startTime'], '%Y-%m-%d %H:%M:%S')
        if publication.date() > now.date():
            continue
        if launch:
            evidence = (int(launch[3]), int(launch[4]), aid)
            if include_names:
                evidence += (launch[2],)
            launches.setdefault(launch[1], set()).add(evidence)
            continue
        record = (publication, match[1], title)
        if aid in notices and notices[aid] != record:
            raise ValueError('conflicting list records')
        notices[aid] = record
    ordered = sorted(notices, key=lambda aid: (notices[aid][0], aid), reverse=True)
    return [(aid, *notices[aid][1:]) for aid in ordered[:MAX_ARTICLES]], launches


def parse_notice(article, aid, version_hint, title_hint):
    title = normal(article.get('articleTitle')).strip()
    if article.get('articleId') != aid or title != title_hint or not TITLE.fullmatch(title):
        raise ValueError('article identity mismatch')
    body = normal(re.sub(r'<[^>]*>', ' ', article['articleContent']))
    windows = set()
    for match in WINDOW.finditer(body):
        fields = match.groups()
        zone = JST if fields[-1] == '日本標準時' else dt.timezone(dt.timedelta(hours=8))
        start = dt.datetime(*map(int, fields[:5]), tzinfo=zone).astimezone(JST)
        end = dt.datetime(*map(int, fields[5:10]), tzinfo=zone).astimezone(JST)
        if not dt.timedelta(0) < end - start <= dt.timedelta(days=1):
            raise ValueError('invalid maintenance range')
        windows.add((start, end))
    if len(windows) != 1:
        raise ValueError('missing or conflicting maintenance range')
    start, end = windows.pop()
    return {'version': version_hint, 'official_url': ARTICLES + str(aid),
            'region': 'JP', 'scheduled_maintenance_start': start.isoformat(),
            'scheduled_maintenance_end': end.isoformat(), 'effective_from': None}


def discover(now=None, fetch=read_json):
    now = (now or dt.datetime.now(JST)).astimezone(JST)
    result = {'game': 'wuwa', 'status': 'undetermined', 'candidate': None, 'next': None,
              'checked_at': now.isoformat(), 'read_only': True, 'changed': False, 'errors': []}
    try:
        notices, launches = select_notices(fetch('MainMenu.json'), now, include_names=True)
        if not notices:
            raise ValueError('no version notices in official feed')
        active, future = {}, {}
        windows = []
        for aid, version, title in notices:
            row = parse_notice(fetch(f'article/{aid}.json'), aid, version, title)
            start = dt.datetime.fromisoformat(row['scheduled_maintenance_start'])
            end = dt.datetime.fromisoformat(row['scheduled_maintenance_end'])
            if version in launches:
                dates = {(month, day) for month, day, _, _ in launches[version]}
                if dates != {(end.month, end.day)}:
                    raise ValueError('launch announcement conflicts with schedule')
                names = {name for _, _, _, name in launches[version]}
                if len(names) != 1:
                    raise ValueError('conflicting release names')
                row['release_name'] = names.pop()
                row['announced_release_date'] = end.date().isoformat()
                row['launch_evidence_url'] = ARTICLES + str(min(i for _, _, i, _ in launches[version]))
                row['evidence_kind'] = 'wuwa_maintenance_and_launch_announcement'
            windows.append((start, end))
            group = active if end <= now else future
            if version in active or version in future:
                raise ValueError('multiple distinct notices identify same version')
            group[version] = row
        chronological = sorted((*active.values(), *future.values()), key=lambda row: row['scheduled_maintenance_end'])
        versions = [tuple(map(int, row['version'].split('.'))) for row in chronological]
        if versions != sorted(set(versions)):
            raise ValueError('version sequence conflicts with maintenance dates')
        if future:
            result['next'] = dict(min(future.values(), key=lambda r: r['scheduled_maintenance_start']),
                                  status='scheduled')
        if any(start <= now < end for start, end in windows):
            result['status'] = 'maintenance'
        elif active:
            candidate = max(active.values(), key=lambda r: r['scheduled_maintenance_end'])
            end = dt.datetime.fromisoformat(candidate['scheduled_maintenance_end'])
            if end.date() == now.date():
                result.update(status='undetermined', next=dict(candidate, status='availability_unconfirmed'))
            else:
                result.update(status='current_estimate', candidate=candidate)
    except (ValueError, TypeError, KeyError, OSError, AttributeError) as exc:
        result.update(status='undetermined', candidate=None, next=None, errors=[str(exc)])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true', required=True,
                        help='print discovery JSON without writing any data')
    parser.parse_args(argv)
    print(json.dumps(discover(), ensure_ascii=False))


if __name__ == '__main__':
    main()
