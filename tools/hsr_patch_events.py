"""Extract current Japanese HSR event periods from verified bilingual patch notes.

Never borrow a clock from the activity feed or infer an unreleased version's
end date. Network/format failures leave the last good official rows intact.
"""
import argparse
from collections import Counter
import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlencode

from event_dates import is_hsr_patch_event, valid_event_dates
from tools.calendar_source_health import output_json
from tools.discover_hsr_labels import (EN_RELEASE, JA_RELEASE, Lines, UID,
                                       _duration_signature)
from tools.discover_localized_titles import (API, JST, hoyolab_listing, request_json,
                                             verified_post)
from tools.gacha_hsr import ASIA

EVENTS = Path(__file__).resolve().parents[1] / 'events.json'
STATUS = 'HoYoLAB公式認証投稿・日程確認済み'
DATE_CLOCK = re.compile(r'(20\d\d/\d\d/\d\d) (\d\d:\d\d)(?: \(([^)]+)\))?')
ZONES = {'server time': ASIA, 'サーバー時間': ASIA, 'UTC+8': ASIA, 'JST': JST, '日本時間': JST}


def event_section(lang, lines):
    label = 'New Events' if lang == 'en-us' else '新イベント'
    matches = [(i,int(m[1])) for i,line in enumerate(lines)
               if (m:=re.fullmatch(r'(\d+)\. '+label,line))]
    if len(matches)!=1:
        raise ValueError('missing or duplicate new events section')
    start, number = matches[0]
    for i in range(start+1,len(lines)):
        match = re.fullmatch(r'(\d+)\. .+',lines[i])
        if match:
            if int(match[1])!=number+1:
                raise ValueError('nonconsecutive patch section numbering')
            return start,i
    raise ValueError('new events section not closed')


def release_date(lang, lines, version, published):
    if lang == 'ja-jp':
        welcome = rf'Ver\.{re.escape(version)}「[^」]+」へようこそ[！!]'
        maintenance = r'(20\d\d/\d\d/\d\d) \d\d:\d\d \(JST\)からおよそ\d+時間を予定。'
    else:
        welcome = rf'Welcome to Version {re.escape(version)} "[^"]+"!'
        maintenance = r'Begins at (20\d\d/\d\d/\d\d) \d\d:\d\d \(UTC\+8\)\. The update will take approximately \d+ hours\.'
    begin, _ = event_section(lang, lines)
    intro = lines[:begin]
    found = [m[1] for line in intro if (m := re.fullmatch(maintenance, line))]
    if not any(re.fullmatch(welcome, line) for line in intro) or len(found) != 1:
        raise ValueError('no confirmed patch release date')
    day = dt.datetime.strptime(found[0], '%Y/%m/%d').date()
    if day != dt.datetime.fromtimestamp(published, JST).date():
        raise ValueError('patch publication date does not confirm release day')
    return day.isoformat()


def sections(lang, lines, version):
    """Use the existing unique bilingual duration signature, but retain times."""
    start, end = event_section(lang, lines)
    marker = 'イベント期間：' if lang == 'ja-jp' else 'Event Period: '
    groups = []
    for line in lines[start+1:end]:
        if line.startswith('■ '):
            groups.append((line[2:], []))
        elif groups:
            groups[-1][1].append(line)
        else:
            raise ValueError('unscoped event section')
    if not 1 <= len(groups) <= 30 or len({x[0] for x in groups}) != len(groups):
        raise ValueError('ambiguous event headings')
    result = []
    for name, body in groups:
        periods = [line[len(marker):] for line in body if line.startswith(marker)]
        if len(periods) != 1:
            raise ValueError('no unique event period')
        text = periods[0]
        during = f'During Version {version}' if lang=='en-us' else f'Ver.{version}期間中'
        if text == during:
            sig = (('version_start',version),('version_end',version))
            parts = [text,text]
        else:
            try:
                sig = _duration_signature(lang,text,version)
            except ValueError:
                # A new format must not make unrelated verified sections vanish.
                # Only skip when both locales have unsupported periods at the
                # same position; a one-sided identity conflict holds the patch.
                sig = None
            parts = re.split(r'\s+[–～〜~]\s+',text)
        result.append((name, sig, parts, body))
    return result


