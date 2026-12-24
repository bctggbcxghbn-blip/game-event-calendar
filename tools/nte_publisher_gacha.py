"""NTE publisher-owned Japanese release previews; no inferred start hours."""
import datetime as dt
import hashlib
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.request import build_opener, Request

from tools.discover_nte_version import JST, NoRedirect, TITLE, clean, official

RSS='https://prtimes.jp/companyrdf.php?company_id=146166'
COMPANY='PERFECT WORLD GAMES (SINGAPORE) PTE. LTD.'
RSS_NS='{http://purl.org/rss/1.0/}'
DC='{http://purl.org/dc/elements/1.1/}'
ARTICLE_RE=re.compile(r'/main/html/rd/p/\d{9}\.000146166\.html')
STATUS='運営元日本語プレスリリース・開催確認待ち'
PERIOD=re.compile(r'(各ボード・プロジェクト|復刻ボード・弧盤研究プロジェクト)開催期間:\s*'
                  r'(20\d\d年\d{1,2}月\d{1,2}日)\s*アップデート配信後\s*[-–—~]\s*'
                  r'(20\d\d年\d{1,2}月\d{1,2}日)\s*(\d{1,2}:\d\d)(?:\s*\(JST\))?まで')
# This exact official publisher image was visually reviewed. It explicitly
# states 1/13 update after – 2/3 06:59 (JST) for 残虹. The matching text
# states the identical interval for エリ. No inferred timezone for other
# publisher articles; the original image SHA256 is recorded as review evidence.
REVIEWED_ARTICLE='https://prtimes.com/main/html/rd/p/000000039.000146166.html'
REVIEWED_IMAGE='https://prcdn.freetls.fastly.net/release_image/146166/39/146166-39-23c28b213ebbf52ba6859e1acbc0f023-3840x2160.jpg'
REVIEWED_IMAGE_SHA256='d750dcda793a845d8703e0759df8af9e5b3c757c0216f61d1886423a407ca5ec'


def publisher_url(url):
    p=urlsplit(url)
    return (p.scheme=='https' and p.netloc in ('prtimes.jp','prtimes.com')
            and bool(ARTICLE_RE.fullmatch(p.path)) and not p.query and not p.fragment)


def fetch(url):
    """Accept only the verified company's RSS and canonical article paths."""
    if url!=RSS and not publisher_url(url):
        raise ValueError('invalid NTE publisher source')
    # RSS uses .jp, article .jp redirects to .com. Use canonical host directly.
    if publisher_url(url):
        url='https://prtimes.com'+urlsplit(url).path
    req=Request(url,headers={'User-Agent':'Mozilla/5.0'})
    with build_opener(NoRedirect).open(req,timeout=12) as r:
        raw=r.read(512*1024+1)
        if len(raw)>512*1024:raise ValueError('oversized NTE publisher response')
    return raw.decode('utf-8')


