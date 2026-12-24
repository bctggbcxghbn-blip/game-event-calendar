"""Discover exact Japanese titles from publisher-owned multilingual records.

Only same-ID, same-author / same-CMS records are joined. No machine translation,
fuzzy match, date-only match, event period or event ID changes.
"""
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import json
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from tools.discover_genshin_version import CMS as GENSHIN_CMS
from tools.discover_zzz_version import JP_CMS as ZZZ_CMS
from tools.gacha_hsr import API

JST = dt.timezone(dt.timedelta(hours=9))
JP = re.compile(r'[\u3040-\u30ff\u3400-\u9fff]')
EN = re.compile(r'[A-Za-z]{3,}')
LANGS = ('en-us','ja-jp')
CMS = {
    'genshin': (GENSHIN_CMS, 'https://genshin.hoyoverse.com/ja/news/detail/', ('395','396','397','398'), {'iAppId':32}),
    'zzz': (ZZZ_CMS, 'https://zenless.hoyoverse.com/ja-jp/news/', ('296',), {}),
}
GIDS = {'genshin':2,'hsr':6}
AUTHORS = {
    'genshin': {
        '1015537': ('Official Big Boss','Official Big Boss'),
        '206178201': ('The Adventurous Life of Hilichurls','ヒルチャールの冒険生活'),
    },
    'hsr': {'172534910': ('HonkaiSR Official','HonkaiSR Official'),
            '206178250': ('Official Assistant','Official Assistant')},
}
POST_URL = 'https://www.hoyolab.com/article/'
MAX_BYTES = 8 * 1024 * 1024
MAX_DIRECT = 28


def request_json(url, language):
    request = Request(url, headers={'User-Agent':'GameEventCalendar/1.0', 'x-rpc-language':language,
                                   'Accept':'application/json','Referer':'https://www.hoyolab.com/'})
    with urlopen(request, timeout=10) as response:
        if response.geturl() != url:
            raise ValueError('localized source redirect')
        raw = response.read(MAX_BYTES+1)
    if len(raw) > MAX_BYTES:
        raise ValueError('localized source too large')
    payload = json.loads(raw)
    if not isinstance(payload,dict) or payload.get('retcode')!=0 or not isinstance(payload.get('data'),dict):
        raise ValueError('localized source unavailable')
    return payload['data']


def cms_listing(game, channel, lang, fetch=request_json):
    base, _, _, extras = CMS[game]
    url = base+'getContentList?'+urlencode(dict(sLangKey=lang,iChanId=channel,iPageSize=40,iPage=1,**extras))
    rows = fetch(url, lang)['list']
    if not isinstance(rows,list) or len(rows)>40:
        raise ValueError('localized CMS list invalid')
    # IDs are publisher-wide; require the requested news channel in both languages.
    result={}
    for row in rows:
        if not isinstance(row,dict) or str(channel) not in row.get('sChanId',[]):
            continue
        aid=str(row.get('iInfoId',''))
        title=row.get('sTitle')
        stamp=row.get('dtStartTime')
        if not re.fullmatch(r'[1-9][0-9]{0,11}',aid) or not isinstance(title,str) or not isinstance(stamp,str):
            continue
        key=(title.strip(),stamp)
        if aid in result and result[aid]!=key:
            raise ValueError('conflicting localized CMS identity')
        result[aid]=key
    return result


def verified_post(game, entry, lang):
    if not isinstance(entry,dict):
        return None
    post,user=entry.get('post',{}),entry.get('user',{})
    if not isinstance(post,dict) or not isinstance(user,dict):
        return None
    uid=str(post.get('uid',''))
    cert=user.get('certification',{})
    aid=str(post.get('post_id',''))
    title=post.get('subject')
    if (str(post.get('game_id'))!=str(GIDS[game]) or post.get('lang')!=lang
            or uid not in AUTHORS[game] or str(user.get('uid'))!=uid
            or not isinstance(cert,dict) or cert.get('type')!=1
            or cert.get('desc')!=AUTHORS[game][uid][LANGS.index(lang)]
            or not re.fullmatch(r'[1-9][0-9]{0,15}',aid) or not isinstance(title,str)
            or type(post.get('created_at')) is not int):
        return None
    return aid,(title.strip(),post['created_at'],uid)


def hoyolab_listing(game, category, lang, fetch=request_json):
    url=API+'getNewsList?'+urlencode(dict(gids=GIDS[game],type=category,page_size=50))
    rows=fetch(url,lang)['list']
    if not isinstance(rows,list) or len(rows)>50:
        raise ValueError('localized HoYoLAB list invalid')
    result={}
    for row in rows:
        value=verified_post(game,row,lang)
        if value is None: continue
        aid,key=value
        if aid in result and result[aid]!=key:
            raise ValueError('conflicting localized HoYoLAB identity')
        result[aid]=key
    return result


def hoyolab_detail(game, aid, lang, fetch=request_json):
    url=API+'getPostFull?'+urlencode({'post_id':aid})
    entry=fetch(url,lang)['post']
    value=verified_post(game,entry,lang)
    if value is None or value[0]!=aid:
        raise ValueError('localized HoYoLAB detail identity mismatch')
    return {aid:value[1]}


