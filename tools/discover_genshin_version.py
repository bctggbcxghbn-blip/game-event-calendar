"""Read-only discovery of the Japanese Genshin Impact version."""

import argparse
import datetime as dt
import html
import json
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

CMS = 'https://sg-public-api-static.hoyoverse.com/content_v2_user/app/a1b1f9d3315447cc/'
NEWS = 'https://genshin.hoyoverse.com/ja/news'
JST = dt.timezone(dt.timedelta(hours=9))
RELEASE = re.compile(r'Ver\.([0-9]+\.[0-9]+)「([^」]{1,120})」正式リリース')
UPDATE = re.compile(r'Ver\.([0-9]+\.[0-9]+)バージョンアップのお知らせ')
MAINTENANCE = re.compile(
    r'〓メンテナンス時間〓\s*(20\d{2}/\d{1,2}/\d{1,2})\s+\d{1,2}:\d{2}\s*\(UTC\+8\)'
)
MAINTENANCE_TIME = re.compile(
    r'〓メンテナンス時間〓\s*(20\d{2}/\d{1,2}/\d{1,2})\s+(\d{1,2}:\d{2})\s*\(UTC\+8\)'
)
PREVIEW_MAINTENANCE = re.compile(
    r'(20\d{2}/\d{1,2}/\d{1,2})\s+\d{1,2}:\d{2}\s*\(UTC\+8\)\s*より[^。]{0,60}メンテナンス'
)
JP = re.compile(r'[\u3040-\u30ff\u3400-\u9fff]')
MAX_BYTES = 512 * 1024


def _api(operation, **params):
    url = CMS + operation + '?' + urlencode({'iAppId': 32, 'sLangKey': 'ja-jp', **params})
    request = Request(url, headers={'User-Agent': 'GameEventCalendar/1.0', 'Accept': 'application/json'})
    with urlopen(request, timeout=10) as response:
        final, expected = urlsplit(response.geturl()), urlsplit(url)
        if (final.scheme, final.netloc, final.path, final.query) != (
            expected.scheme, expected.netloc, expected.path, expected.query
        ):
            raise ValueError('unexpected official API redirect')
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('official response too large')
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get('retcode') != 0:
        raise ValueError('invalid official API result')
    data = payload.get('data')
    if not isinstance(data, dict):
        raise ValueError('missing official API data')
    return data


def _text(body):
    if not isinstance(body, str):
        return ''
    return ' '.join(html.unescape(re.sub(r'<[^>]*>', ' ', body)).split())


def _date(value, fmt):
    try:
        return dt.datetime.strptime(value, fmt).date()
    except (ValueError, TypeError):
        return None


def _article_day(row):
    # CMS timestamps describe news publication, not server opening.
    return _date(row.get('dtStartTime'), '%Y-%m-%d %H:%M:%S')


def _maintenance_day(row, pattern):
    dates = {_date(value, '%Y/%m/%d') for value in pattern.findall(_text(row.get('sContent')))}
    if len(dates) == 1:
        return dates.pop()
    return None


def _version_key(value):
    return tuple(int(part) for part in value.split('.'))


def discover(today, checked_at, fetch=_api):
    report = dict(game='genshin', status='unverified', listing_url=NEWS, checked_at=checked_at,
                  read_only=True, changed=False, candidate=None, next=None, errors=[])

    def refuse(reason):
        report['errors'].append(reason)
        return report

    try:
        rows = fetch('getContentList', iChanId=395, iPageSize=30, iPage=1).get('list')
        if not isinstance(rows, list) or not rows or len(rows) > 30:
            return refuse('official_list_unavailable')

        releases = []
        announcements = []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get('sTitle'), str):
                continue
            title = row['sTitle'].strip()
            announcement = UPDATE.fullmatch(title)
            if announcement:
                announcements.append((announcement[1], row))
            match = RELEASE.fullmatch(title)
            if match and JP.search(match[2]):
                day = _article_day(row)
                if day is None:
                    return refuse('release_publication_date_missing')
                # A CMS listing can advertise a future post; do not consult it as current.
                if day <= today:
                    releases.append((day, match[1], match[2], row, title))
        if not releases:
            return refuse('no_published_release')
        latest_version = max(releases, key=lambda item: _version_key(item[1]))[1]
        latest_rows = [item for item in releases if _version_key(item[1]) == _version_key(latest_version)]
        if len({(item[0], item[1], item[2], str(item[3].get('iInfoId'))) for item in latest_rows}) != 1:
            return refuse('conflicting_release_records')
        day, version, name, listed, title = latest_rows[0]
        if any(candidate_day > day for candidate_day, *_ in releases):
            return refuse('release_date_order_conflict')
        article_id = str(listed.get('iInfoId', ''))
        if not re.fullmatch(r'[1-9][0-9]{0,11}', article_id):
            return refuse('invalid_release_identity')
        detail = fetch('getContent', iInfoId=article_id)
        if (str(detail.get('iInfoId', '')) != article_id or detail.get('sTitle') != title
                or _article_day(detail) != day):
            return refuse('list_detail_mismatch')
        slots = set(MAINTENANCE_TIME.findall(_text(detail.get('sContent'))))
        if len(slots) != 1:
            return refuse('release_day_not_corroborated')
        explicit_day, clock = slots.pop()
        start = dt.datetime.strptime(explicit_day + ' ' + clock, '%Y/%m/%d %H:%M').replace(
            tzinfo=dt.timezone(dt.timedelta(hours=8))).astimezone(JST)
        if start.date() != day:
            return refuse('release_day_not_corroborated')
        previews = set()
        for announced_version, announcement in announcements:
            if _version_key(announced_version) <= _version_key(version):
                continue
            announced_day = _maintenance_day(announcement, PREVIEW_MAINTENANCE)
            if announced_day is None or announced_day <= today:
                return refuse('newer_update_without_confirmed_release')
            preview_id = str(announcement.get('iInfoId', ''))
            if re.fullmatch(r'[1-9][0-9]{0,11}', preview_id):
                previews.add((announced_version, announced_day.isoformat(), preview_id))
        if len(previews) == 1:
            announced_version, announced_day, preview_id = previews.pop()
            report['next'] = dict(version=announced_version, status='scheduled',
                                  maintenance_date=announced_day, official_url=f'{NEWS}/detail/{preview_id}')
        candidate = dict(
            game='genshin', version=version, release_name=name, version_kind='numeric',
            status='released_candidate', official_url=f'{NEWS}/detail/{article_id}',
            checked_at=checked_at, release_date=day.isoformat(), effective_from=None,
            expires_at=None, region='JP', evidence_kind='official_release_article_and_maintenance_date',
            announced_release_date=day.isoformat(), scheduled_maintenance_start=start.isoformat(),
        )
        if day == today:
            # The patch bulletin can be released before the servers open.
            # Retain the candidate as pending so separate launch proof may confirm.
            if report['next'] is None:
                report['next'] = dict(candidate,status='availability_unconfirmed')
            report['status'] = 'unverified'
        else:
            report.update(status='current_estimate',candidate=candidate)
        return report
    except (OSError, ValueError, TypeError, AttributeError):
        return refuse('official_api_or_schema_error')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true', required=True,
                        help='Fetch and report JSON without changing any files.')
    parser.parse_args(argv)
    now = dt.datetime.now(dt.timezone.utc)
    print(json.dumps(discover(now.astimezone(JST).date(), now.isoformat()), ensure_ascii=False))


if __name__ == '__main__':
    main()
