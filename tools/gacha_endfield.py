"""Conservative Endfield JP banner discovery using the first-party CMS.

Each dedicated notice must identify the featured item and its own period. Named
release dates come from the developer communication, never numeric references,
maintenance guesses or publication timestamps. No calendar files are written.
"""
import datetime as dt
import hashlib
import html
import re
from urllib.parse import urlencode
from tools.verify_endfield_api import _request, _listing_url, _listing_items, API_BASE, APP_CODE

JST = dt.timezone(dt.timedelta(hours=9))
ASIA = dt.timezone(dt.timedelta(hours=8))
TITLE = re.compile(r'(特別スカウト|再現スカウト|再現申請|武庫申請)\s*(?:#\d+)?「([^」]+)」(?:#\d+)?')
WEAPON_TITLE = re.compile(r'^「([^」]+・申請)」期間限定ピックアップについて$')
DATE = r'(20\d{2})[年/](\d{1,2})[月/](\d{1,2})日?'
STAMP = re.compile(r'^'+DATE+r'\s+(\d{1,2}):(\d{2})\s*（サーバー時間）$')
END_STAMP = re.compile(r'^'+DATE+r'\s+(\d{1,2}):(\d{2})\s*（サーバー時間）$')
LAUNCH = re.compile(r'新バージョン「([^」]+)」が\s*'+DATE+r'に公開されます')
TZID = re.compile(r'Asiaサーバーのタイムゾーン\s*[:：]\s*UTC\+8')
FEATURE = re.compile(r'★6(オペレーター|武器)【([^】/]+)】の提供割合が上昇します')
CONDITIONAL = re.compile(r'^(?:バージョンアップメンテナンス前|「特別スカウト」が3回開催されると終了(?:します)?(?:（[^）]+）)?)$')


def text_body(body):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]*>', '', body))).strip()


def fetch_checked(url, request):
    response = request(url)
    if not response.get('ok'):
        raise ValueError('Endfield CMS request failed: '+str(response.get('reason')))
    payload = response.get('payload')
    if not isinstance(payload, dict) or payload.get('code') != 0:
        raise ValueError('Invalid Endfield CMS response')
    return payload


def detail(cid, title, request):
    url = API_BASE+'/'+cid+'?'+urlencode({'lang':'ja-jp','code':APP_CODE})
    article = fetch_checked(url, request).get('data')
    if (not isinstance(article,dict) or article.get('cid') != cid
            or article.get('title') != title or not isinstance(article.get('data'),str)):
        raise ValueError('Endfield article identity mismatch')
    return text_body(article['data'])


def date(groups):
    return dt.date(*map(int,groups))


def release_dates(body):
    dates = {}
    for m in LAUNCH.finditer(body):
        name = m.group(1)
        day = date(m.groups()[1:])
        if name in dates and dates[name] != day:
            raise ValueError('Conflicting Endfield launch dates')
        dates[name] = day
    return dates


def named_parts(title):
    parts = TITLE.findall(title)
    if parts and title.startswith(parts[0][0]):
        return parts
    m = WEAPON_TITLE.fullmatch(title)
    return [('武庫申請', m.group(1))] if m else []


def period(body, releases):
    if not TZID.search(body):
        raise ValueError('No verified Asia server timezone')
    # Dedicated notices' period is immediately followed by the unlock condition.
    # Never borrow another date from rewards or the overview.
    windows = re.findall(r'(?:▼//開催期間\s*[:：]?|·\s*開催期間\s*[:：])\s*(.{1,180}?)(?=▼//(?:開放条件|解放条件)|·\s*(?:開放条件|解放条件))',body)
    clauses = {w.strip() for w in windows if '～' in w or 'より開始し、' in w}
    if len(clauses)!=1:
        raise ValueError('Ambiguous or missing dedicated banner period')
    clause=clauses.pop()
    if '～' in clause:
        start_text,end_text=map(str.strip,clause.split('～',1))
    else:
        start_text,end_text=map(str.strip,clause.split('より開始し、',1))
    start_match=STAMP.fullmatch(start_text)
    start_time=None
    if start_match:
        vals=list(map(int,start_match.groups()))
        start_dt=dt.datetime(*vals,tzinfo=ASIA).astimezone(JST)
        start=start_dt.date()
        start_time=start_dt.strftime('%H:%M')
    else:
        name_match=re.fullmatch(r'(?:バージョン)?「([^」]+)」(?:開始後|バージョンアップデート(?:後)?)',start_text)
        if not name_match or name_match.group(1) not in releases:
            raise ValueError('Unverified relative banner start')
        start=releases[name_match.group(1)]
    end_match=END_STAMP.fullmatch(end_text)
    end_time=None
    if end_match:
        vals=list(map(int,end_match.groups()))
        end_dt=dt.datetime(*vals,tzinfo=ASIA).astimezone(JST)
        if (start_match and start_dt>end_dt) or (not start_match and start>end_dt.date()):
            raise ValueError('Reversed Endfield period')
        end=end_dt.date()
        end_time=end_dt.strftime('%H:%M')
        end_note=None
    elif CONDITIONAL.fullmatch(end_text):
        end=None
        end_note=end_text
    else:
        raise ValueError('Unknown Endfield end condition')
    return start,end,start_time,end_time,end_note