class Article(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lang=False;self.in_title=False;self.title=[];self.div_depth=0
        self.body=[];self.images=set()
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='html':self.lang=a.get('lang') in ('ja','ja-jp')
        elif tag=='h1' and a.get('id')=='press-release-title':self.in_title=True
        elif tag=='div':
            if self.div_depth:self.div_depth+=1
            elif a.get('id')=='press-release-body':self.div_depth=1
        elif self.div_depth:
            if tag in ('p','br','h2','h3','strong'):self.body.append(' ')
            if tag=='img':
                src=urlsplit(a.get('src',''))
                if src.scheme=='https' and src.netloc=='prcdn.freetls.fastly.net':
                    self.images.add('https://'+src.netloc+src.path)
    def handle_endtag(self,tag):
        if tag=='h1':self.in_title=False
        elif tag=='div' and self.div_depth:self.div_depth-=1
        elif self.div_depth and tag in ('p','h2','h3','strong'):self.body.append(' ')
    def handle_data(self,data):
        if self.in_title:self.title.append(data)
        elif self.div_depth:self.body.append(data)


def matching_articles(xml, title, launch_day, now):
    # An XML DTD isn't needed; reject instead of processing arbitrary entities.
    if re.search(r'<!\s*(?:DOCTYPE|ENTITY)',xml,re.I):
        raise ValueError('unexpected publisher RSS declaration')
    m=TITLE.fullmatch(title)
    if not m:raise ValueError('invalid official update title')
    try:root=ET.fromstring(xml)
    except ET.ParseError as exc:raise ValueError('invalid NTE publisher RSS') from exc
    expected='『NTE: Neverness to Everness』Ver.'+m[1]+'「'+m[2]+'」配信開始'
    rows=[]
    for item in root.findall(RSS_NS+'item'):
        t=clean(item.findtext(RSS_NS+'title',''))
        if not t.startswith(expected):continue
        url=item.findtext(RSS_NS+'link','')
        corp=item.findtext(DC+'corp','')
        at=dt.datetime.fromisoformat(item.findtext(DC+'date',''))
        if corp!=COMPANY or not publisher_url(url) or at.tzinfo is None:
            raise ValueError('unverified publisher item')
        if at.astimezone(JST).date()!=dt.date.fromisoformat(launch_day) or at>now:
            continue
        rows.append((t,'https://prtimes.com'+urlsplit(url).path))
    if len(set(rows))>1:
        raise ValueError('ambiguous NTE publisher release article')
    return list(dict.fromkeys(rows))


def day(s):
    return dt.datetime.strptime(s,'%Y年%m月%d日').date()


def parse(html, expected_title, url, official_title, front, now):
    """Cross-check first half against official JP patch dates and identity."""
    if not publisher_url(url): raise ValueError('non-publisher NTE article')
    official_match=TITLE.fullmatch(official_title)
    if not official_match:raise ValueError('invalid NTE official title')
    p=Article();p.feed(html)
    if not p.lang or clean(''.join(p.title))!=expected_title:
        raise ValueError('publisher page/title mismatch')
    body=clean(''.join(p.body))
    version=official_match[1]
    period_matches=list(PERIOD.finditer(body))
    if len(period_matches)!=4:
        # Future layouts need the same exact phase structure. Do not guess.
        return []
    first,second,first_rerun,second_rerun=period_matches
    if [m[1] for m in period_matches] != ['各ボード・プロジェクト']*2+['復刻ボード・弧盤研究プロジェクト']*2:
        raise ValueError('unexpected NTE phase section ordering')
    def period(m):
        return day(m[2]),day(m[3]),dt.time.fromisoformat(m[4].zfill(5))
    a,b=period(first),period(second)
    if a!=period(first_rerun) or b!=period(second_rerun) or a[1]!=b[0] or not (a[0]<a[1]<b[1]) or (b[1]-a[0]).days>120:
        raise ValueError('conflicting NTE publisher phase dates')
    front_chars=[r for r in front if r['kind'] in ('新キャラ','復刻キャラ')
                 and (r['start'],r['end'],r.get('end_time'))==(a[0].isoformat(),a[1].isoformat(),a[2].strftime('%H:%M'))]
    if len(front_chars)!=2 or len({r['kind'] for r in front_chars})!=2:
        raise ValueError('publisher first half lacks matching JP official banners')
    front_new=next(r['name'] for r in front_chars if r['kind']=='新キャラ')
    front_rerun=next(r['name'] for r in front_chars if r['kind']=='復刻キャラ')
    if front_new not in expected_title or '「'+front_new+'」' not in body[:first.start()] or ('前半・'+front_rerun) not in body[second.end():first_rerun.start()]:
        raise ValueError('publisher front-half names lack official match')
    re_new=re.compile(r'「([^」]{1,40})」[^。]{0,60}が後半に登場')
    section=body[first.end():second.start()]
    name=re_new.findall(section.rsplit('■',1)[-1])
    if len(set(name))!=1:return []
    new=name[0]
    if ('Ver.'+version+'後半限定ボード「') not in section or new not in expected_title:
        raise ValueError('publisher new character lacks phase evidence')
    section=body[first_rerun.end():second_rerun.start()]
    reruns=re.findall(r'後半・([^ (]{1,40})\s*\(異能系統:',section)
    if len(set(reruns))!=1:return []
    rerun=reruns[0]
    if rerun==new or new in {r['name'] for r in front_chars} or rerun in {r['name'] for r in front_chars}:
        raise ValueError('ambiguous publisher phase character')
    # Reviewed exact image corroborates both matching period sections only
    # in the current article. Future article clocks need explicit JST.
    reviewed=(url==REVIEWED_ARTICLE and REVIEWED_IMAGE in p.images
              and (new,rerun)==('エリ','残虹')
              and (b[0],b[1],b[2])==(dt.date(2027,1,13),dt.date(2027,2,3),dt.time(6,59)))
    jst=reviewed or ('(JST)' in second[0] and '(JST)' in second_rerun[0])
    deadline=dt.datetime.combine(b[1],b[2],JST)+dt.timedelta(minutes=1) if jst else dt.datetime.combine(b[1]+dt.timedelta(days=1),dt.time(),JST)
    if deadline<=now:return []
    result=[]
    sources=[front_chars[0]['official_url']] + ([REVIEWED_IMAGE] if reviewed else [])
    for name,kind in ((new,'新キャラ'),(rerun,'復刻キャラ')):
        key=hashlib.sha256(('nte|'+name+'|'+b[0].isoformat()+'|キャラ').encode()).hexdigest()[:20]
        row=dict(id='nte-official-gacha-'+key,game='nte',kind=kind,name=name,
                 start=b[0].isoformat(),end=b[1].isoformat(),official_url=url,
                 source_status=STATUS,start_confirmation_pending=True,
                 start_label='アップデート後（時刻未確定）',evidence_urls=sources)
        if jst:
            row.update(end_time=b[2].strftime('%H:%M'),time_zone='JST')
        else:
            row['end_label']=b[2].strftime('%H:%M')+'（タイムゾーン未確認）'
        result.append(row)
    return result


def supplement(official_title, front, now):
    if not TITLE.fullmatch(official_title) or not front:return []
    front_day=min(r['start'] for r in front)
    candidates=matching_articles(fetch(RSS),official_title,front_day,now)
    if not candidates:return []
    title,url=candidates[0]
    return parse(fetch(url),title,url,official_title,front,now)


def is_preview_source(row):
    try:
        return (row.get('game')=='nte' and publisher_url(row.get('official_url',''))
                and row.get('source_status')==STATUS and row.get('start_confirmation_pending') is True
                and row.get('kind') in ('新キャラ','復刻キャラ') and not row.get('start_time')
                and bool(re.fullmatch('nte-official-gacha-[0-9a-f]{20}',row.get('id','')))
                and any(official(u) and '/gamenews/' in u and not u.endswith('/index.html')
                        for u in row.get('evidence_urls',[])))
    except (ValueError,TypeError):return False
