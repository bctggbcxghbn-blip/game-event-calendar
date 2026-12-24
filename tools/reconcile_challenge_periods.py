"""Reconcile reviewed HSR/WuWa challenge periods without altering unknown deadlines.

Preview is the default. Only the scheduled update workflow uses --apply.
See reviews/challenge-periods-20261218.md and
reviews/hsr-challenge-periods-20261225.md for publisher evidence and exclusions.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

EVENTS = Path(__file__).resolve().parents[1] / 'events.json'
HSR_NOTICE = 'https://www.hoyolab.com/article/47394097?lang=ja-jp'
HSR_NOTICE_48 = 'https://www.hoyolab.com/article/47911800?lang=ja-jp'
WUWA_NOTICE = 'https://wutheringwaves.kurogames.com/jp/main/news/detail/5785'
WUWA_WIKI = 'https://wikiwiki.jp/w-w/%E7%B5%82%E7%84%89%E3%83%9E%E3%83%88%E3%83%AA%E3%82%AF%E3%82%B9'
WUWA_ID = 'wuwa-challenge-2bff425e9c6818'
HSR_PERIODS = (
    ('末日の幻影', "Apocalyptic Shadow: Navigator's Netherveil",
     '2026-11-16', '2026-12-28'),
    ('虚構叙事', 'Pure Fiction: Fiction Made Truth', '2026-11-30', '2027-01-11'),
    ('混沌の記憶', 'Memory of Chaos: Echo of Darkness', '2026-12-14', '2027-01-25'),
)

HSR_PERIODS_48 = (
    ('末日の幻影・兵鋒仙客', 'Apocalyptic Shadow: Militant Celestial',
     '2026-12-28', '2027-02-08'),
    ('虚構叙事・筆先より出ずる景色', 'Pure Fiction: Painted Mortal Realm',
     '2027-01-11', '2027-02-22'),
    ('混沌の記憶・往生蓮華', 'Memory of Chaos: Lotus of Afterlife',
     '2027-01-25', '2027-03-08'),
)
# The publisher confirms the mode and theme but not this individual cycle's
# dates or clocks. Keep the existing external API dates visibly unverified.
HSR_ANOMALY_48 = ('異相の仲裁・喜笑と悲泣', 'Anomaly Arbitration: Glee and Gloom',
                  '2026-12-23', '2027-02-01')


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
    for periods, notice in ((HSR_PERIODS, HSR_NOTICE), (HSR_PERIODS_48, HSR_NOTICE_48)):
        for name, original, start, end in periods:
            candidates = hsr_matches(rows, name, original, start, end)
            if len(candidates) != 1:
                log.append(f'SKIP: {name} | ambiguous existing rows')
                continue
            index, row = candidates[0]
            if not compatible_hsr_source(row, notice, activity_id(original, start), original) or (
                    row.get('time_zone') not in (None, 'Asia/Tokyo')
                    or row.get('start_time') not in (None, '05:00')
                    or row.get('end_time') not in (None, '04:59')):
                log.append(f'SKIP: {name} | existing source/time conflict')
                continue
            updated = {**row, **hsr_times(notice), 'name': name, 'kind': 'チャレンジ',
                       'original_name': original}
            if updated != row:
                result[index] = updated
                log.append(f'UPDATE: {name} | {start} 05:00 → {end} 04:59 JST')

    name, original, start, end = HSR_ANOMALY_48
    candidates = hsr_matches(rows, name, original, start, end)
    if len(candidates) == 1:
        index, row = candidates[0]
        # The Ver.4.8 article identifies this cycle, but provides only a
        # version-relative launch and no end date. Do not attach that notice
        # as a time source or replace the external-API review badge.
        if (compatible_hsr_source(row, HSR_NOTICE_48, activity_id(original, start), original)
                and row.get('source_status') in (None, '外部API・要確認')
                and not any(row.get(k) for k in ('official_url', 'url', 'time_source_url',
                                                'time_zone', 'start_time', 'end_time'))):
            updated = {**row, 'name': name, 'original_name': original, 'kind': 'チャレンジ',
                       'name_source_url': HSR_NOTICE_48, 'source_status': '外部API・要確認'}
            if updated != row:
                result[index] = updated
                log.append(f'UPDATE: {name} | classification/name only (dates unverified)')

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


def hsr_matches(rows, name, original, start, end):
    # The same stable importer ID may be left with the original English name,
    # or translated to the reviewed theme title or older generic mode name.
    mode = name.split('・', 1)[0]
    return [(index, row) for index, row in enumerate(rows)
            if (row.get('game'), row.get('start'), row.get('end')) == ('hsr', start, end)
            and (row.get('original_name') == original or row.get('name') in (original, name)
                 or challenge(row, 'hsr', mode))]


def compatible_hsr_source(row, notice, event_id, original):
    return (row.get('id') == event_id
            and row.get('original_name') in (None, original)
            and row.get('kind') in ('イベント', 'event', 'チャレンジ', 'challenge')
            and not any(row.get(k) for k in ('start_label', 'end_label'))
            and all(row.get(k) in (None, notice) for k in ('official_url', 'url', 'time_source_url',
                                                         'name_source_url'))
            and not has_alternate_clock(row))


def has_alternate_clock(row):
    return any(row.get(field) for field in (
        'startTime', 'endTime', 'start_datetime', 'end_datetime', 'startDateTime', 'endDateTime',
        'start_time_zone', 'end_time_zone', 'start_timezone', 'end_timezone', 'timezone',
        'start_note', 'end_note',
    ))


def hsr_times(notice=HSR_NOTICE):
    return {'start_time': '05:00', 'end_time': '04:59', 'time_zone': 'Asia/Tokyo',
            'official_url': notice, 'url': notice, 'time_source_url': notice,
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