def date_clock(text):
    m = DATE_CLOCK.fullmatch(text)
    if not m:
        raise ValueError('unrecognized endpoint')
    instant = dt.datetime.strptime(m[1]+' '+m[2], '%Y/%m/%d %H:%M')
    if m[3] is None:
        return instant.date().isoformat(), None
    zone = ZONES.get(m[3])
    if zone is None:
        raise ValueError('unrecognized endpoint timezone')
    return tuple(instant.replace(tzinfo=zone).astimezone(JST).strftime('%Y-%m-%d %H:%M').split())


def endpoint(a, b):
    left, right = date_clock(a), date_clock(b)
    if left[0] != right[0] or (left[1] and right[1] and left[1] != right[1]):
        raise ValueError('Japanese/English period contradiction')
    # Even if the range has a trailing zone, an unzoned start is ambiguous.
    return left[0], left[1] if left[1] and right[1] else None


def reward_details(body):
    text = ' '.join(body)
    days = re.findall(r'累計(\d{1,2})日間ログイン', text)
    note = []
    if len(days) == 1 and int(days[0]) > 0:
        note.append(f'累計{int(days[0])}日間ログイン')
    free = re.findall(r'限定★5キャラクター「([^」]{1,80})」×1', text)
    if len(free) == 1 and '受け取' in text and 'ログイン' in text:
        note.append(f'限定★5 {free[0]} 1体無料配布')
    conditions = [part for part in body if part.startswith('参加条件：')]
    if len(conditions) == 1:
        level = re.match(r'参加条件：開拓レベル(\d{1,3})以上', conditions[0])
        if level:
            note.append(f'開拓レベル{level[1]}以上')
    return '／'.join(note), bool(days)


def extract(aid, version, en, ja, published):
    day = release_date('en-us', en, version, published)
    if day != release_date('ja-jp', ja, version, published):
        raise ValueError('release dates disagree')
    a, b = sections('en-us', en, version), sections('ja-jp', ja, version)
    signatures = [x[1] for x in a]
    if signatures != [x[1] for x in b]:
        raise ValueError('localized period signatures disagree')
    counts = Counter(signatures)
    result = []
    for (original, sig, left, _), (name, _, right, body) in zip(a, b):
        if sig is None or counts[sig] != 1:
            continue  # no reliable title association
        if len(name) > 180 or len(original) > 180:
            raise ValueError('oversized event title')
        if sig[0][0] == 'version_start':
            start, st = day, None
        else:
            start, st = endpoint(left[0], right[0])
        end_version = sig[1][1] if sig[1][0] == 'version_end' else None
        if end_version:
            if tuple(map(int, end_version.split('.'))) < tuple(map(int, version.split('.'))):
                raise ValueError('version deadline precedes release')
            end, et = None, None
        else:
            end, et = endpoint(left[1], right[1])
            if not et:
                raise ValueError('end clock not independently verified')
        key = 'activity-'+hashlib.sha256(f'hsr|{original}|{start}'.encode()).hexdigest()[:20]
        note, login = reward_details(body)
        url = 'https://www.hoyolab.com/article/'+aid
        row = dict(id=key, game='hsr', name=name, original_name=original,
                   start=start, end=end, kind='ログイン' if login else 'イベント',
                   official_url=url+'?lang=ja-jp', time_source_url=url+'?lang=en-us',
                   source_status=STATUS, time_zone='Asia/Tokyo', hsr_patch_version=version)
        if st:
            row['start_time'] = st
        elif sig[0][0] == 'version_start':
            row['start_label'] = 'アップデート後（時刻未確認）'
            row['start_release_verified'] = True
        if et:
            row['end_time'] = et
        if end_version:
            row.update(end_version=end_version, end_note=f'Ver.{end_version}終了まで（日時未発表）')
        if note:
            row['reward_note'] = note
        if not is_hsr_patch_event(row) or not valid_event_dates(row):
            raise ValueError('invalid extracted event')
        result.append(row)
    return result


