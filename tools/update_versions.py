"""Safely merge explicitly verified official Japanese version candidates.

This module is intentionally offline by default. Discovery adapters may supply
candidates, but no candidate is accepted without an official URL, effective
date, JP region, and a non-future effective date.
"""
import argparse
import datetime as dt
import json
import html as html_lib
import re
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

GAMES = ('genshin', 'wuwa', 'hsr', 'zzz', 'nte', 'arknights', 'endfield', 'silverpalace')
END_FIELD_REFERENCE_SOURCE = 'https://bannerhistory.app/ja/endfield-pickup-formula'
HSR_OFFICIAL_HOME = 'https://hsr.hoyoverse.com/ja-jp/?lang=ja-jp'


def parse_reference_versions(source):
    """Parse version/name rows without treating the source as official."""
    if isinstance(source, bytes):
        source = source.decode('utf-8', errors='replace')
    raw = html_lib.unescape(str(source or ''))
    cells = re.findall(r'<td\b[^>]*>(.*?)</td\s*>', raw, flags=re.I | re.S)
    if cells:
        # Keep table-cell boundaries: concatenating cells can turn two
        # conflicting rows into one fabricated name.
        fragments = [re.sub(r'<[^>]+>', ' ', cell) for cell in cells]
    else:
        fragments = re.sub(r'<[^>]+>', ' ', raw).splitlines()
    observed = {}
    for fragment in fragments:
        for match in re.finditer(r'(?<![\d.])(\d+\.\d+)\s*[·・|｜:]\s*([^|｜\n]{2,100})', fragment):
            version, name = match.groups()
            name = re.sub(r'\s+', ' ', name).strip(' -*、。')
            if name:
                observed.setdefault(name, set()).add(version)

    # A mapping is safe only when both directions are unambiguous.  Identical
    # duplicate rows are harmless; conflicting values are deliberately omitted.
    version_names = {}
    for name, versions in observed.items():
        for version in versions:
            version_names.setdefault(version, set()).add(name)

    rows = {}
    for name, versions in observed.items():
        if len(versions) != 1:
            continue
        version = next(iter(versions))
        # Reject conflicts in either direction across the complete input.
        if len(version_names.get(version, ())) != 1:
            continue
        rows[name] = version
    return rows


def fetch_reference_versions(timeout=8, opener=urlopen):
    """Fetch one bounded, normal-browsing request; failures return no data."""
    try:
        request = Request(END_FIELD_REFERENCE_SOURCE, headers={'User-Agent': 'GameEventCalendar/1.0'})
        with opener(request, timeout=timeout) as response:
            final = urlparse(getattr(response, 'geturl', lambda: END_FIELD_REFERENCE_SOURCE)())
            if final.scheme != 'https' or final.hostname != urlparse(END_FIELD_REFERENCE_SOURCE).hostname:
                return {}
            return parse_reference_versions(response.read(512 * 1024))
    except Exception:
        return {}


def version_key(value):
    try:
        return tuple(int(part) for part in str(value).lstrip('vV').split('.'))
    except (TypeError, ValueError):
        return ()


def valid_url(value):
    parsed = urlparse(str(value or ''))
    return parsed.scheme == 'https' and bool(parsed.netloc)


def parse_date(value):
    try:
        return dt.datetime.fromisoformat(str(value).replace('Z', '+00:00')).date()
    except (TypeError, ValueError):
        return None


def accept(candidate, today=None):
    """Return a normalized official candidate, or None when unsafe."""
    today = today or dt.date.today()
    if not isinstance(candidate, dict) or candidate.get('game') not in GAMES:
        return None
    named = candidate.get('version_kind') in ('named', 'named_reference')
    if named:
        if candidate.get('game') != 'endfield' or candidate.get('status') not in ('scheduled', 'released_candidate'):
            return None
        if not str(candidate.get('release_name') or '').strip() or not candidate.get('announced_release_date'):
            return None
        if candidate.get('version_kind') == 'named_reference' and candidate.get('reference_source') != END_FIELD_REFERENCE_SOURCE:
            return None
    elif candidate.get('status') != 'official' or not version_key(candidate.get('version')):
        return None
    if not valid_url(candidate.get('official_url')) or candidate.get('region') != 'JP':
        return None
    effective = parse_date(candidate.get('effective_from'))
    checked = parse_date(candidate.get('checked_at'))
    expires = parse_date(candidate.get('expires_at')) if candidate.get('expires_at') else None
    if (not named and not effective) or not checked or checked > today or (effective and effective > today) or (expires and today >= expires):
        return None
    fields = ('version', 'release_name', 'version_kind', 'status', 'official_url', 'checked_at',
              'effective_from', 'expires_at', 'region', 'announced_release_date',
              'source_cids', 'evidence_urls', 'reference_source', 'reference_checked_at')
    result = {key: candidate.get(key) for key in fields}
    return result


