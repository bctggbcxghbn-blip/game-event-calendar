"""Preview the reviewed Japanese v4.8 announcement without writing calendar data."""
import argparse
import datetime as dt
import json
from pathlib import Path
import re

VERSION = '4.8'
RELEASE_DAY = dt.date(2026, 12, 23)
SOURCE = 'https://prtimes.jp/main/html/rd/p/000000481.000096124.html'
JST = dt.timezone(dt.timedelta(hours=9))
EVENTS = Path(__file__).resolve().parents[1] / 'events.json'
MAINTENANCE_URL = re.compile(r'https://www\.hoyolab\.com/article/([1-9][0-9]+)(?:\?lang=ja-jp)?')
CLOCK = re.compile(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]')
PHASES = (
    ('after_update', 'アプデ後', (
        ('ellen', 'エレン', '雨の日はシフトに入れないで'),
        ('astra', 'アストラ・ヤオ', '彼女のように耀いて'),
    )),
    ('first_half', '前半', (('robin', 'ロビン・夏空の歌', '立ち上がり高らかな歌を'),)),
    ('second_half', '後半', (('aventurine', 'アベンチュリン・波と戯れる夏', '波しぶきが躍る夏へ'),)),
)


def maintenance_estimate(events):
    """Use a single consistent official maintenance notice for the same JP version/day."""
    matching = [event for event in events
                if event.get('game') == 'hsr' and event.get('kind') == 'メンテナンス'
                and event.get('name') == f'Ver.{VERSION} アップデートメンテナンス（終了予定）']
    if not matching:
        return None
    times = {}
    for event in matching:
        url = event.get('official_url')
        match = MAINTENANCE_URL.fullmatch(url) if isinstance(url, str) else None
        if (not match or event.get('id') != f'hsr-maintenance-official-{match[1]}'
                or event.get('time_zone') != 'Asia/Tokyo'
                or event.get('start') != RELEASE_DAY.isoformat()
                or event.get('end') != RELEASE_DAY.isoformat()):
            return None
        start, end = event.get('start_time'), event.get('end_time')
        if not all(isinstance(value, str) and CLOCK.fullmatch(value) for value in (start, end)):
            return None
        starts_at = dt.datetime.combine(RELEASE_DAY, dt.time.fromisoformat(start), JST)
        ends_at = dt.datetime.combine(RELEASE_DAY, dt.time.fromisoformat(end), JST)
        if not dt.timedelta(0) < ends_at - starts_at <= dt.timedelta(hours=24):
            return None
        times.setdefault((starts_at, ends_at), url)
    if len(times) != 1:
        return None
    (_, ends_at), source_url = next(iter(times.items()))
    return ends_at, source_url


def preview(events, now):
    if not isinstance(events, list) or any(not isinstance(row, dict) for row in events):
        raise ValueError('events.json must contain a list of event objects')
    if now.utcoffset() is None:
        raise ValueError('now must include its timezone')
    estimate = maintenance_estimate(events)
    rows = []
    for phase, label, pairs in PHASES:
        for key, character, light_cone in pairs:
            anchor = phase == 'after_update'
            ended_estimate = anchor and estimate is not None and estimate[0] <= now
            date_passed = anchor and now.astimezone(JST).date() > RELEASE_DAY
            state = '開催確認待ち' if ended_estimate or date_passed else '開催予定'
            forecast = estimate if anchor and state == '開催予定' else None
            timing = ('開始確認待ち' if state == '開催確認待ち' else
                      f'{forecast[0]:%H:%M}ごろ（予測・日本時間）' if forecast else '時刻未定')
            when = f'12/23 {label}・{timing}' if anchor else f'{label}・開始日時未定'
            for category, name in (('character', character), ('light_cone', light_cone)):
                rows.append(dict(
                    preview_id=f'hsr-4.8-{key}-{category}', name=name, category=category,
                    pickup='new' if anchor else 'rerun', phase=phase, state=state,
                    announced_start_date=RELEASE_DAY.isoformat() if anchor else None,
                    official_start_at=None, official_end_at=None,
                    predicted_start_at=forecast[0].isoformat() if forecast else None,
                    prediction_source=forecast[1] if forecast else None,
                    display=f'{state}｜{when}', official_url=SOURCE,
                ))
    return dict(game='hsr', version=VERSION, region='JP', checked_at=now.isoformat(),
                mode='preview', read_only=True, changed=False, release_announced_date=RELEASE_DAY.isoformat(),
                warps=rows, official_url=SOURCE)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true', required=True, help='print JSON without any writes')
    parser.add_argument('--events', default=EVENTS, type=Path, help='read maintenance records from this file')
    args = parser.parse_args(argv)
    try:
        result = preview(json.loads(args.events.read_text(encoding='utf-8')), dt.datetime.now(JST))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
