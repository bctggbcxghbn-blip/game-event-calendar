"""Conservative JP ZZZ channel discovery (CMS announcements, not activity feed)."""
import hashlib
import json
import re
from datetime import datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from tools.discover_zzz_version import (
    ID, JP_ARTICLE, JP_CMS, JST, LAUNCH_TEXT, LAUNCH_TITLE,
    MAX_HTML, NoRedirect, VisibleParagraphs, fetch_launch_cms,
)

CHANNEL = '296'
TITLE = re.compile(r'Ver\.(\d+\.\d+)期間限定チャンネル(?:（(?:前半|後半)）)?')
DATE = r'(20\d{2}/\d{2}/\d{2} \d{2}:\d{2})\s*（JST）'
WINDOW = re.compile(r'今期のエージェントおよび音動機の変調期間は「(?:Ver\.(\d+\.\d+)アップデート後|' + DATE + r')\s*[～〜~]\s*' + DATE + r'」となります。')
FEATURE = re.compile(r'イベント期間中、限定S級(エージェント|音動機)「([^「」]+)」の変調受信確率が大幅にアップ[！!]')


def _once_retry(fn, *args):
    # Timeout/transient transport only; never repeat HTTP errors or malformed JSON.
    try:
        return fn(*args)
    except HTTPError:
        raise
    except (TimeoutError, URLError):
        return fn(*args)


def _listing(channel):
    if channel == '295':
        return fetch_launch_cms()
    args = dict(sLangKey='ja-jp', iChanId=channel, iPageSize=40, iPage=1)
    req = Request(JP_CMS+'getContentList?'+urlencode(args),
                  headers={'User-Agent':'GameEventCalendar/1.0'})
    with build_opener(NoRedirect()).open(req, timeout=10) as response:
        data = response.read(MAX_HTML+1)
    if len(data)>MAX_HTML:
        raise ValueError('ZZZ announcement listing too large')
    payload=json.loads(data)
    if payload.get('retcode')!=0 or not isinstance(payload.get('data'),dict):
        raise ValueError('ZZZ announcement listing unavailable')
    return payload['data']


def listing(channel):
    return _once_retry(_listing, channel)


def detail(article_id):
    return _once_retry(fetch_launch_cms, article_id)


def records(data, channel):
    rows=data.get('list')
    if not isinstance(rows,list) or not rows or len(rows)>100:
        raise ValueError('Unexpected ZZZ announcement listing')
    return [r for r in rows if isinstance(r,dict) and
            channel in r.get('sChanId',[]) and type(r.get('iInfoId')) is int and
            ID.fullmatch(str(r['iInfoId']))]


def verify_detail(row, channel, detail):
    if any(row.get(k)!=detail.get(k) for k in ('iInfoId','sTitle','dtStartTime')) or channel not in detail.get('sChanId',[]):
        raise ValueError('ZZZ announcement detail/list mismatch')
    if not isinstance(detail.get('sContent'),str):
        raise ValueError('Missing article content')
    return detail


def published(row):
    return datetime.strptime(row['dtStartTime'],'%Y-%m-%d %H:%M:%S').replace(tzinfo=JST)


def paragraphs(row):
    return [p for p in VisibleParagraphs(row['sContent']).paragraphs if p]


def release_day(version, now, get_list, get_detail):
    # The CMS has an actual-opening article separate from the scheduled update.
    matches=[r for r in records(get_list('295'),'295')
             if (m:=LAUNCH_TITLE.fullmatch(r['sTitle'].strip())) and m[2]==version
             and published(r).date()<=now.date()]
    if len(matches)!=1:
        raise ValueError('ZZZ official opening unavailable or ambiguous')
    detail=verify_detail(matches[0],'295',get_detail(matches[0]['iInfoId']))
    p=paragraphs(detail)
    opening=LAUNCH_TEXT.match(p[0]) if p else None
    if not opening or opening[1]!=version:
        raise ValueError('ZZZ article does not confirm release')
    # Publication date is source evidence for the day, never the playable time.
    return published(detail).date(), JP_ARTICLE+str(detail['iInfoId'])