def endfield_candidate_from_audit(report, today=None, reference_fetcher=None):
    """Convert the audit's latest released named candidate without guessing."""
    today = today or dt.date.today()
    groups = report.get('named_version_groups') if isinstance(report, dict) else None
    if not isinstance(groups, list):
        return []
    candidates = []
    reference = (reference_fetcher() if reference_fetcher else fetch_reference_versions()) or {}
    reference_checked_at = dt.datetime.now(dt.timezone.utc).isoformat()
    for group in groups:
        item = group.get('latest_released_candidate') if isinstance(group, dict) else None
        if not isinstance(item, dict) or not str(group.get('named_version') or '').strip():
            continue
        release_date = parse_date(item.get('announced_release_date'))
        if not release_date or release_date > today or not item.get('article_url'):
            continue
        evidence = [e for e in group.get('evidence', []) if isinstance(e, dict)]
        cids = [str(e['cid']) for e in evidence if str(e.get('cid', '')).isdigit()]
        urls = [e.get('article_url') for e in evidence if valid_url(e.get('article_url'))]
        release_name = group['named_version']
        reference_version = reference.get(release_name)
        version_kind = 'named_reference' if reference_version else 'named'
        candidates.append({'game': 'endfield', 'version': reference_version,
                          'release_name': release_name, 'version_kind': version_kind,
                          'status': 'released_candidate', 'official_url': item['article_url'],
                          'checked_at': report.get('checked_at'), 'effective_from': None,
                          'expires_at': None, 'region': 'JP',
                          'announced_release_date': release_date.isoformat(),
                          'source_cids': sorted(set(cids)), 'evidence_urls': sorted(set(urls)),
                          'reference_source': END_FIELD_REFERENCE_SOURCE if reference_version else None,
                          'reference_checked_at': reference_checked_at})
    return candidates


def hsr_dry_run_from_candidates(candidates, existing=None, today=None):
    """Classify HSR official candidates without changing stored data."""
    today = today or dt.date.today()
    valid = [row for row in (candidates or ()) if isinstance(row, dict)
             and row.get('game') == 'hsr' and row.get('status') == 'official'
             and parse_date(row.get('effective_from'))]
    inferred = [row for row in (candidates or ()) if isinstance(row, dict)
                and row.get('game') == 'hsr' and row.get('status') == 'official'
                and row.get('confidence') == 'inferred_current'
                and row.get('evidence_kind') == 'official_home_title'
                and version_key(row.get('version'))]
    valid.sort(key=lambda row: parse_date(row.get('effective_from')), reverse=True)
    current = next((row for row in valid if parse_date(row['effective_from']) <= today), None)
    scheduled = next((row for row in valid if parse_date(row['effective_from']) > today), None)
    if current:
        result = {'status': 'current', 'candidate': current, 'next': scheduled,
                  'existing': existing, 'changed': False, 'read_only': True}
    elif scheduled:
        result = {'status': 'scheduled', 'candidate': None, 'next': scheduled,
                  'existing': existing, 'changed': False, 'read_only': True}
    elif len(inferred) == 1:
        result = {'status': 'current_estimate', 'candidate': inferred[0], 'next': None,
                  'existing': existing, 'changed': False, 'read_only': True}
    else:
        result = {'status': 'unverified', 'candidate': None, 'next': None,
                  'existing': existing, 'changed': False, 'read_only': True}
    return result


def parse_hsr_home_current(html, url=HSR_OFFICIAL_HOME, checked_at=None):
    """Extract only an explicit Japanese official-home release title."""
    from tools.discover_versions import official_domain
    if not official_domain('hsr', url):
        return None
    text = html_lib.unescape(re.sub(r'<[^>]+>', ' ', html or ''))
    match = re.search(r'(?i)\bVer\.?\s*(\d+(?:\.\d+)+)\s*[「『"]'
                      r'[^」』"]{1,120}[」』"]\s*(?:リリース|配信中)(?!予定)', text)
    if not match or re.search(r'リリース\s*予定', match.group(0)):
        return None
    return {'game': 'hsr', 'version': match.group(1), 'status': 'official',
            'official_url': url, 'checked_at': checked_at,
            'effective_from': None, 'expires_at': None, 'region': 'JP',
            'confidence': 'inferred_current', 'evidence_kind': 'official_home_title'}