def parse_banner(cid,title,body,releases):
    parts=named_parts(title)
    if not parts:
        return []
    # Teaser before the banner's dedicated schedule has the exact rate-up
    # items in title order. Exclude pool members, rewards and paid sets.
    teaser=re.split(r'▼//|·\s*開催期間',body,maxsplit=1)[0]
    picks=list(dict.fromkeys(FEATURE.findall(teaser)))
    desired=['オペレーター' if 'スカウト' in kind else '武器' for kind,_ in parts]
    if len(picks)!=len(parts) or [k for k,_ in picks]!=desired:
        raise ValueError('Unmatched banner and featured item')
    start,end,start_time,end_time,end_note=period(body,releases)
    rows=[]
    for (group,banner),(typ,featured) in zip(parts,picks):
        name=re.sub(r'（[^（）]+）$','',featured) if typ=='武器' else featured
        kind=('復刻キャラガチャ' if group.startswith('再現') else '新キャラガチャ') if typ=='オペレーター' else '武器・装備ガチャ'
        key=hashlib.sha256(f'{group}|{banner}|{start.isoformat()}|{name}'.encode()).hexdigest()[:20]
        row={'id':'official-gacha-endfield-'+key,'game':'endfield','kind':kind,'name':name,
             'banner_title':banner,'start':start.isoformat(),'end':end.isoformat() if end else None,
             'official_url':f'https://endfield.gryphline.com/ja-jp/news/{cid}','time_zone':'JST',
             'source_status':'公式日本語告知・JST確認済み' if end else '公式開始日確認済み・終了日未定'}
        if start_time:row['start_time']=start_time
        else:row['start_label']='バージョン開始後（時刻未定）'
        if end_time:row['end_time']=end_time
        if end_note:row['end_note']=end_note
        rows.append(row)
    return rows


def collect(now: dt.datetime, request=None):
    request=request or _request
    today=now.astimezone(JST).date()
    inventory={}
    publication={}
    for page in range(1,3):
        items=_listing_items(fetch_checked(_listing_url(page),request))
        if items is None:raise ValueError('Missing Endfield listings')
        if not items:break
        for item in items:
            if not isinstance(item,dict):continue
            cid,title=item.get('cid'),item.get('title')
            if not isinstance(cid,str) or not cid.isdigit() or not isinstance(title,str):continue
            if cid in inventory and inventory[cid]!=title:raise ValueError('Conflicting Endfield listing identities')
            inventory[cid]=title
            value=item.get('displayTime')
            if isinstance(value,(int,float)) and not isinstance(value,bool):
                try:publication[cid]=dt.datetime.fromtimestamp(value,dt.timezone.utc).astimezone(JST).date()
                except (ValueError,OverflowError,OSError):pass
    releases={}
    for cid,title in inventory.items():
        if 'バージョン開発通信' not in title:continue
        if publication.get(cid,today)<today-dt.timedelta(days=120):continue
        for name,day in release_dates(detail(cid,title,request)).items():
            if name in releases and releases[name]!=day:raise ValueError('Conflicting Endfield launch dates')
            releases[name]=day
    if not releases:raise ValueError('No verified Endfield launch dates')
    current=max((x for x in releases.values() if x<=today),default=None)
    if current is None:raise ValueError('No known current release')
    # Scan relevant notices and ignore earlier versions where a conditional
    # end would otherwise keep stale banners indefinitely.
    rows={}
    for cid,title in inventory.items():
        if not named_parts(title):continue
        if publication.get(cid,today)<current-dt.timedelta(days=21):continue
        # Older templates may not be supported; if the explicit period starts
        # before the current release, don't treat a former banner as live.
        body=detail(cid,title,request)
        try:
            candidates=parse_banner(cid,title,body,releases)
        except ValueError:
            continue
        for row in candidates:
            if row['start']<current.isoformat() or (row['end'] and row['end']<today.isoformat()):continue
            previous=rows.get(row['id'])
            if previous is not None and previous!=row:raise ValueError('Conflicting Endfield banner evidence')
            rows[row['id']]=row
    if not rows:raise ValueError('No supported current Endfield gacha notices')
    return sorted(rows.values(),key=lambda x:(x['start'],x['name']))