def parse_notice(row, now, launch):
    title=TITLE.fullmatch(row['sTitle'].strip())
    if not title:
        raise ValueError('Unrecognized ZZZ banner title')
    version=title[1]
    p=paragraphs(row)
    windows=[m for line in p if (m:=WINDOW.search(line))]
    if len(windows)!=1:
        raise ValueError('Missing or conflicting banner windows')
    relative, exact, expiry=windows[0].groups()
    end=datetime.strptime(expiry,'%Y/%m/%d %H:%M').replace(tzinfo=JST)
    if end<now:
        return []
    if relative:
        if relative!=version:
            raise ValueError('ZZZ banner version mismatch')
        start, evidence=launch(version)
        start_time=None
    else:
        start_dt=datetime.strptime(exact,'%Y/%m/%d %H:%M').replace(tzinfo=JST)
        start=start_dt.date()
        start_time=start_dt.strftime('%H:%M')
        evidence=None
        if start_dt>=end:
            raise ValueError('ZZZ inverted banner period')
    if not timedelta(0)<=end.date()-start<=timedelta(days=90):
        raise ValueError('Invalid ZZZ banner dates')
    features=[m.groups() for line in p if (m:=FEATURE.fullmatch(line))]
    if not features or len(features)!=len(set(features)):
        raise ValueError('Missing or ambiguous featured ZZZ signals')
    rows=[]
    for item, raw_name in features:
        name=re.sub(r'（[^（）]+）$','',raw_name).strip()
        if not name:
            raise ValueError('Empty featured signal')
        kind='武器・装備ガチャ' if item=='音動機' else 'ガチャ（新規・復刻未確認）'
        stable=hashlib.sha256(f'{item}|{name}|{start}'.encode()).hexdigest()[:20]
        event=dict(id='official-gacha-zzz-'+stable,game='zzz',kind=kind,name=name,
                   start=start.isoformat(),end=end.date().isoformat(),end_time=end.strftime('%H:%M'),
                   time_zone='JST',official_url=JP_ARTICLE+str(row['iInfoId']),
                   source_status='公式日本語告知・開始時刻不明' if relative else '公式日本語告知・JST確認済み')
        if start_time:event['start_time']=start_time
        if evidence:event['start_evidence_url']=evidence
        rows.append(event)
    if len({r['id'] for r in rows})!=len(rows):
        raise ValueError('Duplicate normalized ZZZ signals')
    return rows


def collect(now, get_list=listing, get_detail=detail):
    if now.tzinfo is None:
        raise ValueError('Timezone-aware now required')
    now=now.astimezone(JST)
    candidates=[r for r in records(get_list(CHANNEL),CHANNEL)
                if TITLE.fullmatch(r.get('sTitle','').strip()) and
                now.date()-timedelta(days=90)<=published(r).date()<=now.date()]
    if not candidates:
        raise ValueError('No recent ZZZ banner notices')
    launches={}
    def launch(version):
        if version not in launches:
            launches[version]=release_day(version,now,get_list,get_detail)
        return launches[version]
    result={}
    for row in candidates:
        # The listing includes the same article body. Filter expired notices
        # before fetching details, but independently verify every active one.
        if not isinstance(row.get('sContent'),str):
            raise ValueError('ZZZ banner listing content missing')
        expiry_matches=[m for line in paragraphs(row) if (m:=WINDOW.search(line))]
        if len(expiry_matches)!=1:
            raise ValueError('Malformed recent ZZZ channel announcement')
        if datetime.strptime(expiry_matches[0][3],'%Y/%m/%d %H:%M').replace(tzinfo=JST)<now:
            continue
        detail=verify_detail(row,CHANNEL,get_detail(row['iInfoId']))
        for e in parse_notice(detail,now,launch):
            previous=result.get(e['id'])
            if previous and previous!=e:
                raise ValueError('Conflicting ZZZ rows')
            result[e['id']]=e
    return list(result.values())