def collect(now, fetch=request_json):
    lists = {lang:hoyolab_listing('hsr', 1, lang, fetch) for lang in ('en-us','ja-jp')}
    en, ja = lists['en-us'], lists['ja-jp']
    candidates = {}
    for aid in en.keys() & ja.keys():
        left, right = en[aid], ja[aid]
        a, b = EN_RELEASE.fullmatch(left[0]), JA_RELEASE.fullmatch(right[0])
        if not a or not b or a[1] != b[1] or left[1:] != right[1:] or left[2] != UID or left[1] > now.timestamp():
            continue
        if a[1] in candidates:
            raise ValueError('duplicate official patch version')
        candidates[a[1]] = aid
    if not candidates:
        raise ValueError('no verified parallel official patch in listing')
    rows, errors = [], []
    for version in sorted(candidates, key=lambda v: tuple(map(int,v.split('.'))), reverse=True)[:2]:
        aid = candidates[version]
        try:
            lines = []
            for lang in ('en-us','ja-jp'):
                entry = fetch(API+'getPostFull?'+urlencode({'post_id':aid}),lang)['post']
                if verified_post('hsr',entry,lang) != (aid, lists[lang][aid]):
                    raise ValueError('official patch detail identity mismatch')
                lines.append(Lines(entry['post']['content']).lines)
            rows.extend(extract(aid,version,*lines,en[aid][1]))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            errors.append(f'{aid}: {type(exc).__name__}: {exc}')
    if not rows:
        raise ValueError('no verified event periods; '+ '; '.join(errors))
    latest = max((tuple(map(int,r['hsr_patch_version'].split('.'))) for r in rows))
    # An old version-relative announcement need not be added again once
    # a newer publisher-confirmed patch proves its version has ended.
    rows = [r for r in rows if not r.get('end_version') or
            tuple(map(int,r['end_version'].split('.'))) >= latest]
    return rows, errors


def reconcile(existing, candidates, today):
    """Replace exact same-cycle external rows; preserve ambiguity/other games."""
    output = list(existing)
    log = []
    for row in candidates:
        if row['end'] and row['end'] < today:
            continue
        matched = [i for i,e in enumerate(output) if e.get('game')=='hsr' and
                   e.get('start')==row['start'] and
                   (e.get('id')==row['id'] or e.get('original_name')==row['original_name'] or
                    e.get('name') in (row['name'],row['original_name']))]
        if len(matched)>1:
            log.append(f'SKIP {row["name"]}: ambiguous same-cycle matches')
            continue
        if matched:
            i = matched[0]
            old = output[i]
            if old.get('id') != row['id'] or not (is_hsr_patch_event(old) or
                (old.get('source_status')=='外部API・要確認' and not old.get('official_url') and
                 not old.get('start_time') and not old.get('end_time'))):
                log.append(f'SKIP {row["name"]}: existing independent source')
                continue
            if old != row:
                output[i] = row
                log.append(f'UPDATE {row["name"]}')
        else:
            if any(e.get('id')==row['id'] for e in output):
                raise ValueError('candidate ID collision')
            output.append(row)
            log.append(f'ADD {row["name"]}')
    return sorted(output,key=lambda e:(e['start'],e['game'],e['name'])) if log and any(x.startswith(('UPDATE','ADD')) for x in log) else output, log


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--events',type=Path,default=EVENTS)
    parser.add_argument('--apply',action='store_true')
    args = parser.parse_args(argv)
    existing = json.loads(args.events.read_bytes())
    if not isinstance(existing,list) or len({e['id'] for e in existing})!=len(existing):
        raise ValueError('invalid calendar rows')
    now = dt.datetime.now(JST)
    try:
        candidates, errors = collect(now)
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        print(f'::warning title=HSR official patch events held::{type(exc).__name__}: {exc}')
        return 0
    for error in errors:
        print(f'HSR patch section deferred: {error}')
    updated, log = reconcile(existing,candidates,now.date().isoformat())
    for line in log:
        print(line)
    print(f'HSR official patch events: {len(candidates)} verified, {len(updated)} calendar rows, mode={"apply" if args.apply else "preview"}')
    if args.apply and updated!=existing:
        output_json(args.events,updated)
    return 0


if __name__=='__main__':
    raise SystemExit(main())
