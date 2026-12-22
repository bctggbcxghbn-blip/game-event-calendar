"""Match publisher's parallel EN/JP WuWa version-event sections conservatively.

The site's IDs differ by locale. Match the same version patch and exact ordered
type/date signatures, not calendar event dates or approximate titles. When a
signature is duplicated or the article structures disagree, emit no pairs.
"""
from collections import Counter
import datetime as dt
from html.parser import HTMLParser
import json
import re
from urllib.request import Request,urlopen
from tools.discover_wuwa_version import BASE,MAX_BYTES

URLS={'en':'https://wutheringwaves.kurogames.com/en/main/news/detail/',
      'jp':'https://wutheringwaves.kurogames.com/jp/main/news/detail/'}
TITLE={'en':re.compile(r'Patch Notes for (?:Wuthering Waves )?Version (\d+\.\d+): .+'),
       'jp':re.compile(r'Ver\.(\d+\.\d+)「[^」]+」\s*コンテンツ紹介')}
TYPES={'en':{'Leisure Event':'leisure','Area Exploration Event':'area','Photo Collection Event':'photo',
             'Combat Event':'combat','Featured Exploration Event':'exploration','7-Day Login Event':'login7',
             'Limited-Time Login Event':'login'},
       'jp':{'ミニイベント':'leisure','エリア探索イベント':'area','留まる影収集イベント':'photo',
             '戦闘イベント':'combat','期間限定探索依頼イベント':'exploration','7日間ログインボーナス':'login7',
             '期間限定ログインボーナス':'login'}}
HEAD={'en':('✦New Events & Gameplay Features✦','Special Events:','✦New Merch✦'),
      'jp':('✦新イベント＆新コンテンツ✦','【バージョンイベント】：','✦ストア新商品✦')}


class Lines(HTMLParser):
    def __init__(self,source):
        super().__init__(convert_charrefs=True)
        self.parts=[]; self.lines=[]
        self.feed(source); self.flush()
    def flush(self):
        value=' '.join(''.join(self.parts).split())
        if value:self.lines.append(value)
        self.parts=[]
    def handle_starttag(self,tag,attrs):
        if tag in ('p','br','div','h1','h2','h3','li'):self.flush()
    def handle_endtag(self,tag):
        if tag in ('p','div','h1','h2','h3','li'):self.flush()
    def handle_data(self,data):
        self.parts.append(data)


def read(lang,path):
    if lang not in URLS or not (path=='MainMenu.json' or re.fullmatch(r'article/[1-9][0-9]{0,11}\.json',path)):
        raise ValueError('invalid WuWa localized path')
    url=BASE.replace('/jp/',f'/{lang}/')+path
    with urlopen(Request(url,headers={'User-Agent':'GameEventCalendar/1.0'}),timeout=10) as r:
        if r.geturl()!=url:raise ValueError('WuWa localization redirect')
        raw=r.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError('WuWa localization response too large')
    return json.loads(raw)


def listing(lang,data):
    rows=data['article']
    if not isinstance(rows,list) or len(rows)>3000:raise ValueError('WuWa patch listing invalid')
    results={}
    for row in rows:
        title=row.get('articleTitle','')
        m=TITLE[lang].fullmatch(title)
        aid=row.get('articleId')
        if not m or type(aid) is not int or not 0<aid<10**12:continue
        date=dt.datetime.strptime(row['startTime'],'%Y-%m-%d %H:%M:%S').date()
        record=(aid,title,date)
        if m[1] in results and results[m[1]]!=record:raise ValueError('conflicting localized WuWa patch')
        results[m[1]]=record
    return results


def signature(lang,value,version):
    # A permanent/relative version start is distinguished from an exact date.
    # Date comparisons here are article identity evidence only, never applied
    # to event periods or timezone conversion.
    if lang=='en':
        dates=re.findall(r'(20\d{2})-(\d{2})-(\d{2})',value)
        relative=bool(re.search(r'Version '+re.escape(version)+r' [Uu]pdate',value))
        permanent='Permanently available' in value
    else:
        dates=re.findall(r'(20\d{2})年(\d{1,2})月(\d{1,2})日',value)
        relative=bool(re.search(r'Ver\.?'+re.escape(version)+r'のアップデート後',value))
        permanent='常時開放' in value
    if permanent and relative and not dates:F='permanent'
    elif relative and len(dates)==1:F='relative'
    elif not relative and len(dates)==2 and not permanent:F='dated'
    else:raise ValueError('WuWa event duration format changed')
    return F,tuple(dt.date(*map(int,d)).isoformat() for d in dates)


def sections(lang,body,version):
    lines=Lines(body).lines
    first,second,last=HEAD[lang]
    if any(lines.count(x)!=1 for x in (first,second,last)):
        raise ValueError('WuWa event section missing or ambiguous')
    a,b,c=(lines.index(x) for x in (first,second,last))
    if b!=a+1 or c<=b:raise ValueError('WuWa event section order changed')
    types='|'.join(map(re.escape,TYPES[lang]))
    regex=(re.compile(r'\[([^\]]+)\] ('+types+r')') if lang=='en'
           else re.compile(r'('+types+r')「([^」]+)」'))
    prefix=('✦Duration:' if lang=='en' else None)
    result=[]; title=kind=None; windows=[]
    def finish():
        if title is not None:
            if len(windows)!=1:raise ValueError('WuWa event missing unique duration')
            result.append((title,(kind,*signature(lang,windows[0],version))))
    for line in lines[b+1:c]:
        match=regex.fullmatch(line)
        if match:
            finish()
            title,category=(match[1],match[2]) if lang=='en' else (match[2],match[1])
            kind=TYPES[lang][category];windows=[]
        elif line.startswith(prefix if lang=='en' else ('✦開催期間：','✦開放時間：')):
            if title is None:raise ValueError('unscoped WuWa event duration')
            windows.append(line)
    finish()
    if not 1<=len(result)<=30 or len({name for name,_ in result})!=len(result):
        raise ValueError('invalid WuWa event headings')
    return result


def collect(needed,today,fetch=read):
    en,jp=(listing(lang,fetch(lang,'MainMenu.json')) for lang in ('en','jp'))
    versions=sorted(en.keys() & jp.keys(),key=lambda val:tuple(map(int,val.split('.'))),reverse=True)[:1]
    result=[]
    for version in versions:
        left,right=en[version],jp[version]
        if left[2]!=right[2] or left[2]>dt.date.fromisoformat(today):
            continue
        rows=[]
        for lang,meta in (('en',left),('jp',right)):
            article=fetch(lang,f'article/{meta[0]}.json')
            if (article.get('articleId')!=meta[0] or article.get('articleTitle')!=meta[1]
                    or dt.datetime.strptime(article['startTime'],'%Y-%m-%d %H:%M:%S').date()!=meta[2]):
                raise ValueError('WuWa localization listing/detail mismatch')
            rows.append(sections(lang,article['articleContent'],version))
        a,b=rows
        signatures=[sig for _,sig in a]
        if signatures!=[sig for _,sig in b]:continue
        unique=Counter(signatures)
        for (english,sig),(japanese,_) in zip(a,b):
            if unique[sig]!=1 or ('wuwa',english) not in needed:continue
            result.append(dict(game='wuwa',english_name=english,japanese_name=japanese,
                               source_url=URLS['jp']+str(right[0]),english_source_url=URLS['en']+str(left[0]),
                               source_type='official',reviewed_on=today,evidence_kind='official_parallel_patch_section',
                               source_id=str(right[0]),version=version))
    return result
