"""Strict NTE JP official limited-event discovery from version patch notices."""
import datetime as dt
import hashlib
import re

from tools.discover_nte_version import TITLE, PatchParser, clean, official, NEWS
from tools.gacha_nte import DAY, MAINT, date_after, clock
from event_dates import valid_event_dates

PERIOD = re.compile(
    r'(?:イベント期間|開催期間|割引期間):\s*' + DAY
    + r'\s*(?:(メンテナンス終了後|アップデート後)|(\d{1,2}:\d{2}))\s*[-–—~]\s*'
    + DAY + r'\s*(\d{1,2}:\d{2})\s*\((JST|サーバー時間)\)(?=\s|$)'
)
HEAD = re.compile(r'^\s*(ログインイベント|期間限定イベント|Webチャージイベント)「([^」]{1,80})」\s*')
PASS = re.compile(r'^\s*(Ver\.\d+(?:\.\d+)+)「ハンター褒章」詳細\s*')
DISCOUNT = re.compile(r'^\s*([^「]{1,30})の新コスチューム「([^」]{1,80})」がショップに入荷\s*')
BOX = re.compile(r'(?<!\S)\d+\.\s*新ブラインドボックス「([^」]{1,80})」登場\s*')
GIFT = re.compile(r'あわせて開催される「([^」]{1,40}ギフトイベント)」では')
CHAR = re.compile(r'^\s*(?:新)?限定Sランクキャラ(?:クター)?「([^」]+)」\s*(?:復刻)?(?=\s|$)')


def parse_period(match, published, maintenance):
    sy, sm, sd, relative, st, ey, em, ed, et, zone = match.groups()
    start = date_after(published, sy, sm, sd)
    end = date_after(start, ey, em, ed)
    if relative and start != maintenance:
        raise ValueError('NTE relative event conflicts with maintenance date')
    # Japanese announcements explicitly use extended 24:xx for Hunter Pass.
    # Normalize that calendar spelling, never infer an unannounced clock.
    hours, minutes = map(int, et.split(':'))
    if hours == 24 and 0 <= minutes < 60 and zone == 'JST':
        end += dt.timedelta(days=1)
        et = f'00:{minutes:02d}'
    end_clock = clock(et)
    if not relative and (start == end and clock(st) > end_clock):
        raise ValueError('NTE reversed event clock')
    row = {'start':start.isoformat(), 'end':end.isoformat()}
    if zone == 'JST':
        row.update(time_zone='JST', end_time=end_clock.strftime('%H:%M'),
                   source_status='公式日本語告知・JST（開始時刻未確定）' if relative else '公式日本語告知・JST確認済み')
        if relative:
            row['start_label'] = 'アップデート後（時刻未確定）'
        else:
            row['start_time'] = clock(st).strftime('%H:%M')
    else:
        # No server-region timezone is stated. Retain stated dates and labeled
        # server-clock information without inventing a Japanese local instant.
        row.update(source_status='公式日本語告知・サーバー日付（JST未確認）',
                   end_label=end_clock.strftime('%H:%M')+'（サーバー時間・JST未確認）',
                   start_label='アップデート後（時刻未確定）' if relative else clock(st).strftime('%H:%M')+'（サーバー時間・JST未確認）')
    return row


def candidate(name, kind, timing, version, url):
    if not name or len(name)>100:
        raise ValueError('invalid NTE event name')
    key=hashlib.sha256((name+'|'+timing['start']).encode()).hexdigest()[:20]
    row=dict(id='nte-official-event-'+key,game='nte',kind=kind,name=name,
             official_url=url,source_version=version,**timing)
    if not valid_event_dates(row):
        raise ValueError('invalid NTE event dates')
    return row


def discover_events(html, listing_title, url):
    if not official(url) or url == NEWS or '/gamenews/' not in url:
        raise ValueError('unverified NTE official article')
    parser=PatchParser();parser.feed(html)
    title=clean(''.join(parser.title))
    match=TITLE.fullmatch(title)
    if not parser.lang_ja or title != listing_title or not match:
        raise ValueError('NTE JP article/title mismatch')
    version=match[1]
    published=dt.datetime.strptime(re.search(r'/gamenews/(\d{8})/',url)[1],'%Y%m%d').date()
    body=clean(''.join(parser.body))
    windows=set(MAINT.findall(body))
    if len(windows)!=1:
        raise ValueError('NTE event article lacks unique maintenance anchor')
    my,mm,md,mstart,mend=windows.pop()
    maintenance=date_after(published,my,mm,md)
    if clock(mstart)>=clock(mend):
        raise ValueError('invalid NTE maintenance clock')
    rows=[]
    blocks=body.split('●')[1:]
    for block in blocks:
        heading=HEAD.match(block)
        pass_heading=PASS.match(block)
        discount=DISCOUNT.match(block)
        if heading or pass_heading or discount:
            if heading:
                name=heading[2];kind='ログイン' if heading[1]=='ログインイベント' else 'イベント'
                if name in ('極限昇段戦','バトル・バンケット・強襲'):
                    kind='チャレンジ'
                remainder=block[heading.end():]
            elif pass_heading:
                if pass_heading[1] != 'Ver.'+version:
                    raise ValueError('Hunter Pass version mismatch')
                name=pass_heading[1]+' ハンター褒章';kind='イベント';remainder=block[pass_heading.end():]
            else:
                name=discount[2]+'（割引）';kind='イベント';remainder=block[discount.end():]
            period=PERIOD.match(remainder)
            if not period:
                raise ValueError('NTE labeled event period missing or unsupported: '+name)
            rows.append(candidate(name,kind,parse_period(period,published,maintenance),version,url))
        # Gift event lives inside the official character banner. The explicit
        # "あわせて開催" language establishes the same limited board period.
        gift=GIFT.findall(block)
        if gift and CHAR.match(block):
            if len(set(gift))!=1:
                raise ValueError('multiple NTE gift events in one banner')
            from tools.gacha_nte import PERIOD as BANNER_PERIOD
            banner=BANNER_PERIOD.match(block[CHAR.match(block).end():].lstrip())
            if not banner:
                raise ValueError('NTE gift lacks verified board period')
            # The same parser contract; banner period always explicitly JST.
            class BannerPeriod:
                def groups(self):return (*banner.groups(),'JST')
            rows.append(candidate(gift[0],'イベント',parse_period(BannerPeriod(),published,maintenance),version,url))
    for box in BOX.finditer(body):
        period=PERIOD.match(body[box.end():])
        if not period:
            raise ValueError('NTE limited box lacks explicit period')
        rows.append(candidate(box[1],'イベント',parse_period(period,published,maintenance),version,url))
    ids={r['id'] for r in rows}
    if len(ids)!=len(rows):
        raise ValueError('ambiguous duplicate NTE event identity')
    return rows


def merge_reviewed(existing, incoming):
    """Replace exact same official source/title/date; preserve unrelated rows."""
    if not isinstance(existing,list):
        raise ValueError('events.json must be a list')
    result=list(existing)
    for row in incoming:
        matches=[e for e in result if e.get('id')==row['id'] or
                 (e.get('game')=='nte' and e.get('name')==row['name']
                  and e.get('start')==row['start'] and e.get('official_url')==row['official_url'])]
        for old in matches:
            if old.get('game')!='nte' or old.get('end')!=row['end']:
                raise ValueError('conflicting official NTE event identity')
        result=[e for e in result if e not in matches]+[row]
    return sorted(result,key=lambda e:(e.get('start',''),e.get('game',''),e.get('id','')))
