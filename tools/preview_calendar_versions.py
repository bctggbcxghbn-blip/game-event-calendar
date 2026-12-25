"""Compare saved JP versions with discovered candidates; print a read-only JSON or HTML preview."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from tools import discover_genshin_version, discover_nte_version, discover_wuwa_version, discover_hsr_version
from tools import discover_zzz_version, update_versions, discover_publisher_launch, discover_wuwa_launch

JST = dt.timezone(dt.timedelta(hours=9))
GAMES = ('genshin', 'wuwa', 'hsr', 'zzz', 'nte')
VERSION = re.compile(r'[0-9]{1,3}(?:\.[0-9]{1,3}){1,3}')
SOURCES = {
    'genshin': {'genshin.hoyoverse.com': r'/ja/news/detail/[0-9]+'},
    'wuwa': {'wutheringwaves.kurogames.com': r'/jp/main/news/detail/[0-9]+'},
    'hsr': {'hsr.hoyoverse.com': r'/ja-jp/(?:news/[0-9]+)?',
            'www.hoyolab.com': r'/article/[0-9]+'},
    'zzz': {'store.steampowered.com': r'/news/app/4162040/view/[0-9]+',
            'zenless.hoyoverse.com': r'/ja-jp/news/[0-9]+'},
    'nte': {'nte.perfectworld.com': r'/jp/article/news/(?:gamenews|gamebroad)/[0-9]{8}/[0-9]+\.html'},
}


# Separately reviewed publisher announcement; no time was specified.
# This is only a short-lived preview fallback, never version activation evidence.
HSR_48_URL = 'https://prtimes.jp/main/html/rd/p/000000481.000096124.html'
HSR_48_DAY = dt.date(2026, 12, 23)
GAME_NAMES = dict(genshin='原神', wuwa='鳴潮', hsr='スタレ', zzz='ゼンゼロ', nte='NTE')


def exact_jst(value):
    if not isinstance(value, str) or 'T' not in value:
        return None
    try:
        stamp = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
        return stamp.astimezone(JST) if stamp.utcoffset() is not None else None
    except (ValueError, OverflowError):
        return None


def calendar_date(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        return None


def next_display(game, saved, result, now):
    date_now = now.astimezone(JST).date()
    upcoming = result.get('next')
    current = result.get('candidate') if result.get('status') in ('current', 'current_estimate') else None
    present = max(filter(None, (key(saved.get('version')),
                                key(current.get('version')) if isinstance(current, dict) else None)),
                  default=None)
    if upcoming is None and game == 'hsr' and date_now <= HSR_48_DAY:
        upcoming = dict(version='4.8', region='JP', official_url=HSR_48_URL,
                        announced_release_date=HSR_48_DAY.isoformat())
    if not isinstance(upcoming, dict) or upcoming.get('region') != 'JP':
        return None
    version = key(upcoming.get('version'))
    if not version or (present is not None and version <= present):
        return None
    source = official_source(game, upcoming)
    if (game == 'hsr' and upcoming.get('version') == '4.8'
            and upcoming.get('official_url') == HSR_48_URL):
        source = HSR_48_URL
    if not source:
        return None

    day = (calendar_date(upcoming.get('announced_release_date'))
           or calendar_date(upcoming.get('release_date'))
           or calendar_date(upcoming.get('effective_from')))
    official = (exact_jst(upcoming.get('effective_from'))
                if upcoming.get('evidence_kind') == 'explicit_official_effective_date' else None)
    start = exact_jst(upcoming.get('scheduled_maintenance_start'))
    end = exact_jst(upcoming.get('scheduled_maintenance_end'))
    estimate = (end if start and end and dt.timedelta(0) < end - start <= dt.timedelta(days=1)
                and (day is None or day == end.date()) else None)
    if official and day is not None and official.date() != day:
        # Do not display a time that conflicts with the announced date.
        official, estimate = None, None
    stamp = official or estimate
    day = stamp.date() if stamp else day
    state = '開催確認待ち' if (stamp and stamp <= now) or (day and day < date_now) else '開催予定'
    when = day.strftime('%m/%d').lstrip('0').replace('/0', '/') if day else ''
    if state == '開催確認待ち':
        timing = ''
    elif official:
        timing = f'{official:%H:%M}（公式予定・日本時間）'
    elif estimate:
        timing = f'{estimate:%H:%M}ごろ（予測・日本時間）'
    else:
        timing = '時刻未定'
    label = state + ('｜' + ' '.join(filter(None, (when, timing))) if when or timing else '')
    return dict(version=upcoming['version'], source_url=source, display=label,
                time_kind='official_schedule' if official else 'estimate' if estimate else 'unknown',
                scheduled_start=official.isoformat() if official else None,
                predicted_start=(estimate.isoformat() if estimate and not official else None))


def html_preview(report):
    items = []
    for game, row in report['games'].items():
        upcoming = row['next_announcement']
        if upcoming is None:
            continue
        game_name = escape(GAME_NAMES[game])
        official = escape(upcoming['source_url'], quote=True)
        items.append(f'<section><h2>{game_name} Ver.{escape(upcoming["version"])}</h2>'
                     f'<p>{escape(upcoming["display"])}</p><a href="{official}">公式告知</a></section>')
    return ('<!doctype html><html lang="ja"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>次回版の開催予定プレビュー</title>'
            '<style>body{font:16px system-ui,sans-serif;max-width:640px;margin:2rem auto;padding:0 1rem;'
            'color:#e8eef8;background:#141f30}section{padding:1rem 1.25rem;margin:.9rem 0;'
            'border:1px solid #37516f;border-radius:12px;background:#1e2d43}h2,p{margin:.3em 0}'
            'a{color:#a5d6ff}small{color:#c8d6e5}</style>'
            '<h1>次回版の開催予定</h1><small>検証用。予測はメンテ終了の予定をもとにした目安です。</small>'
            + (''.join(items) or '<p>表示できる次回版の予定はありません。</p>') + '</html>')



def key(version):
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        return None
    parts = tuple(int(part) for part in version.split('.'))
    return parts + (0,) * (4 - len(parts))


def official_source(game, row):
    url = row.get('official_url') or row.get('source_url')
    if not isinstance(url, str):
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    paths = SOURCES[game].get(parsed.netloc)
    if parsed.scheme == 'https' and paths and re.fullmatch(paths, parsed.path):
        return url
    return None


def instant(value):
    if not isinstance(value, str):
        raise ValueError('expected ISO date')
    parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    # Bare dates are used by the existing calendar and are not exact launch instants.
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)


def saved_label(record, now):
    version = record.get('version')
    try:
        if (key(version) is not None and record.get('status') == 'official'
                and record.get('version_kind') == 'numeric' and record.get('region') == 'JP'
                and urlsplit(record['official_url']).scheme == 'https'
                and instant(record['checked_at']) <= now
                and instant(record['effective_from']) <= now
                and (record.get('expires_at') is None or now < instant(record['expires_at']))):
            return f'Ver.{version}'
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        pass
    return 'Ver.未確認'


def summarize(game, saved, result, now):
    baseline_label = saved_label(saved, now)
    baseline = saved.get('version')
    row = dict(stored_version=baseline, current_display=baseline_label,
               display_if_applied=baseline_label, candidate=None,
               next_announcement=None, decision='keep', reason='unverified')
    if (not isinstance(result, dict) or result.get('game') != game
            or result.get('read_only') is not True or result.get('changed') is not False):
        return row
    if game == 'wuwa' and isinstance(result.get('publisher_launch_diagnostics'), list):
        row['publisher_launch_diagnostics'] = result['publisher_launch_diagnostics']
    state = result.get('status')
    if result.get('errors'):
        row['reason'] = 'source_error_or_conflict'
        return row
    row['next_announcement'] = next_display(game, saved, result, now)
    if state not in ('current', 'current_estimate'):
        row['reason'] = {
            'preview': 'announcement_only', 'scheduled': 'announcement_only',
            'maintenance': 'maintenance', 'undetermined': 'unverified',
        }.get(state, 'unverified') if isinstance(state, str) else 'unverified'
        return row
    candidate = result.get('candidate')
    if (not isinstance(candidate, dict) or candidate.get('region') != 'JP'
            or candidate.get('game', game) != game or key(candidate.get('version')) is None
            or candidate.get('status') not in (None, 'official', 'current_estimate', 'released_candidate')):
        row['reason'] = 'invalid_candidate'
        return row
    source = official_source(game, candidate)
    if not source:
        row['reason'] = 'invalid_candidate_source'
        return row
    version = candidate['version']
    effective = candidate.get('effective_from') or candidate.get('playable_from')
    expires = candidate.get('expires_at')
    try:
        if effective is not None and instant(effective) > now:
            row['reason'] = 'not_yet_effective'
            return row
        if expires is not None and instant(expires) <= now:
            row['reason'] = 'expired'
            return row
    except (ValueError, OverflowError):
        row['reason'] = 'invalid_candidate_dates'
        return row
    if game == 'hsr' and state == 'current':
        # The HSR adapter chooses one row; don't trust a tied dated alternative.
        hsr_candidates = result.get('candidates', [])
        if not isinstance(hsr_candidates, list):
            row['reason'] = 'invalid_candidate'
            return row
        if any(isinstance(other, dict) and other.get('version') != version
               and update_versions.parse_date(other.get('effective_from')) is not None
               and update_versions.parse_date(other.get('effective_from'))
               == update_versions.parse_date(effective) for other in hsr_candidates):
            row['reason'] = 'source_error_or_conflict'
            return row
    row['candidate'] = dict(version=version, source_url=source, effective_from=effective,
                            confidence='estimated' if state == 'current_estimate' else 'reported')
    if baseline is not None and key(baseline) is None:
        row['reason'] = 'unrecognized_saved_version'
    elif baseline is not None and key(version) < key(baseline):
        row['reason'] = 'older_candidate'
    elif baseline is not None and key(version) == key(baseline):
        row['reason'] = 'same_version'
    else:
        row['candidate_display'] = f'Ver.{version}'
        # The generic legacy parser may capture a publication date. A date
        # alone is not proof of an effective date. Current adapters can show
        # such candidates for review, but cannot mark them ready to apply.
        if (state == 'current' and effective is not None
                and candidate.get('evidence_kind') == 'explicit_official_effective_date'):
            row.update(decision='preview_change', reason='effective_date_reported',
                       display_if_applied=f'Ver.{version}')
        else:
            row['reason'] = 'current_unconfirmed'
    return row


def build_preview(saved, outcomes, now):
    if (not isinstance(saved, dict) or any(not isinstance(saved.get(game), dict) for game in GAMES)):
        raise ValueError('saved JP version data missing or malformed')
    return dict(mode='preview', checked_at=now.isoformat(), read_only=True, changed=False,
                games={game: summarize(game, saved[game], outcomes.get(game), now) for game in GAMES})


def discover_all(now):
    today = now.astimezone(JST).date()
    handlers = {
        'genshin': lambda: discover_genshin_version.discover(today, now.isoformat()),
        'wuwa': lambda: discover_wuwa_version.discover(now),
        'hsr': lambda: discover_hsr_version.discover(now),
        'zzz': lambda: discover_zzz_version.discover(now),
        'nte': lambda: discover_nte_version.discover(now=now),
    }

    def run(game):
        try:
            outcome = handlers[game]()
            if game in discover_publisher_launch.PUBLISHERS:
                outcome = discover_publisher_launch.corroborate(game, outcome, now)
            elif game == 'wuwa':
                outcome = discover_wuwa_launch.corroborate(outcome, now)
            return game, outcome
        except (TimeoutError, OSError, ValueError, TypeError, KeyError, AttributeError):
            return game, dict(game=game, read_only=True, changed=False, errors=['source_unavailable'])

    with ThreadPoolExecutor(max_workers=len(GAMES)) as pool:
        return dict(pool.map(run, GAMES))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true', required=True)
    parser.add_argument('--path', type=Path, default=Path('versions_ja.json'),
                        help='existing JP version JSON, opened read-only')
    parser.add_argument('--format', choices=('json', 'html'), default='json')
    args = parser.parse_args(argv)
    now = dt.datetime.now(dt.timezone.utc)
    try:
        saved = json.loads(args.path.read_text(encoding='utf-8'))
        if not isinstance(saved, dict) or any(not isinstance(saved.get(game), dict) for game in GAMES):
            raise ValueError('missing game')
    except (OSError, ValueError):
        parser.error('could not read the existing JP version JSON')
    report = build_preview(saved, discover_all(now), now)
    print(html_preview(report) if args.format == 'html' else json.dumps(report, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
