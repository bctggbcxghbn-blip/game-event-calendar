"""Read-only discovery of NTE limited characters/arcs from Japanese official notices."""
import datetime as dt
import hashlib
import re

from tools.discover_nte_version import NEWS, official, fetch, NewsParser, PatchParser, clean, JST

TITLE = re.compile(r'(?:Ver\.\d+(?:\.\d+)+「[^」]+」アップデートのお知らせ|20\d{2}年\d{1,2}月\d{1,2}日\s*メンテナンスのお知らせ)')
HEADER = re.compile(r'^\s*(新)?限定Sランク(キャラ(?:クター)?|弧盤)「([^」]+)」\s*(復刻)?(?=\s|$)')
DAY = r'(?:(20\d{2})年)?(\d{1,2})月(\d{1,2})日'
CLOCK = r'(\d{1,2}:\d{2})'
MAINT = re.compile(r'メンテナンス時間:\s*' + DAY + r'\s*' + CLOCK + r'\s*[-–—~]\s*' + CLOCK + r'\s*\(JST\)')
PERIOD = re.compile(
    r'開放期間:\s*' + DAY + r'\s*(?:(メンテナンス終了後|アップデート後)|' + CLOCK + r')\s*'
    r'[-–—~]\s*' + DAY + r'\s*' + CLOCK + r'\s*\(JST\)'
    r'(?=\s|$)'
)


def date_after(reference, year, month, day, *, days=120):
    """Permit only a unique plausible calendar date from the notice/date anchor."""
    ys = [int(year)] if year else [reference.year - 1, reference.year, reference.year + 1]
    candidates = []
    for y in ys:
        try:
            d = dt.date(y, int(month), int(day))
        except ValueError:
            continue
        if 0 <= (d-reference).days <= days:
            candidates.append(d)
    if len(candidates) != 1:
        raise ValueError('NTE banner day lacks an unambiguous year')
    return candidates[0]




def clock(value):
    return dt.time.fromisoformat(value.zfill(5))


def parse(html, listing_title, url):
    if not official(url) or url == NEWS:
        raise ValueError('nonofficial NTE banner article')
    p = PatchParser()
    p.feed(html)
    title = clean(''.join(p.title))
    if not p.lang_ja or title != listing_title or not TITLE.fullmatch(title):
        raise ValueError('NTE official listing/article title mismatch')
    published = dt.datetime.strptime(re.search(r'/gamenews/(\d{8})/', url).group(1), '%Y%m%d').date()
    body = clean(''.join(p.body))
    result = []
    for block in body.split('●')[1:]:
        h = HEADER.match(block)
        if not h:
            continue
        is_new, typ, name, rerun = h.groups()
        if is_new and rerun:
            raise ValueError('NTE banner is both new and rerun')
        # Only use the dedicated first field; never accidentally use a cosmetic
        # discount or reward date later in the same bulletin.
        remainder = block[h.end():].lstrip()
        period = PERIOD.match(remainder)
        if not period or len(re.findall(r'開放期間:', remainder)) != 1:
            raise ValueError('NTE banner schedule absent or ambiguous')
        sy, sm, sd, relative, st, ey, em, ed, et = period.groups()
        start = date_after(published, sy, sm, sd)
        end = date_after(start, ey, em, ed)
        end_time = clock(et)
        if relative:
            windows = MAINT.findall(body)
            if len(set(windows)) != 1:
                raise ValueError('NTE relative banner lacks unique maintenance anchor')
            my, mm, md, mstart, mend = windows[0]
            maintenance_date = date_after(published, my, mm, md)
            if start != maintenance_date or clock(mstart) >= clock(mend):
                raise ValueError('NTE banner conflicts with maintenance date')
        elif start == end and clock(st) > end_time:
            raise ValueError('NTE reversed banner clock')
        kind = ('復刻' if rerun else '新' if is_new else '')
        kind = kind + ('キャラ' if typ.startswith('キャラ') else '武器・装備') if kind else ('ガチャ（新規・復刻未確認）' if typ.startswith('キャラ') else '武器・装備ガチャ')
        key = hashlib.sha256(('nte|'+name+'|'+start.isoformat()+'|'+typ).encode()).hexdigest()[:20]
        row = dict(id='nte-official-gacha-'+key,game='nte',kind=kind,name=name,start=start.isoformat(),end=end.isoformat(),
                   official_url=url,source_status='公式日本語告知・JST（開始時刻未確定）' if relative else '公式日本語告知・JST確認済み',
                   end_time=end_time.strftime('%H:%M'),time_zone='JST')
        if not relative:
            row['start_time']=clock(st).strftime('%H:%M')
        result.append(row)
    if not result and re.search(r'限定Sランク(?:キャラ|弧盤)「',body):
        raise ValueError('NTE banner headings changed')
    return result


def collect(now):
    """Return current/upcoming named banners, excluding expired notices."""
    if now.tzinfo is None:
        raise ValueError('timezone-aware timestamp required')
    local = now.astimezone(JST)
    p=NewsParser()
    p.feed(fetch(NEWS))
    listing={url:title for url,title in p.rows if TITLE.fullmatch(title)}
    if not listing:
        raise ValueError('no NTE official notices')
    merged={}
    releases=[]
    for url,title in listing.items():
        article_rows=parse(fetch(url),title,url)
        if title.startswith('Ver.'):
            releases.append((title,article_rows))
        for row in article_rows:
            deadline=dt.datetime.fromisoformat(row['end']+'T'+row['end_time']).replace(tzinfo=JST)
            if deadline + dt.timedelta(minutes=1) <= local:
                continue
            key=row['id']
            if key in merged:
                prev=merged[key]
                if any(prev.get(f)!=row.get(f) for f in ('start','end','start_time','end_time','kind')):
                    raise ValueError('conflicting NTE banner notices')
                if row['official_url'] < prev['official_url']:
                    continue
            merged[key]=row
    # Publisher phase-two previews never override a later, detailed official
    # site announcement. Optional source failures hold only the preview.
    if releases:
        from tools.nte_publisher_gacha import supplement
        title,front=max(releases,key=lambda x:tuple(map(int,re.match(r'Ver\.([0-9.]+)',x[0])[1].split('.'))))
        try:
            for row in supplement(title,front,local):
                if not any(r['name']==row['name'] and r['kind']==row['kind']
                           and r['start']<=row['end'] and row['start']<=r['end']
                           for r in merged.values()):
                    merged[row['id']]=row
        except (ValueError,OSError,UnicodeError) as exc:
            print('NTE publisher preview held:',str(exc)[:180])
    return sorted(merged.values(), key=lambda r:(r['start'],r['name'],r['id']))
