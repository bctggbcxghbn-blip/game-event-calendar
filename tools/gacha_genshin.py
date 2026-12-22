"""Japanese publisher wish announcements. Read-only; no guessed update clock/zone."""
import datetime as dt
import hashlib
import re
from urllib.error import URLError

from tools.discover_genshin_version import (
    _api, _article_day, _maintenance_day, _text, MAINTENANCE, RELEASE, JST, NEWS,
)

WISH = re.compile(r'Ver\.(\d+\.\d+)イベント祈願のお知らせ\s*第([1-9]\d*)期')
TITLE = re.compile(r'イベント祈願「[^」]+」[：:]\s*「')
FEATURE = re.compile(r'●\s*イベント期間中[、,]\s*限定\s*★5\s*(キャラクター|武器)\s*((?:「[^」]+」\s*(?:[、,/／]\s*)?)+)の出現確率が大幅にUP[！!]?$')
STAMP = r'(?P<{0}>20\d{{2}}/\d{{1,2}}/\d{{1,2}})\s+(?P<{0}clock>\d{{1,2}}:\d{{2}})'
RANGE = re.compile(r'(?:(?P<version>\d+\.\d+)バージョンアップ後|'+STAMP.format('start')+r')\s*[~～〜–—-]\s*'+STAMP.format('end')+r'(?:\s*\((?P<zone>UTC\+8|JST|日本時間)\))?')
PAR = re.compile(r'<p\b[^>]*>(.*?)</p>', re.I|re.S)
WEAPON = re.compile(r'^(片手剣|両手剣|長柄武器|法器|弓)・(.+)$')
CHARACTER = re.compile(r'^.+・([^・（）]+)（[^（）]+）$')


def identity(row):
    ident = str(row.get('iInfoId',''))
    if not re.fullmatch(r'[1-9]\d{0,11}', ident):
        raise ValueError('invalid official article identity')
    return ident


def _verify(fetch, row):
    cid = identity(row)
    detail = fetch('getContent', iInfoId=cid)
    if (identity(detail) != cid or detail.get('sTitle') != row.get('sTitle') or
            _article_day(detail) != _article_day(row)):
        raise ValueError('official list/detail mismatch')
    return detail


def _window(value, version, release_day):
    m = RANGE.fullmatch(value)
    if not m:
        raise ValueError(f'unrecognised official wish period: {value}')
    # Even unlabelled server clocks must be syntactically valid, never infer JST.
    end = dt.datetime.strptime(m['end']+' '+m['endclock'], '%Y/%m/%d %H:%M')
    start = None
    if m['version']:
        if m['version'] != version or release_day is None:
            raise ValueError('update-relative start without verified launch date')
        start_day = release_day
    else:
        start = dt.datetime.strptime(m['start']+' '+m['startclock'], '%Y/%m/%d %H:%M')
        start_day = start.date()
    if start is not None and start > end:
        raise ValueError('inverted official wish timestamps')
    fields = {}
    if m['zone']:
        src = dt.timezone(dt.timedelta(hours=8)) if m['zone']=='UTC+8' else JST
        end = end.replace(tzinfo=src).astimezone(JST)
        fields['end_time'] = end.strftime('%H:%M')
        fields['time_zone'] = 'JST'
        if start is not None:
            start = start.replace(tzinfo=src).astimezone(JST)
            start_day = start.date()
            fields['start_time'] = start.strftime('%H:%M')
    if not dt.timedelta(0) <= end.date()-start_day <= dt.timedelta(days=90):
        raise ValueError('invalid official wish window')
    return start_day.isoformat(), end.date().isoformat(), fields