def title_pairs(english, japanese):
    """Return exact titles and only explicitly delimited event-name aliases."""
    if not EN.search(english) or JP.search(english) or not JP.search(japanese):
        return []
    # Prefer the short event name over translated boilerplate when both headings
    # explicitly mark the name. The full notice and bare event map identically.
    en=re.fullmatch(r'["“](.+)["”] Event(?: Details|: .+| - .+)',english)
    if en is None:
        en=re.fullmatch(r'(.+?) Event: .+',english)
    ja=re.fullmatch(r'(?:イベント「([^」]+)」(?:について|[：:].+)?|「([^」]+)」イベント詳細)',japanese)
    if en and ja:
        short=ja.group(1) or ja.group(2)
        return [(english,short),(en.group(1),short)]
    return [(english,japanese)]


def join_records(game, en, ja, url, evidence_kind, today):
    rows=[]
    for aid in sorted(en.keys() & ja.keys()):
        left,right=en[aid],ja[aid]
        # Publication metadata and, for HoYoLAB, publisher UID must agree.
        if left[1:] != right[1:]:
            continue
        source=url(aid,'ja-jp')
        for english,japanese in title_pairs(left[0],right[0]):
            rows.append(dict(game=game,english_name=english,japanese_name=japanese,
                             source_url=source,source_type='official',reviewed_on=today,
                             evidence_kind=evidence_kind,source_id=aid,
                             english_source_url=url(aid,'en-us')))
    return rows


def discover(events, needed, fetch=request_json, today=None):
    """Independently bound each endpoint, retaining all unrelated verified pairs.

    'needed' is a set of (game, exact or unwrapped English title). Any network
    failure simply leaves that source's unresolved labels untouched.
    """
    today=today or dt.datetime.now(JST).date().isoformat()
    ids={game:set() for game in GIDS}
    games={g for g,_ in needed}
    for event in events:
        game=event.get('game')
        if game not in games or game not in GIDS: continue
        if not any((game,event.get(k)) in needed for k in ('name','original_name')):continue
        for key in ('official_url','url'):
            url=event.get(key)
            if not isinstance(url,str):continue
            try:p=urlsplit(url)
            except ValueError:continue
            m=re.fullmatch(r'/article/([1-9][0-9]{0,15})',p.path)
            if p.scheme=='https' and p.netloc=='www.hoyolab.com' and m:
                ids[game].add(m[1])
    tasks=[]
    post_link=lambda aid,lang:POST_URL+aid+'?lang='+lang
    for game in games:
        if game in GIDS:
            tasks += [(game,'hoyolab_list:'+str(t),lambda l,g=game,t=t:hoyolab_listing(g,t,l,fetch),post_link)
                      for t in (1,2,3)]
            tasks += [(game,'hoyolab_detail:'+aid,lambda l,g=game,a=aid:hoyolab_detail(g,a,l,fetch),post_link)
                      for aid in sorted(ids[game],key=int,reverse=True)[:MAX_DIRECT]]
        if game in CMS:
            tasks += [(game,'cms:'+c,lambda l,g=game,c=c:cms_listing(g,c,l,fetch),
                       lambda aid,l,g=game:(CMS[g][1] if l=='ja-jp' else CMS[g][1].replace('/ja/','/en/').replace('/ja-jp/','/en-us/'))+aid)
                      for c in CMS[game][2]]
    def run(task):
        game,kind,reader,link=task
        try:
            left,right=reader('en-us'),reader('ja-jp')
            pairs=join_records(game,left,right,link,kind.split(':')[0]+'_same_id',today)
            matched = [p for p in pairs if (p['game'],p['english_name']) in needed]
            # Main HSR news channel also carries multilingual version update
            # bodies; a single same-ID story can identify multiple events.
            if game == 'hsr' and kind == 'hoyolab_list:1':
                from tools.discover_hsr_labels import collect_from_listing
                try:
                    patch_errors=[]
                    matched.extend(collect_from_listing(left,right,needed,today,fetch,API,verified_post,patch_errors))
                    if patch_errors:
                        return matched,dict(game=game,source='hoyolab_patch_section',reason='; '.join(patch_errors))
                except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError) as exc:
                    return matched,dict(game=game,source='hoyolab_patch_section',reason=str(exc))
            return matched,None
        except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError) as exc:
            return [],dict(game=game,source=kind,reason=str(exc))
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(run,tasks))
    if 'wuwa' in games:
        from tools import discover_wuwa_labels
        try:
            results.append((discover_wuwa_labels.collect(needed,today),None))
        except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError) as exc:
            results.append(([],dict(game='wuwa',source='parallel_patch',reason=str(exc))))
    unique={}
    for pairs,_ in results:
        for p in pairs:
            unique[(p['game'],p['english_name'],p['japanese_name'],p['source_url'])]=p
    return list(unique.values()),[err for _,err in results if err]
