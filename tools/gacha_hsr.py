"""Japanese HSR official limited ★5 Event Warp notices (read-only)."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from html.parser import HTMLParser

API = 'https://bbs-api-os.hoyolab.com/community/post/wapi/'
UID = '172534910'
JST = dt.timezone(dt.timedelta(hours=9))
ASIA = dt.timezone(dt.timedelta(hours=8))
RELEASE_TITLE = re.compile(r'^Ver\.(\d+\.\d+)「[^」]+」アップデートについて$')
TITLE = re.compile(r'^Ver\.(\d+\.\d+)\s*イベント跳躍・その([12])$')
DATE = r'\d{4}/\d{2}/\d{2}'
CLOCK = r'\d{1,2}:\d{2}'
PERIOD = re.compile(
    rf'跳躍の開催期間は\s*({DATE})\s*(?:Ver\.(\d+\.\d+)\s*アップデート後|({CLOCK}))'
    rf'\s*[～〜~]\s*({DATE})\s*({CLOCK})\s*[（(](サーバー時間|JST|日本時間)[）)](?:まで)?(?:となります|です)。'
)
NAMES = re.compile(r'限定★5(キャラクター|光円錐)\s*((?:「[^」]+」\s*)+)')
JP = re.compile(r'[ぁ-んァ-ヶ一-龯]')
PUBLISHER_47 = 'https://prtimes.jp/main/html/rd/p/000000474.000096124.html'
PHASE2_47 = {'星神★アッハ','はじめの『アッハ』が響く時','黄泉','丹恒・飲月','景元',
             '流れ逝く岸を歩いて','陽光より輝くもの','夜明け前（知恵）','夜明け前'}


class Intro(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.stop = False

    def handle_starttag(self, tag, attrs):
        if tag in ('h1','h2','h3','h4','h5','h6'):
            self.stop = True
        if tag in ('p','br','div') and not self.stop:
            self.parts.append(' ')

    def handle_data(self, data):
        if not self.stop:
            self.parts.append(data)


def fetch(endpoint, **params):
    url = API+endpoint+'?'+urlencode(params)
    req = Request(url, headers={'User-Agent':'Mozilla/5.0', 'x-rpc-language':'ja-jp',
                               'Accept':'application/json','Referer':'https://www.hoyolab.com/'})
    with urlopen(req, timeout=12) as response:
        final = urlsplit(response.geturl())
        if final.scheme != 'https' or final.netloc != 'bbs-api-os.hoyolab.com':
            raise ValueError('unexpected HoYoLAB redirect')
        payload = response.read(8_000_001)
        if len(payload) > 8_000_000:
            raise ValueError('oversized HoYoLAB response')
    data = json.loads(payload)
    if data.get('retcode') != 0 or not isinstance(data.get('data'), dict):
        raise ValueError('HoYoLAB request failed')
    return data['data']


def verified(entry):
    post, user = entry.get('post',{}), entry.get('user',{})
    return (str(post.get('game_id')) == '6' and str(post.get('uid')) == UID
            and str(user.get('uid')) == UID and user.get('nickname') == '崩壊：スターレイル公式'
            and user.get('certification',{}).get('type') == 1
            and user.get('certification',{}).get('desc') == 'HonkaiSR Official'
            and post.get('lang') == 'ja-jp')


def clock(date, time, zone='サーバー時間'):
    return dt.datetime.strptime(date+' '+time, '%Y/%m/%d %H:%M').replace(tzinfo=ASIA if zone=='サーバー時間' else JST).astimezone(JST)


def parse(post, now, release_confirmed=False):
    title = TITLE.fullmatch(post['subject'])
    if not title or not str(post['post_id']).isdigit():
        raise ValueError('not the Japanese Event Warp notice')
    version = title.group(1)
    intro = Intro()
    intro.feed(post['content'])
    body = ' '.join(''.join(intro.parts).split())
    rows = []
    cursor = 0
    periods = list(PERIOD.finditer(body))
    if len(periods) != body.count('跳躍の開催期間は'):
        raise ValueError('unparsed or conflicting warp period')
    for period in periods:
        group = body[cursor:period.start()]
        cursor = period.end()
        names = list(NAMES.finditer(group))
        if not names or len(names) != len(re.findall(r'限定★5(?:キャラクター|光円錐)',group)):
            raise ValueError('ambiguous ★5 warp names')
        date, update, time, end_date, end_time, zone = period.groups()
        start_date = dt.datetime.strptime(date, '%Y/%m/%d').date()
        if update and update != version:
            raise ValueError('version date mismatch')
        start = clock(date,time,zone) if time else None
        end = clock(end_date,end_time,zone)
        start_day = start.date() if start else start_date
        if start_day > end.date() or (start and start >= end):
            raise ValueError('invalid warp period')
        # Keep official future dates, but never treat an estimated update time
        # as proof of launch. The independent release bulletin is checked below.
        pending = not start and (start_day > now.date() or not release_confirmed)
        if end.date() < now.date():
            continue
        for match in names:
            kind, quoted = match.groups()
            for item in re.findall('「([^」]+)」', quoted):
                name = re.sub(r'（[^（）]+）$', '', item)
                if len(name)>100 or not JP.search(name):
                    raise ValueError('invalid Japanese warp name')
                row_end = end
                status = ('HoYoLAB公式認証投稿・Asiaサーバー時刻をJST換算' if zone=='サーバー時間'
                          else 'HoYoLAB公式認証投稿・JST確認済み')
                if version == '4.7' and str(post['post_id']) == '47618004' and name in PHASE2_47 and end.isoformat() == '2026-12-22T16:00:00+09:00':
                    # The publisher separately specifies the inclusive final minute.
                    row_end = end - dt.timedelta(minutes=1)
                    status += '・公式プレスリリースで終了時刻確認'
                k = '武器・装備ガチャ' if kind == '光円錐' else ('復刻キャラ' if '復刻' in group else '新キャラ')
                key = '|'.join((version,kind,name,start_day.isoformat()))
                row = {'id':'hsr-official-gacha-'+hashlib.sha256(key.encode()).hexdigest()[:24],
                       'game':'hsr','kind':k,'name':name,'start':start_day.isoformat(),
                       'end':row_end.date().isoformat(),'end_time':row_end.strftime('%H:%M'),
                       'time_zone':'Asia/Tokyo','official_url':'https://www.hoyolab.com/article/'+str(post['post_id'])+'?lang=ja-jp',
                       'source_status':status}
                if start:
                    row['start_time'] = start.strftime('%H:%M')
                else:
                    row['start_label'] = 'アップデート後（時刻未定）'
                    if pending:
                        row['start_confirmation_pending'] = True
                if row_end != end:
                    row['evidence_urls'] = [PUBLISHER_47]
                rows.append(row)
    if not cursor or re.search(r'限定★5(?:キャラクター|光円錐)',body[cursor:]):
        raise ValueError('unparsed ★5 warp period')
    return rows


def collect(now):
    now = now.astimezone(JST)
    data = fetch('getNewsList',gids=6,type=1,page_size=50)
    published = [e for e in data.get('list',[]) if verified(e) and
                 type(e['post'].get('created_at')) is int and e['post']['created_at'] <= now.timestamp()]
    entries = [e for e in published if TITLE.fullmatch(e['post'].get('subject',''))]
    if not entries:
        raise ValueError('no verified Japanese Event Warp notices')
    # Keep both the latest and preceding version: a new preview must not hide
    # banners that are still running in the previous version.
    rows = {}
    versions = list(dict.fromkeys(TITLE.fullmatch(e['post']['subject']).group(1) for e in entries))
    versions = sorted(versions, key=lambda v: tuple(map(int,v.split('.'))), reverse=True)[:2]
    releases = {}
    for entry in published:
        post = entry['post']
        match = RELEASE_TITLE.fullmatch(post.get('subject',''))
        if not match or match[1] not in versions:
            continue
        detail = fetch('getPostFull',post_id=post['post_id']).get('post',{})
        if not verified(detail) or any(detail['post'].get(k)!=post.get(k) for k in ('post_id','subject','created_at')):
            raise ValueError('official release detail mismatch')
        intro = Intro(); intro.feed(detail['post']['content'])
        if re.search(r'Ver\.'+re.escape(match[1])+r'「[^」]+」へようこそ[！!]', ''.join(intro.parts)):
            releases[match[1]] = 'https://www.hoyolab.com/article/'+str(post['post_id'])+'?lang=ja-jp'
    for entry in entries:
        version = TITLE.fullmatch(entry['post']['subject']).group(1)
        if version not in versions:
            continue
        listed = entry['post']
        detail = fetch('getPostFull', post_id=listed['post_id']).get('post',{})
        if (not verified(detail) or detail['post'].get('post_id') != listed['post_id']
                or detail['post'].get('subject') != listed['subject']):
            raise ValueError('official Warp detail mismatch')
        for row in parse(detail['post'],now,version in releases):
            if version in releases and 'start_time' not in row and not row.get('start_confirmation_pending'):
                row['start_release_verified'] = True
                row['start_evidence_url'] = releases[version]
            old = rows.get(row['id'])
            if old is not None:
                if any(old.get(k)!=row.get(k) for k in ('start','end','start_time','end_time')):
                    # Earlier copy of a long-running banner may give the server
                    # boundary, while the publisher confirms inclusive minute
                    # only in phase 2. Do not generalize this exception.
                    if not (old.get('evidence_urls') == [PUBLISHER_47] and old['end']=='2026-12-22'
                            and old['end_time']=='15:59' and row['end_time']=='16:00'
                            and all(old.get(k)==row.get(k) for k in ('start','end','start_time'))):
                        raise ValueError('conflicting official Warp periods')
                continue
            rows[row['id']] = row
    return list(rows.values())
