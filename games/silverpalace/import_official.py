"""Silver Palace public Japanese news importer. Dry-run by default.

Official frontend GET endpoints; bounded discovery, no game login or private API.
Image-only roadmap entries are individually reviewed and pinned by image hash;
new image layouts never produce guessed dates.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import hashlib
from html import unescape
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from event_dates import valid_event_dates
from tools.calendar_source_health import output_json

GAME = 'silverpalace'
JST = dt.timezone(dt.timedelta(hours=9))
BASE = 'https://silverpalace.elementagames.com'
API = BASE + '/server/index.php/home/'
ARTICLE = BASE + '/ja-jp/newsDetail?id='
ASSETS = 'https://s.elementagames.com'
ROADMAP = '209'
IMAGES = {
    ASSETS + '/official/image/20261205/cc7e8aa314d74badafc705d4e5b705c5.jpg':
        '7c0245da640b63c4d64ae1194f4f4d43eca7e1d4840c2a9e2c5d60e41969b8d8',
    ASSETS + '/official/image/20261211/150aa6cc37d444c982de7e403f298bed.jpg':
        'a6f302115eccb788a6d3bb831b529519cacaf12ec7f7efc907ee84ee0c33611f',
}
LAUNCH = '2026-12-14'
LAUNCH_CLOCK = '12:00'
UNKNOWN_ZONE = 'サーバー時間（地域差あり）'
MARKER = '公式開始日確認済み・終了日未定'
MAX_BYTES = 2_000_000
MAX_PAGES = 10
MAX_DETAILS = 35
JP = re.compile(r'[\u3040-\u30ff\u3400-\u9fff]')
ID = re.compile(r'[1-9][0-9]{0,8}')
GAME_VERSION = re.compile(r'Ver\.(\d+\.\d+)\s*確認済みの不具合について[-－](\d{4}/\d{1,2}/\d{1,2})')
DATE = r'20\d{2}[年/]\d{1,2}[月/]\d{1,2}日?'
CLOCK = r'(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?'
STAMP = re.compile(rf'(?P<date>{DATE})(?:\s+(?P<clock>{CLOCK}))?(?:\s*[（(](?P<zone>JST|UTC\+8|サーバー時間)[）)])?')
PERIOD_HEADING = re.compile(r'◇?\s*【(?:開催|イベント|販売|メンテナンス)期間】')
PICKUP_HEADING = re.compile(r'◇?\s*【ピックアップ対象】')
GACHA_TITLE = re.compile(r'期間限定(?P<family>演目|モノローグ)「(?P<banner>[^」]+)」(?:開幕|開催)')
RANGE = re.compile(r'\s*[~〜～–—－-]\s*')
# Stable identity for previews and later detail matching.
GACHA_KINDS = ('ガチャ（新規・復刻未確認）', '武器・装備ガチャ')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('official redirect rejected')


def get_bytes(url, limit=MAX_BYTES):
    u = urlsplit(url)
    if u.scheme != 'https' or u.netloc not in (urlsplit(BASE).netloc, urlsplit(ASSETS).netloc):
        raise ValueError('unexpected official host')
    request = Request(url, headers={'User-Agent': 'GameEventCalendar/1.0', 'Accept': 'application/json,image/jpeg,*/*'})
    with build_opener(NoRedirect()).open(request, timeout=8) as response:
        if response.geturl() != url:
            raise ValueError('unexpected official redirect')
        raw = response.read(limit + 1)
    if not raw or len(raw) > limit:
        raise ValueError('empty/oversized official response')
    return raw


def get_json(endpoint, **params):
    data = json.loads(get_bytes(API + endpoint + '?' + urlencode(params)))
    if not isinstance(data, dict) or data.get('code') != 0 or not isinstance(data.get('data'), dict):
        raise ValueError('official response rejected')
    return data['data']


def day(value):
    return dt.date.fromisoformat(str(value).replace('年', '-').replace('月', '-').replace('日', '').replace('/', '-')) if re.fullmatch(r'20\d{2}-\d{2}-\d{2}', str(value)) else dt.datetime.strptime(str(value).replace('年', '/').replace('月', '/').replace('日', ''), '%Y/%m/%d').date()


def listing_row(row):
    if not isinstance(row, dict):
        raise ValueError('invalid news row')
    article_id = row.get('id')
    title, category, published = row.get('title'), row.get('category'), row.get('publish_date')
    if (not isinstance(article_id, str) or not ID.fullmatch(article_id)
            or not isinstance(title, str) or not title.strip() or len(title) > 200
            or category not in ('news', 'announcements', 'events')
            or not isinstance(published, str) or not re.fullmatch(r'20\d{2}-\d{2}-\d{2}', published)):
        raise ValueError('invalid official listing identity')
    day(published)
    if row.get('is_draft') not in (None, 0, '0', False):
        return None
    return dict(id=article_id, title=title, category=category, publish_date=published)


def relevant(row):
    title, category = row['title'], row['category']
    return (category == 'events' or GAME_VERSION.fullmatch(title)
            or any(s in title for s in ('贈り物', '特別補給', '開発チームからの手紙', 'メンテナンス', '配布', 'ログイン')))


def collect_listing(now, getter=get_json):
    cutoff = now.date() - dt.timedelta(days=90)
    found = {}
    total = None
    for page in range(1, MAX_PAGES + 1):
        data = getter('news_list', lang='ja-jp', page=page, size=10)
        rows = data.get('list')
        pages = data.get('total_page')
        if (type(pages) is not int or pages < 1 or not isinstance(rows, list)
                or len(rows) > 10 or str(data.get('current_page')) != str(page)
                or (page <= pages and not rows)):
            raise ValueError('invalid official listing pagination')
        if total is not None and pages != total:
            raise ValueError('listing changed during scan')
        total = pages
        actual = [item for raw in rows if (item := listing_row(raw)) is not None]
        for row in actual:
            published = day(row['publish_date'])
            if published > now.date():
                continue
            if row['id'] in found and found[row['id']] != row:
                raise ValueError('contradictory article listing')
            if published >= cutoff and relevant(row):
                found[row['id']] = row
        if page == pages or (actual and all(day(r['publish_date']) < cutoff for r in actual)):
            break
    else:
        raise ValueError('official listing exceeded safety limit')
    if not found or len(found) > MAX_DETAILS:
        raise ValueError('no recent Japanese notices or too many candidates')
    return found


def detail(row, getter=get_json):
    data = getter('news_detail', id=row['id'])
    for key, value in row.items():
        if data.get(key) != value:
            raise ValueError('list/detail mismatch: ' + row['id'])
    content = data.get('content')
    if not isinstance(content, str) or not content.strip() or not JP.search(data['title'] + content):
        raise ValueError('invalid Japanese article: ' + row['id'])
    return data


def article_lines(content):
    text = re.sub(r'<(?:script|style)\b[^>]*>.*?</(?:script|style)\s*>', '', content, flags=re.I | re.S)
    text = re.sub(r'</?(?:p|h[1-6]|li|div|br|tr|td)\b[^>]*>', '\n', text, flags=re.I)
    text = unescape(re.sub(r'<[^>]+>', '', text))
    return [' '.join(line.split()) for line in text.splitlines() if line.strip()]


def clean_line(line):
    return line.lstrip('◆※◇ ').strip()


def stamp(text, *, is_start=False, allow_launch=False, reviewed_start=None):
    text = clean_line(text)
    if is_start and allow_launch and text in ('サーバーオープン後', 'Ver.1.0開始後'):
        return {'date': LAUNCH, 'clock': LAUNCH_CLOCK, 'zone': 'JST', 'label': text}
    if is_start and reviewed_start and re.fullmatch(r'(?:Ver\.\d+\.\d+開始後|バージョン開始後|メンテナンス終了後|バージョンアップ後)',text):
        return {'date':reviewed_start,'label':text+'・時刻未確認'}
    match = STAMP.fullmatch(text)
    if not match:
        return None
    result = {'date': day(match['date']).isoformat()}
    if match['clock']:
        clock = match['clock'].split(':')
        clock[0] = clock[0].zfill(2)
        result['clock'] = ':'.join(clock)
        result['zone'] = match['zone'] if match['zone'] in ('JST', 'UTC+8') else UNKNOWN_ZONE
    return result


def pair(line, *, allow_launch=False, reviewed_start=None):
    # Date ranges in the official section, not arbitrary dates in body prose.
    parts = RANGE.split(clean_line(line), maxsplit=1)
    if len(parts) != 2:
        return None
    start = stamp(parts[0], is_start=True, allow_launch=allow_launch,reviewed_start=reviewed_start)
    # The #377 post includes a literal maintenance condition after the timestamp.
    end_text = re.sub(r'\s*バージョンアップに伴うメンテナンス開始前まで$', '', parts[1])
    end = stamp(end_text)
    return (start, end) if start and end and start['date'] <= end['date'] else None


def unique_period(lines, allow_launch, reviewed_start=None):
    values = []
    for index, line in enumerate(lines):
        if PERIOD_HEADING.fullmatch(line) and index + 1 < len(lines):
            raw = lines[index + 1]
            period = pair(raw, allow_launch=allow_launch,reviewed_start=reviewed_start)
            if period:
                values.append(period)
    if len(values) > 1 and any(x != values[0] for x in values):
        raise ValueError('conflicting explicit event periods')
    return values[0] if values else None


def event_id(key):
    return 'silverpalace-' + hashlib.sha256(key.encode()).hexdigest()[:20]


def make_row(article, name, kind, start, end, *, banner=None, rarity=None, preview=False, key=None, note=None):
    aid = article['id']
    row = dict(id=event_id(key or f'{aid}|{kind}|{name}'), game=GAME,
               name=name, kind=kind, start=start['date'], end=end['date'] if end else None,
               official_url=ARTICLE+aid, source_status='公式日本語告知・日程確認済み')
    if banner:
        row['banner_title'] = banner
    if rarity:
        row['rarity'] = rarity
    if kind in GACHA_KINDS:
        row['gacha_status'] = '新規・復刻未確認'
    for side, entry in (('start', start), ('end', end)):
        if entry:
            if entry.get('clock'):
                row[side+'_time'] = entry['clock']
                row[side+'_time_zone'] = entry['zone']
            elif entry.get('label'):
                row[side+'_label'] = entry['label']
    if any(row.get(side+'_time_zone') == UNKNOWN_ZONE for side in ('start', 'end')):
        row['source_status'] = '公式日本語告知・サーバー時刻の地域差あり'
    if preview:
        row['start_confirmation_pending'] = True
        row['roadmap_preview'] = True
    if not end:
        row['source_status'] = MARKER
        row['end_note'] = note or '終了日時未発表'
    elif note:
        row['end_note'] = note
    if not valid_event_dates(row):
        raise ValueError('invalid official event dates')
    return row


def parse_pickup(lines, family):
    indexes = [i for i, line in enumerate(lines) if PICKUP_HEADING.fullmatch(line)]
    if len(indexes) != 1 or indexes[0]+1 >= len(lines):
        raise ValueError('pickup section missing/ambiguous')
    subject = 'キャラクター' if family == '演目' else 'モーティヴ'
    line = clean_line(lines[indexes[0]+1])
    groups = re.split(r'\s*[／/]\s*', line)
    picked = []
    for group in groups:
        m = re.fullmatch(rf'(?:限定)?★([45]){subject}((?:「[^」]+」)+)', group)
        if not m:
            raise ValueError('unrecognized pickup list')
        picked.extend((name, int(m[1])) for name in re.findall('「([^」]+)」', m[2]))
    if sum(rarity == 5 for _, rarity in picked) != 1 or len(set(picked)) != len(picked):
        raise ValueError('unexpected featured pickups')
    return picked


def parse_detail(article, roadmap=()):
    title, aid = article['title'], article['id']
    lines = article_lines(article['content'])
    allow_launch = article['publish_date'] <= LAUNCH
    gacha = GACHA_TITLE.fullmatch(title)
    name = re.sub(r'^「(.+)」について$',r'\1',title)
    matching = {r['start'] for r in roadmap if ((gacha and r.get('banner_title')==gacha['banner']) or (not gacha and r['name']==name)) and r['start']>=article['publish_date']}
    period = unique_period(lines, allow_launch, next(iter(matching)) if len(matching)==1 else None)
    if gacha:
        if not period:
            # Do not create a guessed timed record for a layout/relative start we
            # cannot parse. Existing roadmap or previous official result survives.
            raise ValueError('unconfirmed gacha period: ' + aid)
        kind = GACHA_KINDS[0 if gacha['family'] == '演目' else 1]
        return [make_row(article, name, kind, *period, banner=gacha['banner'], rarity=rarity)
                for name, rarity in parse_pickup(lines, gacha['family'])]
    if article['category'] == 'events' and not period and any(PERIOD_HEADING.fullmatch(line) for line in lines):
        raise ValueError('unconfirmed event period: '+aid)
    if article['category'] == 'events' and period:
        name = re.sub(r'^「(.+)」について$', r'\1', title)
        kind = 'イベント'
        if 'ログイン' in title:
            kind = 'ログイン'
        elif any(w in title for w in ('ブレインストーミング', 'メビウス回廊', 'ヒルベルトホテル')):
            kind = 'チャレンジ'
        elif title == '「宵闇の星」について':
            name = '宵闇の星（衣装・馬の抽選）'
            kind = 'ガチャ'
        return [make_row(article, name, kind, *period)]
    if aid == '377':
        # Verified dated gift section (not the future version discussion).
        dates = [pair(clean_line(line).removeprefix('配布期間：')) for line in lines
                 if clean_line(line).startswith('配布期間：')]
        dates = [x for x in dates if x]
        if len(dates)!=1 or not all(any(word in line for line in lines) for word in ('アシスタントの履歴書・★5', '無心の謎集・★5')):
            raise ValueError('gift evidence changed')
        return [make_row(article, '★5選択チケット・各種弾の配布', 'イベント', *dates[0],
                         note='受取条件：第一幕第二節「事件ファイル」クリア、撃幕解放')]
    if aid in ('317','341'):
        starts=[stamp(clean_line(line).removeprefix('配布期間：').split('～')[0])
                for line in lines if clean_line(line).startswith('配布期間：') and 'メンテナンス開始前' in line]
        deadlines=[stamp(re.search(rf'({DATE}\s+{CLOCK}[（(]JST[）)])までに', line)[1])
                   for line in lines if line.startswith('配布条件：') and re.search(rf'({DATE}\s+{CLOCK}[（(]JST[）)])までに', line)]
        if len(starts)!=1 or not starts[0] or len(deadlines)!=1 or not deadlines[0]:
            raise ValueError('gift deadline evidence changed')
        return [make_row(article, title+'（受取条件の期限）', 'イベント', starts[0], deadlines[0],
                         note='公式の受取条件締切。配布は次回メンテナンス開始前まで')]
    # Future announcements with a well-defined publication period in text.
    if article['category'] in ('news', 'announcements'):
        if 'メンテナンス' in title and period:
            return [make_row(article,title,'メンテナンス',*period)]
        for line in lines:
            if clean_line(line).startswith('配布期間：'):
                p = pair(clean_line(line).removeprefix('配布期間：'), allow_launch=allow_launch)
                if p:
                    return [make_row(article, title, 'イベント', *p)]
    return []


# Hand-reviewed starts from the official two JP roadmap images. No image-derived
# end clock/end date is guessed. Detailed announcements supersede previews.
ROADMAP_ROWS = (
    ('開幕ログイン', 'ログイン', '2026-12-14', None),
    ('協力者の初舞台・シンデレラ', 'イベント', '2026-12-14', None),
    ('レッドローズ', GACHA_KINDS[0], '2027-01-04', '血染めの聖像に咲くバラ'),
    ('バラの血戦（モーティヴ告知）', GACHA_KINDS[1], '2027-01-04', 'バラの血戦'),
    ('ブンゼン', GACHA_KINDS[0], '2027-01-25', 'トワイライト・モーニングスター'),
    ('願わぬ帰路（モーティヴ告知）', GACHA_KINDS[1], '2027-01-25', '願わぬ帰路'),
    ('協力者の初舞台・レッドローズ', 'イベント', '2027-01-04', None),
    ('協力者の初舞台・ブンゼン', 'イベント', '2027-01-25', None),
    ('愛と凋零', 'ストーリー', '2027-01-04', None),
    ('降霊の謎', 'ストーリー', '2027-01-25', None),
    ('心躍る夜', 'イベント', '2027-01-25', None),
    ('紙の上の冒険パズル', 'イベント', '2027-01-30', None),
    ('デイリー調達', 'イベント', '2027-01-17', None),
    ('デイリー調達', 'イベント', '2027-02-10', None),
    ('ブレインストーミング・第1期', 'チャレンジ', '2026-12-14', None),
    ('ブレインストーミング・第2期', 'チャレンジ', '2027-01-11', None),
    ('ブレインストーミング・思考整理', 'チャレンジ', '2027-01-25', None),
    ('ブレインストーミング・潮汐効果', 'チャレンジ', '2027-02-08', None),
    ('メビウス回廊', 'チャレンジ', '2027-01-25', None),
)


def reviewed_roadmap(article, now, fetch=get_bytes):
    if article['id'] != ROADMAP or article['title'] != 'イベントカレンダー':
        return []
    if not all(url in article['content'] for url in IMAGES):
        return []
    if any(hashlib.sha256(fetch(url)).hexdigest() != digest for url,digest in IMAGES.items()):
        return []
    return [dict(make_row(article, name, kind, {'date':start}, None, banner=banner,
                          preview=True, key=f'roadmap|{kind}|{name}|{start}'),
                 open_end_checked_on=now.date().isoformat()) for name,kind,start,banner in ROADMAP_ROWS]


def version_candidate(articles, now):
    current = []
    for article in articles:
        match = GAME_VERSION.fullmatch(article['title'])
        if not match or day(match[2]) != day(article['publish_date']):
            continue
        # Only a published current in-game issue notice, not version teaser.
        if '現在、ゲーム内で' not in '\n'.join(article_lines(article['content'])):
            continue
        when = day(article['publish_date'])
        if not now.date()-dt.timedelta(days=45) <= when <= now.date():
            continue
        current.append((when, tuple(map(int, match[1].split('.'))), article))
    if not current:
        return None
    latest = max(x[0] for x in current)
    candidates = [x for x in current if x[0]==latest]
    if len({x[1] for x in candidates}) != 1:
        raise ValueError('conflicting current versions')
    _, parts, article = candidates[0]
    version = '.'.join(map(str, parts))
    if version == '1.0' and now >= dt.datetime(2027,1,25,7,tzinfo=JST):
        return None
    return dict(version=version, release_name='灰へと還るシンデレラ' if version=='1.0' else None,
                version_kind='numeric', status='official', official_url=ARTICLE+article['id'],
                checked_at=now.isoformat(), effective_from=now.isoformat(),
                expires_at='2027-01-25T07:00:00+09:00' if version=='1.0' else None, region='JP')


def collect(now, getter=get_json, fetch=get_bytes):
    listing = collect_listing(now, getter)
    with ThreadPoolExecutor(max_workers=4) as pool:
        articles = list(pool.map(lambda row: detail(row,getter), listing.values()))
    roadmap = []
    for article in articles:
        if article['id']==ROADMAP:
            roadmap=reviewed_roadmap(article,now,fetch)
    rows=list(roadmap)
    for article in articles:
        rows.extend(parse_detail(article,roadmap))
    if not any(row.get('end') for row in rows):
        raise ValueError('no confirmed calendar rows; preserve previous data')
    return rows, version_candidate(articles, now)


def same_preview(official, preview):
    if (official.get('game') != GAME or preview.get('game') != GAME
            or not preview.get('roadmap_preview') or official.get('roadmap_preview')
            or official['start'] != preview['start']):
        return False
    if official['kind'] in GACHA_KINDS and preview['kind'] in GACHA_KINDS:
        return official['kind']==preview['kind'] and bool(official.get('banner_title')) and official.get('banner_title')==preview.get('banner_title')
    return official['name']==preview['name']


def reconcile(existing, candidates):
    if not isinstance(existing,list) or any(not valid_event_dates(row) for row in existing):
        raise ValueError('invalid existing event data')
    ids = {row['id']: row for row in existing}
    if len(ids) != len(existing):
        raise ValueError('duplicate existing id')
    if len({row['id'] for row in candidates})!=len(candidates):
        raise ValueError('duplicate candidate id')
    for row in candidates:
        if row['game'] != GAME or not valid_event_dates(row):
            raise ValueError('invalid silverpalace row')
        if row['id'] in ids and ids[row['id']]['game']!=GAME:
            raise ValueError('cross-game id conflict')
        ids[row['id']] = row
    all_rows=list(ids.values())
    result=[row for row in all_rows if not row.get('roadmap_preview') or row.get('game')!=GAME
            or not any(same_preview(other,row) for other in all_rows)]
    return sorted(result,key=lambda e:(e['start'],e['game'],e['name']))


def merge_version(existing, candidate):
    if not isinstance(existing,dict):
        raise ValueError('invalid versions')
    result=dict(existing)
    previous=existing.get(GAME,{})
    if candidate and not previous.get('manual_override'):
        old=tuple(map(int,previous['version'].split('.'))) if previous.get('version') and re.fullmatch(r'\d+\.\d+',previous['version']) else ()
        new=tuple(map(int,candidate['version'].split('.')))
        if new>=old:
            # Preserve initial observation, update check only after evidence.
            if new==old and previous.get('effective_from'):
                candidate=dict(candidate,effective_from=previous['effective_from'])
            result[GAME]=candidate
    return result


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--now')
    parser.add_argument('--root',type=Path,default=ROOT)
    parser.add_argument('--report',type=Path)
    args=parser.parse_args(argv)
    now=dt.datetime.fromisoformat(args.now).astimezone(JST) if args.now else dt.datetime.now(JST)
    events_path,versions_path=args.root/'events.json',args.root/'versions_ja.json'
    before=json.loads(events_path.read_bytes()); versions=json.loads(versions_path.read_bytes())
    candidates,version=collect(now)
    proposed=reconcile(before,candidates)
    after_versions=merge_version(versions,version)
    report=dict(status='ready',game=GAME,read_only=not args.apply,rows=[row for row in proposed if row['game']==GAME],
                candidate_count=len(candidates),before=len(before),after=len(proposed),version=version)
    # Existing files are sorted with a slightly different tie order; compare
    # other games by identity, not sort position.
    report['other_games_preserved']={x['id']:x for x in before if x['game']!=GAME}=={x['id']:x for x in proposed if x['game']!=GAME}
    if not report['other_games_preserved']:
        raise ValueError('unexpected changes to other games')
    if args.apply:
        output_json(events_path,proposed)
        output_json(versions_path,after_versions)
    if args.report:
        output_json(args.report,report)
    print(json.dumps(report,ensure_ascii=False))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
