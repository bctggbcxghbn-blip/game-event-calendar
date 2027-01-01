"""Japanese Arknights timed event scouts and Japanese Wiki rotation dates.

The official site's public resource/news API supplies event scout sections.
Routine standard/kernel rotation notices are not consistently on that site;
use only the Japanese Wiki's dated rotation table, without invented clocks.
"""
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import hashlib
from html import unescape
from html.parser import HTMLParser
import json
import re
import unicodedata
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen

JST=dt.timezone(dt.timedelta(hours=9))
API='https://arknights.jp/api/resource/news/'
OFFICIAL='https://arknights.jp/news/'
WIKI='https://arknights.wikiru.jp/?'+quote('ガチャ')
WIKI_STATUS='日本語Wiki・常設/中堅スカウト日付確認（公式時刻未確認）'
HEAD=re.compile(r'^◆\s*([^「」]{0,30}スカウト)\s*「([^」]+)」$')
DATE=r'(20\d{2})年(\d{1,2})月(\d{1,2})日\s*\(([月火水木金土日])\)\s*(\d{1,2}:\d{2})'
PERIOD=re.compile(DATE+r'\s*[~〜～–—-]\s*'+DATE)
PICK=re.compile(r'^★([456])\s+([^\s★、,]+?)(?:\s*\((期間限定)\))?$')
WEEK='月火水木金土日'


def clean(s):
    return ' '.join(unicodedata.normalize('NFKC',unescape(s)).split())


def fetch(url,host,limit):
    req=Request(url,headers={'User-Agent':'GameEventCalendar/1.0','Accept':'application/json, text/html','Referer':'https://arknights.jp/news'})
    with urlopen(req,timeout=12) as response:
        actual=urlsplit(response.geturl())
        if actual.scheme!='https' or actual.hostname!=host or actual.username or actual.password or actual.port:
            raise ValueError('unexpected Arknights source redirect')
        body=response.read(limit+1)
        if len(body)>limit: raise ValueError('oversized Arknights source')
    return body.decode('utf-8')


def api(endpoint,**params):
    data=json.loads(fetch(API+endpoint+'?'+urlencode(params),'arknights.jp',2_000_000))
    if data.get('code')!=0 or not isinstance(data.get('data'),dict):
        raise ValueError('Arknights official news response invalid')
    return data['data']


class Lines(HTMLParser):
    def __init__(self,text):
        super().__init__(convert_charrefs=True);self.parts=[];self.feed(text)
    def handle_starttag(self,tag,attrs):
        if tag in ('p','br','div','li','h1','h2','h3','h4'): self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in ('p','div','li','h1','h2','h3','h4'): self.parts.append('\n')
    def handle_data(self,data): self.parts.append(data)
    def lines(self): return [clean(x) for x in ''.join(self.parts).splitlines() if clean(x)]


def instant(parts):
    year,month,day,weekday,clock=parts
    d=dt.date(int(year),int(month),int(day));t=dt.time.fromisoformat(clock.zfill(5))
    if WEEK[d.weekday()]!=weekday: raise ValueError('Arknights date weekday mismatch')
    return dt.datetime.combine(d,t,JST)


def make_row(name,banner,start,end,kind,**fields):
    stable=hashlib.sha256(f'{banner}|{name}|{start}'.encode()).hexdigest()[:20]
    return dict(id='arknights-gacha-'+stable,game='arknights',kind=kind,name=name,banner_title=banner,
                start=start.isoformat(),end=end.isoformat(),**fields)


def parse_article(article,now):
    if type(article.get('id')) is not int or article['id']<=0 or article.get('type')!='イベント' or not isinstance(article.get('content'),str):
        raise ValueError('unexpected Arknights event article')
    lines=Lines(article['content']).lines();heads=[i for i,l in enumerate(lines) if l.startswith('◆')]
    result=[]
    for a,b in zip(heads,heads[1:]+[len(lines)]):
        match=HEAD.fullmatch(lines[a])
        if not match:continue
        category,banner=match.groups();body=lines[a+1:b]
        periods=[i for i,l in enumerate(body) if l=='▼開催期間']
        if len(periods)!=1 or periods[0]+1>=len(body):raise ValueError('Arknights scout has no unique period')
        period=PERIOD.fullmatch(body[periods[0]+1])
        if not period:raise ValueError('Arknights scout period format changed')
        start,end=instant(period.groups()[:5]),instant(period.groups()[5:])
        if start>=end or (end-start).days>90: raise ValueError('invalid Arknights scout period')
        if end+dt.timedelta(minutes=1)<=now:continue
        marks=[i for i,l in enumerate(body[:periods[0]]) if l in ('▼ピックアップ対象','▼スカウト候補者(★6、★5)')]
        if len(marks)!=1:raise ValueError('Arknights scout target section unclear')
        picks=[PICK.fullmatch(l) for l in body[marks[0]+1:periods[0]]]
        if not picks or any(p is None for p in picks):raise ValueError('Arknights scout target format changed')
        for pick in picks:
            rarity,name,limited=pick.groups()
            result.append(make_row(name,banner,start.date(),end.date(),category+'ガチャ',rarity=int(rarity),
                                  start_time=start.strftime('%H:%M'),end_time=end.strftime('%H:%M'),time_zone='JST',
                                  official_url=OFFICIAL+str(article['id']),source_status='日本語公式告知・JST',
                                  gacha_status='期間限定' if limited else '新規・復刻未確認'))
    if len({r['id'] for r in result})!=len(result):raise ValueError('duplicate Arknights official scout')
    return result


