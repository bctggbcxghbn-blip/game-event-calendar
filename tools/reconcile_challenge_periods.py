"""Reconcile reviewed HSR/WuWa challenge periods without altering unknown deadlines.

Preview is the default. Only the scheduled update workflow uses --apply.
See reviews/challenge-periods-20261218.md for publisher evidence and exclusions.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

EVENTS = Path(__file__).resolve().parents[1] / 'events.json'
HSR_NOTICE = 'https://www.hoyolab.com/article/47394097?lang=ja-jp'
WUWA_NOTICE = 'https://wutheringwaves.kurogames.com/jp/main/news/detail/5785'
WUWA_WIKI = 'https://wikiwiki.jp/w-w/%E7%B5%82%E7%84%89%E3%83%9E%E3%83%88%E3%83%AA%E3%82%AF%E3%82%B9'
WUWA_ID = 'wuwa-challenge-2bff425e9c6818'
HSR_PERIODS = (
    ('末日の幻影', "Apocalyptic Shadow: Navigator's Netherveil",
     '2026-11-16', '2026-12-28'),
    ('虚構叙事', 'Pure Fiction: Fiction Made Truth', '2026-11-30', '2027-01-11'),
    ('混沌の記憶', 'Memory of Chaos: Echo of Darkness', '2026-12-14', '2027-01-25'),
)


def activity_id(title, start):
    """Use the external importer's ID for the same period to avoid a future copy."""
    key = f'hsr|{title}|{start}'.encode('utf-8')
    return 'activity-' + hashlib.sha256(key).hexdigest()[:20]


def challenge(row, game, name):
    return (row.get('game') == game and row.get('name') == name
            and row.get('kind') in {'チャレンジ', 'challenge'})


def reconcile(rows):
    """Return a new list and a log; keep unknown, conflicting and unrelated rows."""
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError('Expected a list of events')
    ids = [row['id'] for row in rows if row.get('id')]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate event ID; refusing to reconcile')
    result = list(rows)
    log = []
    for name, original, start, end in HSR_PERIODS:
        event_id = activity_id(original, start)
        # Match the exact publisher cycle. An API row may still have its English
        # name and generic kind when no translation rule exists.
        exact = [(index, row) for index, row in enumerate(rows)
                 if (row.get('game'), row.get('start'), row.get('end')) == ('hsr', start, end)
                 and (row.get('original_name') == original or row.get('name') == original
                      or challenge(row, 'hsr', name))]
        if len(exact) != 1:
            log.append(f'SKIP: {name} | ambiguous existing rows')
            continue
        index, row = exact[0]
        if (row.get('id') != event_id
                or row.get('start_label') or row.get('end_label')
                or row.get('official_url') not in (None, HSR_NOTICE)
                or row.get('time_source_url') not in (None, HSR_NOTICE)
                or row.get('time_zone') not in (None, 'Asia/Tokyo')
                or row.get('start_time') not in (None, '05:00')
                or row.get('end_time') not in (None, '04:59')
                or has_alternate_clock(row)):
            log.append(f'SKIP: {name} | existing source/time conflict')
            continue
        updated = {**row, **hsr_times(), 'name': name, 'kind': 'チャレンジ',
                   'original_name': original}
        if updated != row:
            result[index] = updated
            log.append(f'UPDATE: {name} | {start} 05:00 → {end} 04:59 JST')

    matrix = [(index, row) for index, row in enumerate(rows)
              if challenge(row, 'wuwa', '終焉マトリクス')
              and (row.get('start'), row.get('end')) == ('2026-11-19', '2026-12-22')]
    # Only the end of this cycle was corroborated. Do not manufacture its
    # official start or assert a separate reward-claim deadline.
    if len(matrix) == 1:
        index, row = matrix[0]
        if (row.get('id') == WUWA_ID
                and row.get('official_url') == WUWA_WIKI
                and row.get('time_zone') == 'unverified (wiki)'
                and not any(row.get(key) for key in ('start_time', 'end_time', 'start_label',
                                                     'end_label', 'time_source_url'))
                and not has_alternate_clock(row)):
            result[index] = {
                **row, 'start_label': '開始日はWiki掲載・時刻未確認', 'end_time': '04:59',
                'time_zone': 'Asia/Tokyo', 'time_source_url': WUWA_NOTICE,
                'official_url': WUWA_NOTICE, 'url': WUWA_NOTICE,
                'source_status': '終了は鳴潮公式告知（JST換算）・開始日はWiki掲載（時刻未確認）',
            }
            log.append('UPDATE: 終焉マトリクス | 2026-12-22 04:59 JST (end only)')
    return result, log


def has_alternate_clock(row):
    return any(row.get(field) for field in (
        'startTime', 'endTime', 'start_datetime', 'end_datetime', 'startDateTime', 'endDateTime',
        'start_time_zone', 'end_time_zone', 'start_timezone', 'end_timezone', 'timezone',
        'start_note', 'end_note',
    ))


def hsr_times():
    return {'start_time': '05:00', 'end_time': '04:59', 'time_zone': 'Asia/Tokyo',
            'official_url': HSR_NOTICE, 'url': HSR_NOTICE, 'time_source_url': HSR_NOTICE,
            'source_status': 'HoYoLAB公式認証投稿・Asiaサーバー時刻をJST換算'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--events', type=Path, default=EVENTS)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args(argv)
    rows = json.loads(args.events.read_text(encoding='utf-8'))
    update, log = reconcile(rows)
    for line in log:
        print(line)
    print(f'Challenge periods: mode={"apply" if args.apply else "preview"}; changes='
          f'{sum(line.startswith("UPDATE:") for line in log)}')
    if not args.apply or update == rows:
        return
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', delete=False,
                                     dir=args.events.parent) as out:
        temp = Path(out.name)
        try:
            json.dump(update, out, ensure_ascii=False, indent=2)
            out.write('\n')
            out.close()
            os.replace(temp, args.events)
        finally:
            temp.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