def parse_article(detail, release_day=None):
    title = detail.get('sTitle','')
    match = WISH.fullmatch(title)
    if not match:
        raise ValueError('unexpected official wish title')
    version = match[1]
    source = NEWS+'/detail/'+identity(detail)
    lines = [_text(p) for p in PAR.findall(detail.get('sContent',''))]
    heads = [i for i,p in enumerate(lines) if TITLE.match(p)]
    if not heads or heads[0] > 2:
        raise ValueError('no official wish sections')
    sections = [lines[a:b] for a,b in zip(heads,heads[1:]+[len(lines)])]
    out = []
    for section in sections:
        headings = [i for i,p in enumerate(section) if p == '〓祈願期間〓']
        features = [m for p in section if (m:=FEATURE.fullmatch(p))]
        if len(headings)!=1 or headings[0]+1>=len(section) or len(features)!=1:
            raise ValueError('incomplete or ambiguous official wish section')
        start,end,extra = _window(section[headings[0]+1],version,release_day)
        f = features[0]
        kind = 'ガチャ（新規・復刻未確認）' if f[1]=='キャラクター' else '武器・装備ガチャ'
        names = []
        for title_name in re.findall(r'「([^」]+)」',f[2]):
            m = CHARACTER.fullmatch(title_name) if f[1]=='キャラクター' else WEAPON.fullmatch(title_name)
            if not m:
                raise ValueError('unrecognised featured item name')
            names.append(m[1] if f[1]=='キャラクター' else m[2])
        if len(names) != (1 if kind.startswith('ガチャ') else 2) or len(set(names)) != len(names):
            raise ValueError('unexpected featured item count')
        for name in names:
            uid=hashlib.sha256(f'{identity(detail)}|{kind}|{name}'.encode()).hexdigest()[:20]
            status='公式日本語告知・日付のみ・要確認'
            if 'end_time' in extra:
                status='公式日本語告知・JST確認済み' if 'start_time' in extra else '公式日本語告知・開始時刻未定・終了JST'
            out.append(dict(id='official-genshin-gacha-'+uid,game='genshin',kind=kind,name=name,
                            start=start,end=end,official_url=source,source_status=status,**extra))
    if not out or len({x['id'] for x in out})!=len(out):
        raise ValueError('duplicate or empty wish result')
    return out


def _retry_api(operation, **params):
    # The shared API limits a request to 10 seconds. One network retry
    # per request avoids a transient outage without extending discovery forever.
    try:
        return _api(operation, **params)
    except (URLError, TimeoutError):
        return _api(operation, **params)


def collect(now: dt.datetime, fetch=_retry_api):
    if now.tzinfo is None:
        raise ValueError('now must be timezone-aware')
    today=now.astimezone(JST).date()
    listing = fetch('getContentList',iChanId=395,iPageSize=30,iPage=1).get('list')
    wishes = fetch('getContentList',iChanId=396,iPageSize=30,iPage=1).get('list')
    if not isinstance(listing,list) or not listing or not isinstance(wishes,list) or not wishes:
        raise ValueError('official JP lists unavailable')
    releases = []
    for row in listing:
        m=RELEASE.fullmatch(row.get('sTitle',''))
        if not m: continue
        day=_article_day(row)
        if day is None: raise ValueError('unknown launch announcement date')
        # On the maintenance date, day-only launch metadata is valid as a date,
        # but availability isn't inferred from the maintenance start.
        if day>today: continue
        releases.append((m[1],day,row))
    if not releases:
        raise ValueError('no official launched version')
    latest=max((r[0] for r in releases),key=lambda x:tuple(map(int,x.split('.'))))
    current=[(day,row) for version,day,row in releases if version==latest]
    if len({(day,identity(row),row.get('sTitle')) for day,row in current})!=1:
        raise ValueError('contradictory current launch records')
    launch,listed=current[0]
    if any(day>launch for version,day,row in releases):
        raise ValueError('contradictory launch order')
    detail=_verify(fetch,listed)
    if _maintenance_day(detail,MAINTENANCE)!=launch:
        raise ValueError('launch date lacks corroboration')
    # Consider only the current launched version; a later preview needs
    # separate officially verified launch-date evidence, never inferred.
    fresh=[]
    seen={}
    for row in listing+wishes:
        m=WISH.fullmatch(row.get('sTitle',''))
        if not m or m[1]!=latest: continue
        day=_article_day(row)
        if day is None:raise ValueError('wish announcement publication date unknown')
        if day>today:continue
        cid=identity(row)
        signature=(row.get('sTitle'),day)
        if cid in seen:
            if seen[cid]!=signature:
                raise ValueError('conflicting wish listing identities')
            continue
        seen[cid]=signature
        detail=_verify(fetch,row)
        fresh.extend(parse_article(detail,launch))
    active=[x for x in fresh if x['end']>=today.isoformat()]
    if not active:
        raise ValueError('no active/upcoming officially confirmed wish rows')
    if len({x['id'] for x in active})!=len(active):
        raise ValueError('duplicate wish rows')
    signatures = set()
    for row in active:
        key = (row['kind'],row['name'],row['start'])
        if key in signatures:
            raise ValueError('ambiguous duplicated official wish')
        signatures.add(key)
    return active
