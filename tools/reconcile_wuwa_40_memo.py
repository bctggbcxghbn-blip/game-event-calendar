"""Reconcile exact reviewed WuWa 4.0 memo dates. Preview by default.

The event memo is date-only; two exact publisher posts supply banner cutoffs.
See reviews/wuwa-40-memo-dates-20261225.md for the review and exclusions.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import tempfile

from event_dates import valid_event_dates

EVENTS = Path(__file__).resolve().parents[1] / 'events.json'
MEMO = 'https://wutheringwaves.kurogames.com/jp/main/news/detail/6028'
MEMO_IMAGE = 'https://hw-media-cdn-mingchao.kurogame.com/object/1797609600000/2nyrlfmz53qxl8t6ue-1797670704591.jpg'
MEMO_SHA256 = 'eb06e7a7a57fa8a3fc3b81f2dcf393fdc9bb302ec2a29ebf4cf683f18fce895f'
CONTENT = 'https://wutheringwaves.kurogames.com/jp/main/news/detail/6064'
WIKI = 'https://wikiwiki.jp/w-w/Ver4.0'
MATRIX_ID = 'activity-f6c9f0ee84b52f14f1c0'
MATRIX_API = 'Endstate Matrix (Cycle 3)'
MATRIX_OLD = '終焉マトリクス・第3シーズン'
MATRIX_PHASE = '終焉マトリクス「心に光を、悪夢に終焉を」'
MATRIX_START, MATRIX_END = '2026-12-29', '2027-02-02'
BANNER_START, BANNER_END = '2026-12-22', '2027-01-14'
BANNERS = (
    ('wuwa-wiki-gacha-b32d4348673f3179', 'アンナ', 'character', '共鳴者集音（イベント）'),
    ('wuwa-wiki-gacha-d8aa1bbff90a56a4', 'ナイトメア・デザイアー', 'weapon', '武器集音（イベント）'),
)
# Exact individual Japanese official X posts, reviewed via X's own oEmbed
# API (not a third-party mirror). The date memo remains the source for the
# calendar start date; the posts say only "after the update", not a clock.
BANNER_TIME_URLS = {
    'アンナ': 'https://x.com/WW_JP_Official/status/2134846324835066085',
    'ナイトメア・デザイアー': 'https://x.com/WW_JP_Official/status/2134847576595959854',
}
BANNER_END_CLOCK = '10:59'
BANNER_STATUS = '公式日本語告知・開始時刻未確定'
STATUS = '公式日本語告知・日付のみ（時刻未確認）'
WIKI_STATUS = '日本語Wiki・日付のみ・要確認'

# Hold competing source or clock evidence rather than degrading a later
# detailed official notice to our earlier image-only transcription.
CLOCK_FIELDS = (
    'start_time', 'end_time', 'startTime', 'endTime', 'start_datetime',
    'end_datetime', 'startDateTime', 'endDateTime', 'start_time_zone',
    'end_time_zone', 'start_timezone', 'end_timezone', 'timezone',
    'start_label', 'end_label', 'start_note', 'end_note', 'time_source_url',
)


def has_other_evidence(row):
    return (any(row.get(field) is not None for field in CLOCK_FIELDS)
            or row.get('official_url') is not None or row.get('url') is not None
            or row.get('time_zone') not in (None, 'unverified_date_only')
            or bool(row.get('start_confirmation_pending')))


def overlapping(row, start, end):
    return row['start'] <= end and row['end'] is not None and row['end'] >= start


def promote(row, *, name, kind, end, name_source):
    result = dict(row, name=name, kind=kind, end=end,
                  source_status=STATUS, official_url=MEMO, url=MEMO,
                  name_source_url=name_source, date_source_url=MEMO_IMAGE,
                  date_source_sha256=MEMO_SHA256, time_zone='unverified_date_only')
    # The old feed alias is mapped by labels_ja.json to the whole season, not
    # the dated phase. Preserve it as provenance rather than a translation
    # lookup key, otherwise the frontend would restore the misleading title.
    if 'original_name' in result:
        result['reference_original_name'] = result.pop('original_name')
    return result


def reconcile(rows):
    """Only correct exact reviewed records; never add, delete or guess times."""
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('Expected a list of calendar events')
    ids = [row.get('id') for row in rows]
    if None in ids or len(ids) != len(set(ids)):
        raise ValueError('Duplicate or missing event ID')
    if any(not valid_event_dates(row) for row in rows):
        raise ValueError('Invalid calendar event dates')

    result, log = list(rows), []

    matrix_names = {MATRIX_API, MATRIX_OLD, MATRIX_PHASE}
    matrix_matches = [i for i, row in enumerate(rows)
                      if row.get('game') == 'wuwa'
                      and row.get('kind') in {'チャレンジ', 'challenge', 'イベント', 'event'}
                      and (row.get('id') == MATRIX_ID or row.get('name') in matrix_names
                           or row.get('original_name') == MATRIX_API
                           or str(row.get('name', '')).startswith('終焉マトリクス'))
                      and overlapping(row, MATRIX_START, MATRIX_END)]
    if len(matrix_matches) == 1:
        i = matrix_matches[0]
        row = rows[i]
        if (row.get('id') == MATRIX_ID
                and row.get('name') in {MATRIX_OLD, MATRIX_API}
                and row.get('original_name') in (None, MATRIX_API)
                and row.get('source_status') == '外部API・要確認'
                and row['start'] == MATRIX_START
                and row['end'] in ('2027-02-01', MATRIX_END)
                and row.get('source_url') is None
                and not has_other_evidence(row)):
            result[i] = promote(row, name=MATRIX_PHASE, kind='チャレンジ',
                                end=MATRIX_END, name_source=MEMO)
            result[i]['reference_original_name'] = MATRIX_API
            log.append(f'UPDATE: {MATRIX_PHASE} | {MATRIX_START} → {MATRIX_END} (date only)')

    for event_id, name, banner_type, kind in BANNERS:
        matches = [i for i, row in enumerate(rows)
                   if row.get('game') == 'wuwa'
                   and (row.get('id') == event_id or row.get('name') == name)
                   and overlapping(row, BANNER_START, BANNER_END)
                   and row.get('kind') in ('gacha', 'banner', 'wish', '共鳴者集音（イベント）',
                                          '武器集音（イベント）', 'ガチャ（新規・復刻未確認）',
                                          '新キャラガチャ', '復刻キャラガチャ', '武器・装備ガチャ',
                                          '新キャラ', '復刻キャラ', '新武器・装備', '復刻武器・装備')]
        if len(matches) != 1:
            continue
        i = matches[0]
        row = rows[i]
        if (row.get('id') != event_id
                or row.get('name') != name or row.get('gacha_type') != banner_type
                or row.get('phase') != '4.0前'
                or row.get('original_name') is not None
                or (row['start'], row['end']) != (BANNER_START, BANNER_END)
                or row.get('source_url') != WIKI):
            continue
        if (row.get('kind') == 'gacha' and row.get('source_status') == WIKI_STATUS
                and not has_other_evidence(row)):
            reviewed = promote(row, name=name, kind=kind, end=BANNER_END, name_source=CONTENT)
        elif (row.get('kind') == kind and row.get('source_status') == STATUS
                and row.get('official_url') == MEMO and row.get('url') == MEMO
                and row.get('name_source_url') == CONTENT
                and row.get('date_source_url') == MEMO_IMAGE
                and row.get('date_source_sha256') == MEMO_SHA256
                and row.get('time_zone') == 'unverified_date_only'
                and not any(row.get(field) is not None for field in CLOCK_FIELDS)
                and not row.get('start_confirmation_pending')):
            reviewed = row
        else:
            # Hold unrelated, competing, or newer clock evidence exactly.
            continue
        result[i] = dict(reviewed, source_status=BANNER_STATUS,
                         end_time=BANNER_END_CLOCK, time_zone='JST',
                         time_source_url=BANNER_TIME_URLS[name])
        log.append(f'UPDATE: {name} | {BANNER_START} → {BANNER_END} {BANNER_END_CLOCK} JST')

    return result, log


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--events', type=Path, default=EVENTS)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args(argv)
    rows = json.loads(args.events.read_text(encoding='utf8'))
    updated, log = reconcile(rows)
    for line in log:
        print(line)
    print(f'WuWa 4.0 reviewed memo: mode={"apply" if args.apply else "preview"}; changes={len(log)}')
    if args.apply and rows != updated:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf8', dir=args.events.parent,
                                         delete=False) as f:
            temp = Path(f.name)
            try:
                json.dump(updated, f, ensure_ascii=False, indent=2)
                f.write('\n')
                f.close()
                os.replace(temp, args.events)
            finally:
                temp.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
