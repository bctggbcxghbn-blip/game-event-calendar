"""Supplement existing calendar importers with verified Japanese gacha announcements.

Each adapter is read-only and independent. A failed/empty source cannot remove
existing rows. Only narrowly matched, overlapping items are reconciled.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unicodedata
from urllib.parse import urlsplit

from event_dates import valid_event_dates

ROOT = Path(__file__).resolve().parents[1]
GAMES = ('genshin', 'zzz', 'nte', 'endfield', 'wuwa', 'hsr', 'arknights')
HOSTS = {
    'genshin': ('genshin.hoyoverse.com', 'www.hoyolab.com'),
    'zzz': ('zenless.hoyoverse.com', 'www.hoyolab.com'),
    'nte': ('nte.perfectworld.com',),
    'endfield': ('endfield.gryphline.com',),
    'wuwa': ('wutheringwaves.kurogames.com',),
    'hsr': ('hsr.hoyoverse.com', 'www.hoyolab.com', 'prtimes.jp'),
    'arknights': ('arknights.jp',),
}
JST = dt.timezone(dt.timedelta(hours=9))
MAX_ROWS = 80
MAX_SECONDS = 105


def title_key(value):
    # Match punctuation-only variants, not substrings or unrelated banners.
    return ''.join(c for c in unicodedata.normalize('NFKC', str(value)).casefold()
                   if not c.isspace() and not unicodedata.category(c).startswith(('P', 'S')))


def gacha_kind(kind):
    return (str(kind).lower() in ('gacha', 'banner', 'wish')
            or bool(re.search('ガチャ|新キャラ|復刻キャラ|新武器|復刻武器|スカウト|祈願|跳躍|変調|集音|限定ボード|弧盤', str(kind))))


def family(row):
    kind = str(row.get('kind', ''))
    if re.search('武器|装備|弧盤|音動機|光円錐|武庫', kind):
        return 'equipment'
    if re.search('キャラ|共鳴者|エージェント|オペレーター|新規・復刻|特別スカウト|再現スカウト', kind):
        return 'character'
    return None


def official_origin(row):
    try:
        p = urlsplit(row.get('official_url') or '')
        if row.get('game')=='nte' and p.netloc in ('prtimes.com','prtimes.jp'):
            from tools.nte_publisher_gacha import is_preview_source
            return is_preview_source(row)
        if row.get('game')=='arknights':
            return p.scheme=='https' and p.netloc=='arknights.jp' and re.fullmatch(r'/news/[1-9][0-9]*',p.path) is not None and not p.query and not p.fragment
        return p.scheme == 'https' and p.netloc in HOSTS.get(row.get('game'), ()) and bool(p.path.strip('/'))
    except ValueError:
        return False


def permitted_rotation(row):
    # Explicitly a reference, not an official publisher URL. Do not grant
    # arbitrary Wiki sites the same authority as official notices.
    from tools.gacha_arknights import WIKI,WIKI_STATUS
    return (row.get('game')=='arknights' and row.get('url')==WIKI and not row.get('official_url')
            and row.get('source_status')==WIKI_STATUS and row.get('banner_title') in ('常設スカウト','中堅スカウト')
            and not row.get('start_time') and not row.get('end_time') and row.get('end') is not None)


def validate(game, rows):
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError('invalid candidate count')
    ids = set()
    keys = set()
    for row in rows:
        if not isinstance(row, dict) or row.get('game') != game or not valid_event_dates(row):
            raise ValueError('invalid candidate game or date')
        for name in ('id', 'kind', 'name', 'source_status'):
            if not isinstance(row.get(name), str) or not row[name].strip() or len(row[name]) > 250:
                raise ValueError('invalid candidate field '+name)
        if not gacha_kind(row['kind']) or not title_key(row['name']) or not (official_origin(row) or permitted_rotation(row)):
            raise ValueError('non-gacha or unverified source')
        for side in ('start', 'end'):
            value = row.get(side+'_time')
            if value is not None and not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?', str(value)):
                raise ValueError('invalid candidate clock')
        key = (title_key(row['name']),family(row),row['start'],row['end'],row.get('banner_title') if game=='arknights' else None)
        if row['id'] in ids or key in keys:
            raise ValueError('duplicate official candidate')
        keys.add(key)
        ids.add(row['id'])
    return rows


def overlap(a, b):
    # Unknown ends are start-only markers. Do not assume an interval.
    return a['start'] <= (b.get('end') or b['start']) and b['start'] <= (a.get('end') or a['start'])


def matches(a, b):
    if (a.get('game') != b['game'] or not gacha_kind(a.get('kind'))
            or not a.get('start') or title_key(a.get('name')) != title_key(b['name'])):
        return False
    if b['game']=='arknights' and a.get('banner_title') and b.get('banner_title') and a['banner_title']!=b['banner_title']:
        return False
    f1, f2 = family(a), family(b)
    if f1 and f2 and f1 != f2:
        return False
    return overlap(a,b)


def reconcile(events, rows):
    result = list(events)
    for row in rows:
        exact = [e for e in result if e.get('id') == row['id']]
        if exact and any(e.get('game') != row['game'] for e in exact):
            raise ValueError('candidate ID collides with another game')
        candidates = [e for e in result if e.get('id') == row['id'] or matches(e,row)]
        if row.get('game')=='nte':
            from tools.nte_publisher_gacha import is_preview_source
            if is_preview_source(row) and any(official_origin(old) and not is_preview_source(old)
                                               for old in candidates):
                continue
        if permitted_rotation(row) and any(official_origin(old) for old in candidates):
            continue
        # A later detailed period supersedes an earlier start-only preview.
        # Never downgrade already verified end dates to a start-only marker.
        if row.get('end') is None and any(official_origin(old) and old.get('end') and old['start']==row['start'] for old in candidates):
            continue
        # Do not silently override a separately verified official banner of the
        # same name but differing period. Wiki/feed rows can be corrected.
        for old in candidates:
            if (old.get('id') != row['id'] and official_origin(old)
                    and (old['start'],old.get('end')) != (row['start'],row.get('end'))
                    and not (row.get('game')=='nte' and is_preview_source(old)
                             and not is_preview_source(row))
                    and not (old.get('end') is None and old['start']==row['start'] and row.get('end') is not None)):
                raise ValueError('conflicting official periods for '+row['name'])
        replacement = dict(row)
        # Keep an already verified clock only when its date agrees AND its source
        # is an official publisher; never borrow clocks from Wiki estimates.
        for old in candidates:
            if not official_origin(old) or (row.get('game')=='nte' and is_preview_source(old)):
                continue
            for side in ('start','end'):
                key = side+'_time'
                if (key not in replacement and old.get(key) and old.get(side) == replacement.get(side)
                        and str(old.get(side+'_time_zone') or old.get('time_zone','')).upper() in ('JST','ASIA/TOKYO')):
                    replacement[key] = old[key]
                    replacement[side+'_time_zone'] = 'JST'
        result = [e for e in result if e not in candidates]
        result.append(replacement)
    return sorted(result,key=lambda e:(e.get('start',''),e.get('game',''),e.get('name',''),e.get('id','')))


def run_source(game, now, source=None):
    command=[sys.executable,'-B','-m','tools.update_gacha_official','--collect-game',game,'--now',now.isoformat()]
    if source:
        command+=['--arknights-source',source]
    proc=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=MAX_SECONDS)
    if proc.returncode:
        raise RuntimeError((proc.stderr or proc.stdout).strip()[-600:])
    # The child writes one marked JSON result even if upstream emits diagnostics.
    matches=[line[len('GACHA_RESULT:'):] for line in proc.stdout.splitlines() if line.startswith('GACHA_RESULT:')]
    if len(matches)!=1:
        raise ValueError('missing or ambiguous adapter output')
    return validate(game,json.loads(matches[0]))


def validate_arknights_source(source, rows):
    rows=validate('arknights',rows)
    predicate=official_origin if source=='official' else permitted_rotation
    if not all(predicate(row) for row in rows) or (source=='wiki' and not rows):
        raise ValueError('invalid Arknights '+source+' candidates')
    return rows


def run_game(game, now):
    if game!='arknights':
        return run_source(game,now)
    # Separate subprocesses and timeouts: a Wiki failure must not suppress
    # official results, and an official failure must not suppress Wiki results.
    results={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures={pool.submit(run_source,game,now,source):source for source in ('official','wiki')}
        for future in concurrent.futures.as_completed(futures):
            source=futures[future]
            try:
                results[source]={'rows':validate_arknights_source(source,future.result())}
            except Exception as exc:
                results[source]={'reason':str(exc)[:700]}
    return results


def reconcile_arknights_sources(current, sources):
    reports={}
    accepted=[]
    for source in ('official','wiki'):
        try:
            entry=sources[source]
            if 'reason' in entry:
                raise ValueError(entry['reason'])
            rows=validate_arknights_source(source,entry['rows'])
            current=reconcile(current,rows) if rows else current
            accepted.extend(rows)
            reports[source]={'status':'ready' if rows else 'no_confirmed_current_or_upcoming','count':len(rows)}
        except (ValueError,KeyError,TypeError) as exc:
            reports[source]={'status':'held','reason':str(exc)[:700]}
    official=reports['official']
    wiki=reports['wiki']
    return current,{'status':official['status'], 'count':len(accepted),'rows':accepted,
                    'wiki_status':wiki['status'],'sources':reports,
                    **({'reason':official['reason']} if official['status']=='held' else {})}


def plan(events, now, games=GAMES, collector=run_game):
    reports={}
    collected={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(games) or 1) as pool:
        futures={pool.submit(collector,game,now):game for game in games}
        for future in concurrent.futures.as_completed(futures):
            game=futures[future]
            try:
                result=future.result()
                collected[game]=result if game=='arknights' and isinstance(result,dict) else validate(game,result)
            except Exception as exc:
                reports[game]={'status':'held','reason':str(exc)[:700]}
    current=list(events)
    for game in games:
        if game not in collected:
            continue
        if game=='arknights' and isinstance(collected[game],dict):
            current,reports[game]=reconcile_arknights_sources(current,collected[game])
            continue
        try:
            rows=[dict(row,open_end_checked_on=now.astimezone(JST).date().isoformat())
                  if row.get('end') is None else row for row in collected[game]]
            candidate=reconcile(current,rows) if rows else current
            reports[game]={'status':'ready' if rows else 'no_confirmed_current_or_upcoming',
                           'count':len(rows),'rows':rows}
            current=candidate
        except ValueError as exc:
            reports[game]={'status':'held','reason':str(exc)}
    return current,reports


def write_json(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        temp=Path(f.name)
        f.write((json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode())
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--apply',action='store_true')
    p.add_argument('--dry-run',action='store_true')
    p.add_argument('--game',choices=GAMES,action='append')
    p.add_argument('--collect-game',choices=GAMES,help=argparse.SUPPRESS)
    p.add_argument('--arknights-source',choices=('official','wiki'),help=argparse.SUPPRESS)
    p.add_argument('--now',type=dt.datetime.fromisoformat)
    p.add_argument('--report',type=Path)
    args=p.parse_args()
    if args.apply and args.dry_run:
        p.error('choose apply or dry-run')
    now=args.now or dt.datetime.now(JST)
    if now.tzinfo is None:
        p.error('aware datetime required')
    if args.collect_game:
        adapter=importlib.import_module('tools.gacha_'+args.collect_game)
        if args.arknights_source:
            if args.collect_game!='arknights':
                p.error('Arknights source selector requires arknights')
            rows=validate_arknights_source(args.arknights_source,
                    getattr(adapter,'collect_'+args.arknights_source)(now))
        else:
            rows=validate(args.collect_game,adapter.collect(now))
        print('GACHA_RESULT:'+json.dumps(rows,ensure_ascii=False))
        return
    path=ROOT/'events.json'
    old=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(old,list) or any(not isinstance(e,dict) for e in old):
        raise ValueError('invalid existing calendar')
    games=tuple(dict.fromkeys(args.game or GAMES))
    current,reports=plan(old,now,games)
    changed=current!=old
    if args.apply and changed:
        write_json(path,current)
    if args.report:
        write_json(args.report,{'checked_at':now.isoformat(),'read_only':not args.apply,
                                'would_change':changed,'games':reports})
    for game,report in reports.items():
        if report.get('wiki_status')=='held':
            print(f'::warning title=Gacha Wiki held::{game}: preserving prior Wiki data; {report["sources"]["wiki"]["reason"]}')
        if report['status']=='held':
            print(f'::warning title=Gacha source held::{game}: preserving prior data; {report["reason"]}')
    print(json.dumps({'read_only':not args.apply,'changed':args.apply and changed,
                      'would_change':changed,'games':reports},ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
