"""Compare saved JP versions with discovered candidates; print JSON only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from tools import discover_genshin_version, discover_nte_version, discover_wuwa_version
from tools import discover_zzz_version, update_versions

JST = dt.timezone(dt.timedelta(hours=9))
GAMES = ('genshin', 'wuwa', 'hsr', 'zzz', 'nte')
VERSION = re.compile(r'[0-9]{1,3}(?:\.[0-9]{1,3}){1,3}')
SOURCES = {
    'genshin': {'genshin.hoyoverse.com': r'/ja/news/detail/[0-9]+'},
    'wuwa': {'wutheringwaves.kurogames.com': r'/jp/main/news/detail/[0-9]+'},
    'hsr': {'hsr.hoyoverse.com': r'/ja-jp/(?:news/[0-9]+)?',
            'www.hoyolab.com': r'/article/[0-9]+'},
    'zzz': {'store.steampowered.com': r'/news/app/4162040/view/[0-9]+'},
    'nte': {'nte.perfectworld.com': r'/jp/article/news/gamenews/[0-9]{8}/[0-9]+\.html'},
}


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
    upcoming = result.get('next')
    if isinstance(upcoming, dict) and key(upcoming.get('version')) is not None:
        source = official_source(game, upcoming)
        if source:
            row['next_announcement'] = dict(version=upcoming['version'], source_url=source)
    state = result.get('status')
    if result.get('errors'):
        row['reason'] = 'source_error_or_conflict'
        return row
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
        'hsr': lambda: update_versions.discover_hsr_dry_run(today=today, timeout=8),
        'zzz': lambda: discover_zzz_version.run_dry(now),
        'nte': lambda: discover_nte_version.discover(now=now),
    }

    def run(game):
        try:
            return game, handlers[game]()
        except (TimeoutError, OSError, ValueError, TypeError, KeyError):
            return game, dict(game=game, read_only=True, changed=False, errors=['source_unavailable'])

    with ThreadPoolExecutor(max_workers=len(GAMES)) as pool:
        return dict(pool.map(run, GAMES))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true', required=True)
    parser.add_argument('--path', type=Path, default=Path('versions_ja.json'),
                        help='existing JP version JSON, opened read-only')
    args = parser.parse_args(argv)
    now = dt.datetime.now(dt.timezone.utc)
    try:
        saved = json.loads(args.path.read_text(encoding='utf-8'))
        if not isinstance(saved, dict) or any(not isinstance(saved.get(game), dict) for game in GAMES):
            raise ValueError('missing game')
    except (OSError, ValueError):
        parser.error('could not read the existing JP version JSON')
    print(json.dumps(build_preview(saved, discover_all(now), now), ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
