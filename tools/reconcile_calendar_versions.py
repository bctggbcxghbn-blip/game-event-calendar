"""Discover JP versions, retaining confirmed records and separately labelled estimates."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import tempfile

from tools import preview_calendar_versions as preview
from tools import discover_publisher_launch, discover_wuwa_launch


def confirmed_version(game, outcome, now):
    if (not isinstance(outcome, dict) or outcome.get('game') != game
            or outcome.get('status') != 'current' or outcome.get('errors')
            or outcome.get('read_only') is not True or outcome.get('changed') is not False):
        return None
    row = outcome.get('candidate')
    if (not isinstance(row, dict) or row.get('game', game) != game or row.get('region') != 'JP'
            or preview.key(row.get('version')) is None
            or row.get('evidence_kind') not in ('explicit_official_available', 'publisher_confirmed_launch', discover_wuwa_launch.KIND)):
        return None
    url = preview.official_source(game, row)
    if row['evidence_kind'] == 'publisher_confirmed_launch':
        if game not in discover_publisher_launch.PUBLISHERS or not url or row.get('status') != 'official':
            return None
        proof = discover_publisher_launch.article_url(game, row.get('source_url'))
        observed = preview.exact_jst(row.get('availability_confirmed_at'))
        published = preview.exact_jst(row.get('publisher_published_at'))
        start = preview.exact_jst(row.get('scheduled_maintenance_start'))
        end = preview.exact_jst(row.get('scheduled_maintenance_end')) if game == 'nte' else start
        day = preview.calendar_date(row.get('announced_release_date'))
        if (not proof or not observed or not published or not start or not end or not day
                or not isinstance(row.get('release_name'), str) or not row['release_name'].strip()
                or row.get('effective_from') is not None or row.get('playable_from') is not None
                or not now - dt.timedelta(minutes=30) <= observed <= now
                or day != published.date() or day != start.date() or day != end.date()
                or not start <= end <= published <= observed):
            return None
        # The independent official patch/maintenance article must identify the
        # same version and day; only the publisher announcement proves launch.
        evidence = [url]
        if game == 'hsr':
            maintenance = preview.official_source(game, {'official_url': row.get('maintenance_evidence_url')})
            if (not maintenance or maintenance == url
                    or not re.fullmatch(r'https://www[.]hoyolab[.]com/article/[0-9]+[?]lang=ja-jp', maintenance)
                    or not re.fullmatch(r'https://www[.]hoyolab[.]com/article/[0-9]+[?]lang=ja-jp', url)):
                return None
            evidence.append(maintenance)
        elif game == 'nte':
            if not re.fullmatch(r'https://nte[.]perfectworld[.]com/jp/article/news/gamenews/[0-9]{8}/[0-9]+[.]html', url):
                return None
        elif game == 'genshin':
            if not re.fullmatch(r'https://genshin[.]hoyoverse[.]com/ja/news/detail/[0-9]+', url):
                return None
        else:
            return None
        evidence.append(proof)
        return dict(version=row['version'], release_name=row['release_name'], version_kind='numeric',
                    status='official', official_url=url, region='JP',
                    checked_at=observed.isoformat(), effective_from=observed.isoformat(),
                    expires_at=None, playable_from=None, availability_confirmed_at=observed.isoformat(),
                    announced_release_date=day.isoformat(), publisher_published_at=published.isoformat(),
                    evidence_kind=row['evidence_kind'], evidence_urls=evidence)
    if row['evidence_kind'] == discover_wuwa_launch.KIND:
        if game != 'wuwa' or not url or row.get('status') != 'official':
            return None
        extra = row.get('launch_evidence_url')
        proof = row.get('source_url')
        day = preview.calendar_date(row.get('announced_release_date'))
        observed = preview.exact_jst(row.get('availability_confirmed_at'))
        published = preview.exact_jst(row.get('publisher_published_at'))
        start = preview.exact_jst(row.get('scheduled_maintenance_start'))
        end = preview.exact_jst(row.get('scheduled_maintenance_end'))
        if (not isinstance(extra,str) or not discover_wuwa_launch.CMS_URL.fullmatch(extra)
                or not discover_wuwa_launch.CMS_URL.fullmatch(url) or extra == url
                or not isinstance(proof,str)
                or not (proof == discover_wuwa_launch.X_POST
                        or (proof.startswith(discover_wuwa_launch.WATCH)
                            and discover_wuwa_launch.VIDEO.fullmatch(proof[len(discover_wuwa_launch.WATCH):])))
                or not day or not observed or not published or not start or not end
                or not isinstance(row.get('release_name'),str) or not row['release_name'].strip()
                or row.get('effective_from') is not None or row.get('playable_from') is not None
                or not now - dt.timedelta(minutes=30) <= observed <= now
                or not dt.timedelta(0) < end - start <= dt.timedelta(days=1)
                or not day == end.date() == published.date()
                or not end <= published <= observed):
            return None
        reviewed = discover_wuwa_launch.REVIEWED.get((row['version'],row['release_name'],day.isoformat()))
        if reviewed and proof not in {discover_wuwa_launch.WATCH + reviewed[0],
                                      discover_wuwa_launch.WATCH + discover_wuwa_launch.REVIEWED_JP[(row['version'],row['release_name'],day.isoformat())][0],
                                      discover_wuwa_launch.X_POST}:
            return None
        if proof == discover_wuwa_launch.X_POST and ((row['version'],row['release_name'],day.isoformat()) != discover_wuwa_launch.X_KEY
                or published != discover_wuwa_launch.X_PUBLISHED):
            return None
        record = dict(version=row['version'],release_name=row['release_name'],version_kind='numeric',
                      status='official',official_url=url,region='JP',
                      checked_at=observed.isoformat(),effective_from=observed.isoformat(),
                      expires_at=None,playable_from=None,availability_confirmed_at=observed.isoformat(),
                      announced_release_date=day.isoformat(),publisher_published_at=published.isoformat(),
                      evidence_kind=row['evidence_kind'],evidence_urls=[url,extra,proof])
        if row.get('publisher_proof_mode') is not None or row.get('publisher_reviewed_at') is not None:
            retained = discover_wuwa_launch.RETAINED.get((row['version'],row['release_name'],day.isoformat()))
            if (row.get('publisher_proof_mode') != 'reviewed_historical'
                    or row.get('publisher_reviewed_at') != discover_wuwa_launch.REVIEWED_AT
                    or preview.exact_jst(discover_wuwa_launch.REVIEWED_AT) > observed
                    or not retained
                    or (url, extra, start.isoformat(), end.isoformat(), proof, published.isoformat()) != retained):
                return None
            record.update(publisher_proof_mode=row['publisher_proof_mode'],
                          publisher_reviewed_at=row['publisher_reviewed_at'])
        return record
    # Preserve the existing ZZZ affirmative evidence contract.
    if (game != 'zzz' or not isinstance(url, str)
            or re.fullmatch(r'https://zenless\.hoyoverse\.com/ja-jp/news/[1-9][0-9]{5,9}', url) is None
            or not isinstance(row.get('source_url'), str)
            or re.fullmatch(r'https://store\.steampowered\.com/news/app/4162040/view/[0-9]{16,20}\?l=japanese',
                            row['source_url']) is None):
        return None
    observed = preview.exact_jst(row.get('availability_confirmed_at'))
    expiry = preview.exact_jst(row.get('expires_at'))
    if (observed is None or expiry is None
            or not now - dt.timedelta(minutes=30) <= observed <= now < expiry):
        return None
    return {
        'version': row['version'], 'release_name': row.get('release_name'),
        'version_kind': 'numeric', 'status': 'official', 'official_url': url,
        'checked_at': observed.isoformat(),
        # This is the first trusted observation used for the calendar, not the
        # actual playable start, which the notice does not timestamp.
        'effective_from': observed.isoformat(), 'expires_at': expiry.isoformat(),
        'region': 'JP', 'availability_confirmed_at': observed.isoformat(),
        'playable_from': None, 'evidence_kind': row['evidence_kind'],
        'evidence_urls': [url, row['source_url']],
    }


# Estimates are separate metadata, never substitutes for a confirmed record.
# Only source-specific parsers with version-bound evidence may contribute.
ESTIMATE_KINDS = {
    'genshin': {'official_release_article_and_maintenance_date'},
    'wuwa': {'wuwa_maintenance_and_launch_announcement'},
    'hsr': {'hsr_official_release_and_maintenance'},
    'nte': {'jp_patch_notes_after_maintenance'},
}
PENDING_KINDS = {
    'genshin': {'official_release_article_and_maintenance_date'},
    'wuwa': {'wuwa_maintenance_and_launch_announcement'},
    'hsr': {'hsr_official_maintenance', 'hsr_official_release_and_maintenance'},
    'nte': {'jp_patch_notes_after_maintenance', 'nte_official_predownload_schedule'},
}


def discovered_version(game, outcome, now):
    if (not isinstance(outcome, dict) or outcome.get('game') != game or outcome.get('errors')
            or outcome.get('read_only') is not True or outcome.get('changed') is not False):
        return None
    observed = preview.exact_jst(outcome.get('checked_at'))
    if observed is None or not now - dt.timedelta(minutes=30) <= observed <= now:
        return None
    present = now.astimezone(preview.JST)
    pending = outcome.get('status') in ('undetermined', 'unverified', 'preview', 'maintenance')
    row = outcome.get('next') if pending else outcome.get('candidate')
    if not pending and outcome.get('status') != 'current_estimate':
        return None
    if (not isinstance(row, dict) or row.get('game', game) != game or row.get('region') != 'JP'
            or not preview.key(row.get('version')) or row.get('effective_from') is not None):
        return None
    kind = row.get('evidence_kind')
    if kind not in (PENDING_KINDS if pending else ESTIMATE_KINDS).get(game, set()):
        return None
    source = preview.official_source(game, row)
    if not source:
        return None
    day = preview.calendar_date(row.get('release_date') or row.get('announced_release_date'))
    start = preview.exact_jst(row.get('scheduled_maintenance_start'))
    end = preview.exact_jst(row.get('scheduled_maintenance_end'))
    extra = None
    if game == 'wuwa':
        extra = preview.official_source(game, {'official_url': row.get('launch_evidence_url')})
        if not extra or extra == source or start is None or end is None or not dt.timedelta(0) < end-start <= dt.timedelta(days=1):
            return None
        day = end.date()
    if game == 'hsr':
        if start is None or day != start.date():
            return None
        if kind == 'hsr_official_release_and_maintenance':
            extra = preview.official_source(game, {'official_url': row.get('maintenance_evidence_url')})
            if not extra or extra == source:
                return None
    if game == 'nte' and (start is None or end is None or day != end.date()
                         or not dt.timedelta(0) < end-start <= dt.timedelta(days=1)):
        return None
    if day is None or day > present.date():
        return None
    if pending:
        # Never publish tomorrow's forecast as the current version. A notice
        # on its release day can only be shown as awaiting confirmation.
        if start is None or start > present:
            return None
    elif day >= present.date():
        return None
    return dict(version=row['version'], release_name=row.get('release_name'),
                version_kind='numeric', status='availability_unconfirmed' if pending else 'current_estimate',
                official_url=source, region='JP', checked_at=observed.isoformat(),
                effective_from=None, announced_release_date=day.isoformat(),
                evidence_kind=kind, evidence_urls=[source] + ([extra] if extra else []))


def hint_label(row, now):
    label = 'Ver.' + row['version']
    checked = preview.exact_jst(row.get('checked_at'))
    if checked is None or now-checked > dt.timedelta(days=3):
        return label + '（前回取得・更新停止中）'
    return label + ('（開始確認待ち）' if row['status'] == 'availability_unconfirmed' else '（推定）')


def reconcile(saved, outcomes, now):
    report = preview.build_preview(saved, outcomes, now)
    proposed = dict(saved)
    for game in preview.GAMES:
        old = saved[game]
        decision = report['games'][game]
        saved_hint = old.get('discovered_version')
        if (isinstance(saved_hint, dict) and preview.key(saved_hint.get('version')) is not None
                and saved_hint.get('status') in ('current_estimate', 'availability_unconfirmed')
                and preview.official_source(game, saved_hint)
                and (preview.saved_label(old, now) == 'Ver.未確認'
                     or (preview.key(old.get('version')) is not None
                         and preview.key(saved_hint['version']) > preview.key(old['version'])))):
            decision.update(current_display=hint_label(saved_hint, now),
                            display_if_applied=hint_label(saved_hint, now))
        candidate = confirmed_version(game, outcomes.get(game), now)
        if candidate is None:
            hint = discovered_version(game, outcomes.get(game), now)
            old_key = preview.key(old.get('version'))
            previous = old.get('discovered_version')
            previous_key = preview.key(previous.get('version')) if isinstance(previous, dict) else None
            if (hint and old.get('manual_override') is not True and old.get('version_kind') == 'numeric'
                    and old.get('region') == 'JP' and old.get('status') in ('official', 'unverified')
                    and (old.get('version') is None or old_key is not None)
                    and (old_key is None or preview.key(hint['version']) > old_key
                         or (preview.key(hint['version']) == old_key and preview.saved_label(old, now) == 'Ver.未確認'))
                    and (previous_key is None or preview.key(hint['version']) >= previous_key)):
                proposed[game] = dict(old, discovered_version=hint)
                decision.update(decision='estimated_metadata', reason='official_version_notice',
                                display_if_applied=hint_label(hint, now), discovered_version=hint)
                continue
            if decision['decision'] == 'preview_change':
                decision.update(decision='keep', reason='availability_unconfirmed',
                                display_if_applied=decision['current_display'])
            continue
        old_version = preview.key(old.get('version'))
        new_version = preview.key(candidate['version'])
        if (old.get('manual_override') is True or old.get('version_kind') != 'numeric'
                or old.get('region') != 'JP' or old.get('status') not in ('official', 'unverified')
                or (old.get('version') is not None and old_version is None)):
            decision.update(reason='saved_override_or_unknown_schema')
        elif (candidate.get('evidence_kind') in ('publisher_confirmed_launch', discover_wuwa_launch.KIND) and isinstance(saved_hint, dict)
              and preview.key(saved_hint.get('version')) is not None
              and preview.key(saved_hint['version']) > new_version):
            decision.update(reason='newer_discovered_version')
        elif old_version is not None and new_version <= old_version:
            decision.update(reason='older_candidate' if new_version < old_version else 'same_version')
        else:
            proposed[game] = candidate
            decision.update(decision='eligible', reason='official_availability_confirmed',
                            display_if_applied=f'Ver.{candidate["version"]}',
                            verified_record=candidate)
    report['would_change'] = proposed != saved
    return proposed, report


def write_atomically(path, payload, original):
    mode = path.stat().st_mode & 0o777
    fd, name = tempfile.mkstemp(prefix='.versions-', suffix='.tmp', dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, 'wb') as result:
            result.write(payload)
        tmp.chmod(mode)
        if path.read_bytes() != original:
            raise ValueError('Version file changed concurrently')
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def main(argv=None, discover=preview.discover_all, now=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--path', type=Path, default=Path('versions_ja.json'))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--dry-run', action='store_true')
    mode.add_argument('--apply', action='store_true')
    args = parser.parse_args(argv)
    try:
        original = args.path.read_bytes()
        saved = json.loads(original)
        now = now or dt.datetime.now(dt.timezone.utc)
        proposed, report = reconcile(saved, discover(now), now)
        changed = args.apply and report['would_change']
        if changed:
            write_atomically(args.path, (json.dumps(proposed, ensure_ascii=False, indent=2) + '\n').encode('utf-8'), original)
        report.update(mode='apply' if args.apply else 'preview', read_only=not args.apply, changed=changed)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
