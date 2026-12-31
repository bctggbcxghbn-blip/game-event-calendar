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
SECTION_INTRO = '今期のエージェントおよび音動機変調詳細は以下の通りです。'
SECTION_WINDOW = re.compile(r'イベント期間：' + DATE + r'\s*[～〜~]\s*' + DATE)
PREVIEW_TITLE = re.compile(r'Ver\.(\d+\.\d+)「[^」]+」特典速報')
PREVIEW_FEATURE = re.compile(r'(?:(20\d{2})年)?(\d{1,2})月(\d{1,2})日より、[^。]{0,120}コラボエージェント「([^」]+)」も?「期間限定変調」に追加されます。')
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


def banner_windows(row):
    """Return feature-bound windows from either verified JP notice layout.

    A new-format period belongs only to the adjacent featured S-rank line.
    Trial/audition schedules are not banner periods. Reject partial or mixed
    layouts instead of applying one banner's dates to the other banners.
    """
    title=TITLE.fullmatch(row['sTitle'].strip())
    if not title:
        raise ValueError('Unrecognized ZZZ banner title')
    p=paragraphs(row)
    shared=[m.groups() for line in p if (m:=WINDOW.search(line))]
    intro=[i for i,line in enumerate(p) if line==SECTION_INTRO]
    features=[(i,m.groups()) for i,line in enumerate(p) if (m:=FEATURE.fullmatch(line))]
    if len(shared)==1 and not intro and not any(SECTION_WINDOW.fullmatch(line) for line in p):
        relative,exact,expiry=shared[0]
        if relative and relative!=title[1]:
            raise ValueError('ZZZ banner version mismatch')
        windows=[(relative,exact,expiry,feature) for _,feature in features]
    elif not shared and len(intro)==1:
        # The official CMS emits the dated banner sections as adjacent
        # paragraphs, followed by notes and a separate trial section.
        windows=[]
        bound=[]
        i=intro[0]+1
        while i<len(p) and not p[i].startswith(('※','•')):
            period=SECTION_WINDOW.fullmatch(p[i])
            feature=FEATURE.fullmatch(p[i+1]) if i+1<len(p) else None
            if not period or not feature:
                raise ValueError('Malformed ZZZ individual banner section')
            exact,expiry=period.groups()
            windows.append((None,exact,expiry,feature.groups()))
            bound.append(i+1)
            i+=2
        if bound!=[idx for idx,_ in features]:
            raise ValueError('Unbound featured ZZZ signal')
    else:
        raise ValueError('Missing or conflicting banner windows')
    if not windows:
        raise ValueError('Missing featured ZZZ signals')
    seen=set()
    for relative,exact,expiry,(item,raw_name) in windows:
        name=re.sub(r'（[^（）]+）$','',raw_name).strip()
        if not name or (item,name) in seen:
            raise ValueError('Empty or duplicate normalized ZZZ signal')
        seen.add((item,name))
        end=datetime.strptime(expiry,'%Y/%m/%d %H:%M').replace(tzinfo=JST)
        if exact:
            start=datetime.strptime(exact,'%Y/%m/%d %H:%M').replace(tzinfo=JST)
            if not start<end or end.date()-start.date()>timedelta(days=90):
                raise ValueError('Invalid ZZZ banner dates')
    return windows