class Cells(HTMLParser):
    def __init__(self,text):
        super().__init__(convert_charrefs=True);self.rows=[];self.row=[];self.cell=None;self.feed(text)
    def handle_starttag(self,tag,attrs):
        if tag=='tr':self.row=[]
        elif tag in ('td','th'):self.cell=[]
    def handle_data(self,data):
        if self.cell is not None:self.cell.append(data)
    def handle_endtag(self,tag):
        if tag in ('td','th') and self.cell is not None:self.row.append(clean(''.join(self.cell)));self.cell=None
        elif tag=='tr':self.rows.append(self.row)


def rotation_date(year,value):
    if not re.fullmatch(r'\d{2}/\d{2}',value):raise ValueError('Arknights rotation day invalid')
    month,day=map(int,value.split('/'));return dt.date(year,month,day)


def parse_rotations(html,today):
    # Scope to actual Japanese wiki scout-history year headings, not CN forecasts or event history.
    history=re.search(r'<h2\b[^>]*>\s*スカウト履歴\s*<',html)
    if not history:raise ValueError('Arknights Japanese scout history missing')
    section=re.split(r'<h2\b',html[history.end():],1)[0]
    headings=list(re.finditer(r'<h3\b[^>]*>\s*(20\d{2})年\s*<',section))
    out=[];found=set();carry=set()
    for m,next_m in zip(headings,headings[1:]+[None]):
        year=int(m[1])
        if year not in {today.year-1,today.year,today.year+1}:continue
        scope=section[m.end():next_m.start() if next_m else len(section)]
        for banner in ('常設スカウト','中堅スカウト'):
            pattern=r'<p>\s*<strong>\s*'+banner+r'\s*</strong>\s*</p>\s*<div[^>]*>\s*(<table\b.*?</table>)'
            tables=re.findall(pattern,scope,re.S)
            if len(tables)>1:
                raise ValueError('Arknights rotation table ambiguous: '+banner)
            if not tables:
                continue
            if year==today.year:found.add(banner)
            rows=Cells(tables[0]).rows
            if not rows or rows[0]!=['開始','終了','スカウト','ピックアップ対象']:
                raise ValueError('Arknights rotation table headings changed')
            for row in rows[1:]:
                if not row or not row[0]:continue
                if len(row)!=8:raise ValueError('Arknights rotation row changed')
                start=rotation_date(year,row[0]);end=rotation_date(year,row[1])
                if end<start:end=rotation_date(year+1,row[1])
                if not 0<(end-start).days<=35:raise ValueError('Arknights rotation duration invalid')
                if end<today or start>today+dt.timedelta(days=45):continue
                names=row[3:]
                if any(not name or len(name)>60 for name in names) or len(names)!=len(set(names)):
                    raise ValueError('Arknights rotation targets ambiguous')
                if year==today.year-1 and start<=today<=end:
                    carry.add(banner)
                for name in names:
                    out.append(make_row(name,banner,start,end,banner+'ガチャ',url=WIKI,source_status=WIKI_STATUS))
    # A new-year table may not have been created for one rotation yet.
    # Accept only that rotation's validated, still-active prior-year row.
    # A stale prior-year row or future-only row cannot replace a missing table.
    if found|carry!={'常設スカウト','中堅スカウト'}:
        raise ValueError('Arknights current-year rotation tables missing')
    if {r['banner_title'] for r in out}!={'常設スカウト','中堅スカウト'}:
        raise ValueError('Arknights current standard/kernel rotation missing')
    if len({r['id'] for r in out})!=len(out):raise ValueError('duplicate Arknights rotation candidates')
    return out


def collect_official(now,get=api):
    if now.tzinfo is None:raise ValueError('aware timestamp required')
    local=now.astimezone(JST)
    listing=get('list',index=1,size=30,type='イベント')
    items=listing.get('rows')
    if not isinstance(items,list) or not items or len(items)>30:raise ValueError('Arknights event listing invalid')
    recent=[]
    for row in items:
        if type(row.get('id')) is not int or type(row.get('publishTime')) is not int or row.get('type')!='イベント':raise ValueError('invalid Japanese event list identity')
        published=dt.datetime.fromtimestamp(row['publishTime']/1000,JST)
        if local-dt.timedelta(days=60)<=published<=local:recent.append(row)
    if not recent:raise ValueError('no recent Arknights official events')
    def detail(row):
        d=get('detail',id=row['id'])
        if any(d.get(k)!=row.get(k) for k in ('id','title','publishTime','type')):raise ValueError('Arknights list/detail mismatch')
        return parse_article(d,local)
    with ThreadPoolExecutor(max_workers=3) as pool: rows=[x for batch in pool.map(detail,recent) for x in batch]
    return rows


def collect_wiki(now,get_wiki=lambda:fetch(WIKI,'arknights.wikiru.jp',4_000_000)):
    if now.tzinfo is None:raise ValueError('aware timestamp required')
    return parse_rotations(get_wiki(),now.astimezone(JST).date())


def collect(now,get=api,get_wiki=lambda:fetch(WIKI,'arknights.wikiru.jp',4_000_000)):
    return collect_official(now,get)+collect_wiki(now,get_wiki)
