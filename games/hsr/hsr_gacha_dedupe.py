#!/usr/bin/env python3
"""Reconcile specifically identified Wiki HSR warp rows with reviewed sources.

Run AFTER wiki_hsr_gacha.py AND hsr_official_gacha_apply.py.
Preview by default; --apply writes only after strict validation.
"""
import argparse
import json
import os
import tempfile
from pathlib import Path

PATH = Path(__file__).resolve().parents[2] / 'events.json'
OFFICIAL = 'https://www.hoyolab.com/article/46851682'
PAIRS = {
    'パール': ('wiki-hsr-gacha-20d200007ca146c89d09', 'wiki-hsr-gacha-c5eea1d917d6d611e256'),
    '明日に捧げる色': ('wiki-hsr-gacha-36d139ba0992c9be15b8', 'wiki-hsr-gacha-180b4ecf05d9600cc1e9'),
}

# The publisher explicitly says these two v4.7 warps ran continuously and
# gives the last available minute in Japan time. Do not merge phases by name.
V47_OFFICIAL = 'https://prtimes.jp/main/html/rd/p/000000474.000096124.html'
V47_PAIRS = (
    ('wiki-hsr-gacha-f98cf088e91be3bcf98d', 'wiki-hsr-gacha-3c944c12ae6e917e4030',
     '星神アッハ', '星神★アッハ', '新キャラ', '復刻キャラ'),
    ('wiki-hsr-gacha-bc50939068dd9b96e152', 'wiki-hsr-gacha-cff3b35f1538478133f5',
     'はじめの「アッハ」が響く時', 'はじめの『アッハ』が響く時', '武器・装備ガチャ', '武器・装備ガチャ'),
)


def reviewed_v47_changes(by_id):
    """Return replacements and removals without editing the input."""
    replacements, remove = {}, set()
    for first_id, second_id, name, official_name, first_kind, second_kind in V47_PAIRS:
        first, second = by_id.get(first_id), by_id.get(second_id)
        if first is None or second is None:
            # Includes already-corrected output. Never discard a remaining row.
            continue

        def matches(row, start, end, kind, start_time, end_time):
            expected = {
                'game': 'hsr', 'name': name, 'kind': kind, 'start': start, 'end': end,
                'start_time': start_time, 'end_time': end_time,
            }
            return (not row.get('official_url') and not row.get('start_label')
                    and not row.get('end_label')
                    and all(row.get(key) == value for key, value in expected.items()))

        if not (matches(first, '2026-11-11', '2026-12-02', first_kind, None, '12:59')
                and matches(second, '2026-12-02', '2026-12-22', second_kind, '13:00', '15:59')):
            print(f'WARN: v4.7 {name} | unexpected rows; retained unchanged')
            continue

        # Do not create another listing if a new importer already supplied a
        # third overlapping record. A separate rerun outside v4.7 remains valid.
        def overlapping_copy(row):
            if (row.get('game') != 'hsr' or row.get('name') not in {name, official_name}
                    or row.get('kind') not in {first_kind, second_kind, 'gacha', 'ガチャ'}):
                return False
            start, end = row.get('start'), row.get('end') or row.get('start')
            return (not isinstance(start, str) or not isinstance(end, str)
                    or (start <= '2026-12-22' and end >= '2026-11-11'))

        if any(other_id not in {first_id, second_id} and overlapping_copy(row)
               for other_id, row in by_id.items()):
            print(f'WARN: v4.7 {name} | another overlapping listing; retained unchanged')
            continue
        replacements[first_id] = {
            **first, 'name': official_name, 'end': '2026-12-22', 'end_time': '15:59',
            'start_label': 'アップデート後', 'time_zone': 'Asia/Tokyo',
            'official_url': V47_OFFICIAL, 'url': V47_OFFICIAL,
            'source_status': '運営公式告知・日本時間確認済み',
        }
        remove.add(second_id)
        print(f'CONTINUOUS: {official_name} | 2026-11-11 アップデート後 → 2026-12-22 15:59 JST')
    return replacements, remove


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--apply', action='store_true')
    args = p.parse_args()
    rows = json.loads(PATH.read_text(encoding='utf-8'))
    if not isinstance(rows, list):
        raise ValueError('events.json must be a list')
    by_id = {}
    for row in rows:
        if isinstance(row, dict) and row.get('id'):
            if row['id'] in by_id:
                raise RuntimeError('Duplicate ID: ' + row['id'])
            by_id[row['id']] = row
    remove = set()
    for name, (official_id, stale_id) in PAIRS.items():
        first, second = by_id.get(official_id), by_id.get(stale_id)
        if first is None and second is None:
            print(f'SKIP: {name} | neither historical ID exists')
            continue
        if first is not None and second is None:
            expected_first = {'game': 'hsr', 'name': name, 'start': '2026-09-28',
                              'end': '2026-11-10', 'end_time': '16:00',
                              'start_label': 'アップデート後', 'official_url': OFFICIAL}
            bad = {k: (first.get(k), v) for k, v in expected_first.items() if first.get(k) != v}
            if bad:
                raise RuntimeError(f'{name} official mismatch {bad}; refusing to modify')
            print(f'SKIP: {name} | already deduplicated (official ID present)')
            continue
        if first is None and second is not None:
            expected_second = {'game': 'hsr', 'name': name, 'start': '2026-10-21', 'end': '2026-11-11'}
            bad = {k: (second.get(k), v) for k, v in expected_second.items() if second.get(k) != v}
            if bad:
                raise RuntimeError(f'{name}: stale-only row mismatch {bad}; refusing to modify')
            if second.get('official_url'):
                raise RuntimeError(f'{name}: stale-only row has official source; refusing to modify')
            print(f'WARN: {name} | stale-only ID; retained unchanged for manual review')
            continue
        expected_first = {'game': 'hsr', 'name': name, 'start': '2026-09-28',
                          'end': '2026-11-10', 'end_time': '16:00',
                          'start_label': 'アップデート後', 'official_url': OFFICIAL}
        expected_second = {'game': 'hsr', 'name': name, 'start': '2026-10-21',
                           'end': '2026-11-11'}
        for label, row, expected in [('official', first, expected_first), ('stale', second, expected_second)]:
            bad = {k: (row.get(k), v) for k, v in expected.items() if row.get(k) != v}
            if bad:
                raise RuntimeError(f'{name} {label} mismatch {bad}; refusing to modify')
        if second.get('official_url'):
            raise RuntimeError(f'{name}: second row has an official source; refusing to modify')
        remove.add(stale_id)
        print(f'OVERLAP: {name} | keep {official_id} | remove {stale_id}')
    replacements, v47_remove = reviewed_v47_changes(by_id)
    remove.update(v47_remove)
    print(f'Mode: {"APPLY" if args.apply else "PREVIEW"}; candidates={len(remove)}')
    if not args.apply:
        print('events.json unchanged')
        return
    if not remove:
        print('No duplicates removed; events.json unchanged')
        return
    updated = [
        replacements.get(r.get('id'), r) if isinstance(r, dict) else r
        for r in rows if not (isinstance(r, dict) and r.get('id') in remove)
    ]
    fd, tmp = tempfile.mkstemp(prefix='.events-', suffix='.json', dir=PATH.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(updated, f, ensure_ascii=False, indent=2)
            f.write('\n')
        os.replace(tmp, PATH)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print(f'Removed {len(remove)} duplicate Wiki rows; retained {len(updated)} events')

if __name__ == '__main__':
    main()