def parse_notice(row, now, launch):
    rows=[]
    for relative,exact,expiry,(item,raw_name) in banner_windows(row):
        end=datetime.strptime(expiry,'%Y/%m/%d %H:%M').replace(tzinfo=JST)
        if end<now:
            continue
        if relative:
            start,evidence=launch(relative)
            start_time=None
        else:
            start_dt=datetime.strptime(exact,'%Y/%m/%d %H:%M').replace(tzinfo=JST)
            start=start_dt.date()
            start_time=start_dt.strftime('%H:%M')
            evidence=None
        if not timedelta(0)<=end.date()-start<=timedelta(days=90):
            raise ValueError('Invalid ZZZ banner dates')
        name=re.sub(r'（[^（）]+）$','',raw_name).strip()
        kind='武器・装備ガチャ' if item=='音動機' else 'ガチャ（新規・復刻未確認）'
        stable=hashlib.sha256(f'{item}|{name}|{start}'.encode()).hexdigest()[:20]
        event=dict(id='official-gacha-zzz-'+stable,game='zzz',kind=kind,name=name,
                   start=start.isoformat(),end=end.date().isoformat(),end_time=end.strftime('%H:%M'),
                   time_zone='JST',official_url=JP_ARTICLE+str(row['iInfoId']),
                   source_status='公式日本語告知・開始時刻不明' if relative else '公式日本語告知・JST確認済み')
        if start_time:event['start_time']=start_time
        if evidence:event['start_evidence_url']=evidence
        rows.append(event)
    return rows


def preview_rows(row, now):
    """An explicit start date is evidence for a marker, never an end date."""
    title = PREVIEW_TITLE.fullmatch(row['sTitle'].strip())
    if not title:
        return []
    day = published(row).date()
    rows = []
    for paragraph in paragraphs(row):
        for year, month, date, name in PREVIEW_FEATURE.findall(paragraph):
            possible = []
            for y in ([int(year)] if year else [day.year,day.year+1]):
                try:
                    start = day.replace(year=y,month=int(month),day=int(date))
                except ValueError:
                    continue
                if 0 <= (start-day).days <= 90:
                    possible.append(start)
            if len(possible)!=1 or not name.strip():
                raise ValueError('ambiguous ZZZ preview start date')
            start=possible[0]
            # Once the announced date has passed, retain the existing marker
            # without refreshing its review date until a detailed notice arrives.
            if start < now.date():
                continue
            stable=hashlib.sha256(f'エージェント|{name}|{start}'.encode()).hexdigest()[:20]
            rows.append(dict(id='official-gacha-zzz-'+stable,game='zzz',kind='ガチャ（新規・復刻未確認）',name=name,
                             start=start.isoformat(),end=None,official_url=JP_ARTICLE+str(row['iInfoId']),
                             source_status='公式開始日確認済み・終了日未定',start_confirmation_pending=True,
                             end_note='個別の終了日時は未発表'))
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
    news=get_list('295')
    def launch(version):
        if version not in launches:
            launches[version]=release_day(version,now,lambda ch: news if ch=='295' else get_list(ch),get_detail)
        return launches[version]
    result={}
    for row in candidates:
        # The listing includes the same article body. Filter expired notices
        # before fetching details, but independently verify every active one.
        if not isinstance(row.get('sContent'),str):
            raise ValueError('ZZZ banner listing content missing')
        windows=banner_windows(row)
        if all(datetime.strptime(expiry,'%Y/%m/%d %H:%M').replace(tzinfo=JST)<now
               for _,_,expiry,_ in windows):
            continue
        detail=verify_detail(row,CHANNEL,get_detail(row['iInfoId']))
        if banner_windows(detail)!=windows:
            raise ValueError('ZZZ announcement period/feature detail/list mismatch')
        for e in parse_notice(detail,now,launch):
            previous=result.get(e['id'])
            if previous and previous!=e:
                raise ValueError('Conflicting ZZZ rows')
            result[e['id']]=e
    for row in records(news,'295'):
        if not PREVIEW_TITLE.fullmatch(row.get('sTitle','').strip()) or not now.date()-timedelta(days=90)<=published(row).date()<=now.date():
            continue
        if not any(PREVIEW_FEATURE.search(p) for p in paragraphs(row)):
            continue
        verified=verify_detail(row,'295',get_detail(row['iInfoId']))
        for marker in preview_rows(verified,now):
            # Prefer the detailed period, even when the official preview had no end.
            if any(r['name']==marker['name'] and r['start']==marker['start'] for r in result.values()):
                continue
            result[marker['id']]=marker
    return list(result.values())
