"""Append independently reviewed limited events; relabel exact challenge identities.

Preview by default, --apply in the data workflow. Do not guess missing dates.
"""
import argparse
import datetime as dt
import json
from pathlib import Path
import tempfile
import os

from event_dates import valid_event_dates

ROOT = Path(__file__).resolve().parents[1]
END = 'https://endfield.gryphline.com/ja-jp/news/0740'
ARK = 'https://arknights.jp/news/5365'
CHALLENGE = 'チャレンジ'


def reviewed(name, key, start, end, kind='イベント', start_time=None, end_time=None,
             *, game='endfield', url=END, end_note=None, start_label=None):
    row = dict(id=f'reviewed-event-{game}-{key}-{start}', game=game, name=name,
               kind=kind, start=start, end=end, official_url=url, url=url,
               time_source_url=url, time_zone='JST',
               source_status='日本語公式告知・JST' if game=='arknights'
               else '日本語公式告知・Asiaサーバー時刻をJST換算')
    if start_time: row['start_time'] = start_time
    if end_time: row['end_time'] = end_time
    if start_label: row['start_label'] = start_label
    if end is None:
        row.update(source_status='公式開始日確認済み・終了日未定', end_note=end_note)
    if not valid_event_dates(row): raise ValueError('Invalid reviewed event')
    return row


REVIEWED = (
    reviewed('「気ままな探索」スタンプラリー', 'explore-login', '2026-11-25', '2026-12-23',
             'ログイン', end_time='12:59', start_label='バージョン開始後・時刻未確認'),
    reviewed('キノコ！胞子！きんかく！', 'mushroom-guide', '2026-11-25', '2026-12-23',
             end_time='13:00', start_label='バージョン開始後・時刻未確認'),
    reviewed('理性補給（Asia）', 'supply', '2026-12-09', '2026-12-16',
             start_time='05:00', end_time='05:00'),
    reviewed('理性補給（Asia）', 'supply', '2026-12-31', '2027-01-07',
             start_time='05:00', end_time='05:00'),
    reviewed('記念碑が示すもの・暴虐', 'monument', '2026-12-02', '2026-12-23',
             CHALLENGE, '13:00', '05:00'),
    reviewed('方興！アリーナ！', 'arena', '2026-12-16', None, CHALLENGE, '13:00',
             end_note='バージョンアップメンテナンス前'),
    reviewed('戦争残響・警戒シーズン', 'war-echo', '2026-12-16', None, CHALLENGE, '13:00',
             end_note='バージョンアップメンテナンス前'),
    reviewed('『ラッキーキャロット』のわくわくゲーム', 'carrot', '2026-12-16', None,
             start_time='13:00', end_note='バージョンアップメンテナンス前'),
    reviewed('ただいま着任であります！', 'mimino-reward', '2026-12-16', None,
             start_time='13:00', end_note='バージョンアップメンテナンス前'),
    reviewed('仕分けの達人', 'sorting', '2026-12-23', None, start_time='13:00',
             end_note='バージョンアップメンテナンス前'),
    reviewed('堕落者の黒流樹海・実践者名簿（ビーグル）', 'explorer-beagle',
             '2026-12-23', '2027-02-01', CHALLENGE, '21:30', '03:59', game='arknights', url=ARK),
)

# Exact identities only. Classification is independent from time/source quality.
# #63 can replace name with the JP label before or after this step.
CHALLENGE_NAMES = {
    'genshin': ('Imaginarium Theater: ', 'Spiral Abyss: ', '幻想シアター：', '深境螺旋：'),
    'wuwa': ('Endstate Matrix (Cycle ', '終焉マトリクス・第'),
    'nte': ('極限昇段戦', 'バトル・バンケット・強襲'),
    'arknights': ('危機契約#',),
}


def title_identity(name):
    # The current Endfield import prefixes reviewed names with the official
    # event type and corner quotes. Remove only these exact wrapper forms.
    import re
    name = name.strip()
    match = re.fullmatch(r'(?:上級者|レジャー|配布|案内|期間限定|物語|建設)イベント「(.+)」', name)
    return match.group(1) if match else name


def overlap(a, b):
    # No new row when an existing open-ended row with the same title could be
    # the same event. Different known nonoverlapping cycles remain separate.
    return ((a.get('end') is None or b['start'] <= a['end'])
            and (b.get('end') is None or a['start'] <= b['end']))


def reconcile(rows, candidates=REVIEWED):
    if not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows):
        raise ValueError('Invalid calendar event rows')
    if any(not valid_event_dates(r) for r in rows):
        return rows, [('HOLD_INVALID_ROWS', 'existing rows need normal calendar validation')]
    ids = {r.get('id') for r in rows}
    if None in ids or len(ids) != len(rows): raise ValueError('Duplicate or missing event ID')
    reviewed_ids = {c['id'] for c in candidates}
    result = []
    changes = []
    for row in rows:
        # An independent official importer may later produce the same event.
        # Retire only our own supplemental row when the source, title and
        # start agree exactly and the other row is at least as complete.
        if row['id'] in reviewed_ids and any(
            r['id'] not in reviewed_ids and r['game'] == row['game']
            and title_identity(r['name']) == title_identity(row['name'])
            and r['start'] == row['start']
            and r.get('official_url') == row.get('official_url')
            and (r.get('end') is not None or row.get('end') is None)
            and (not row.get('start_time') or r.get('start_time'))
            and (not row.get('end_time') or r.get('end_time'))
            for r in rows
        ):
            changes.append(('RETIRE_SUPPLEMENT', row['id']))
            continue
        name = row.get('name','')
        game = row.get('game')
        known = any(name.startswith(p) or str(row.get('original_name','')).startswith(p)
                    for p in CHALLENGE_NAMES.get(game,()))
        if known and row.get('kind') in {'イベント','event'}:
            row = {**row,'kind':CHALLENGE}
            changes.append(('CLASSIFY',row['id']))
        result.append(row)
    for c in candidates:
        if not valid_event_dates(c): raise ValueError('Invalid reviewed candidate')
        if c['id'] in ids: continue
        if any(r['game']==c['game'] and title_identity(r['name'])==title_identity(c['name'])
               and overlap(r,c) for r in result):
            changes.append(('HOLD_EXISTING',c['id']))
            continue
        ids.add(c['id'])
        result.append(dict(c))
        changes.append(('ADD',c['id']))
    return result, changes


def coverage(rows, today):
    games = ('genshin','wuwa','hsr','zzz','nte','endfield','arknights','silverpalace')
    out={}
    for game in games:
        upcoming=[r for r in rows if r['game']==game and r.get('end') and
                  r['end']>=today.isoformat()]
        out[game]=dict(dated_events=len(upcoming), challenges=sum(r.get('kind') in
                   ('challenge',CHALLENGE) for r in upcoming),
                   open_ended=sum(r['game']==game and r.get('end') is None for r in rows))
    return out


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--events',type=Path,default=ROOT/'events.json')
    p.add_argument('--apply',action='store_true')
    args=p.parse_args(argv)
    rows=json.loads(args.events.read_text(encoding='utf8'))
    updated,changes=reconcile(rows)
    for change, key in changes: print(change,key)
    print(json.dumps(coverage(updated,dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()),ensure_ascii=False))
    if args.apply and updated!=rows:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=args.events.parent,delete=False) as f:
            temp=Path(f.name)
            try:
                json.dump(updated,f,ensure_ascii=False,indent=2)
                f.write('\n')
                f.close()
                os.replace(temp,args.events)
            finally:
                temp.unlink(missing_ok=True)


if __name__=='__main__':
    main()