def discover_hsr_dry_run(today=None, timeout=15, listing_url=None):
    """Read official HSR JP news and return a non-writing diagnostic report."""
    from tools.discover_version_news import HREF_RE, NEWS_INDEX, _allowed, discover_links
    from tools.discover_versions import discover_html
    today = today or dt.date.today()
    checked_at = dt.datetime.now(dt.timezone.utc).isoformat()
    listing_url = listing_url or NEWS_INDEX['hsr']
    report = {'game': 'hsr', 'status': 'unverified', 'checked_at': checked_at,
              'read_only': True, 'listing_url': listing_url, 'candidates': [],
              'next': None, 'errors': []}
    try:
        listing = urlopen(Request(listing_url, headers={'User-Agent': 'GameEventCalendar-VersionAudit/1.0'}),
                          timeout=timeout).read().decode('utf-8', 'replace')
        links = discover_links('hsr', listing, listing_url)
        # Some HoYoLAB list pages omit version text from anchor labels.  Add
        # only same-host article paths; discover_html remains the authority.
        for href, _title in HREF_RE.findall(listing or ''):
            url = urljoin(listing_url, href)
            parsed = urlparse(url)
            if (_allowed('hsr', url) and parsed.path != urlparse(listing_url).path
                    and ('/article/' in parsed.path or '/news/' in parsed.path)
                    and url not in links):
                links.append(url)
        links = links[:10]
        for url in links:
            try:
                html = urlopen(Request(url, headers={'User-Agent': 'GameEventCalendar-VersionAudit/1.0'}),
                               timeout=timeout).read().decode('utf-8', 'replace')
            except OSError as exc:
                report['errors'].append({'url': url, 'reason': 'article_fetch_failed', 'detail': str(exc)})
                continue
            candidate = discover_html('hsr', html, url, checked_at, today=None)
            if candidate:
                report['candidates'].append(candidate)
        if not report['candidates']:
            home = urlopen(Request(HSR_OFFICIAL_HOME,
                                   headers={'User-Agent': 'GameEventCalendar-VersionAudit/1.0'}),
                           timeout=timeout).read().decode('utf-8', 'replace')
            inferred = parse_hsr_home_current(home, checked_at=checked_at)
            if inferred:
                report['candidates'].append(inferred)
        classified = hsr_dry_run_from_candidates(report['candidates'], today=today)
        report.update({key: classified[key] for key in ('status', 'candidate', 'next', 'changed', 'read_only')})
        return report
    except OSError as exc:
        report['errors'].append({'reason': 'listing_fetch_failed', 'detail': str(exc)})
        return report


def merge(existing, candidates, today=None):
    """Merge accepted candidates without erasing confirmed data on failures."""
    today = today or dt.date.today()
    if not isinstance(existing, dict):
        raise ValueError('versions data must be an object')
    result = {game: dict(existing.get(game) or {}) for game in GAMES}
    for candidate in candidates or ():
        item = accept(candidate, today=today)
        if not item:
            continue
        game = candidate['game']
        old = result[game]
        if item.get('version_kind') in ('named', 'named_reference'):
            old_date = parse_date(old.get('announced_release_date'))
            new_date = parse_date(item.get('announced_release_date'))
            if old.get('version_kind') in ('named', 'named_reference') and old_date and new_date and new_date < old_date:
                continue
            result[game] = item
            continue
        old_key = version_key(old.get('version')) if old.get('status') == 'official' else ()
        if old_key and version_key(item['version']) < old_key:
            continue
        result[game] = item
    return result


def update(path, candidates_path=None, today=None):
    """Update a JSON file from a local candidate snapshot; failures preserve it."""
    path = Path(path)
    try:
        existing = json.loads(path.read_text(encoding='utf-8'))
        candidates = json.loads(Path(candidates_path).read_text(encoding='utf-8')) if candidates_path else []
        result = merge(existing, candidates, today=today)
    except (OSError, ValueError, json.JSONDecodeError):
        return False
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--path', type=Path, default=Path('versions_ja.json'))
    parser.add_argument('--candidates', type=Path)
    parser.add_argument('--discover-endfield', action='store_true',
                        help='read the official Endfield audit and merge named candidates')
    parser.add_argument('--discover-hsr', action='store_true',
                        help='read official HSR JP news in read-only dry-run mode')
    parser.add_argument('--dry-run', action='store_true',
                        help='validate and print the merge without writing')
    args = parser.parse_args()
    if args.discover_hsr:
        print(json.dumps(discover_hsr_dry_run(), ensure_ascii=False))
        return 0
    if args.discover_endfield:
        from tools.verify_endfield_api import audit
        existing = json.loads(args.path.read_text(encoding='utf-8'))
        candidates = endfield_candidate_from_audit(audit())
        result = merge(existing, candidates)
        print(json.dumps({'candidates': candidates, 'changed': result != existing}, ensure_ascii=False))
        if args.dry_run:
            return 0
        args.path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        return 0
    return 0 if update(args.path, args.candidates) else 1


if __name__ == '__main__':
    raise SystemExit(main())
