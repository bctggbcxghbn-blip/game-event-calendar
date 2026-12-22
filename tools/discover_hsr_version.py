"""Discover Japanese Star Rail release and maintenance evidence from its verified publisher."""
import datetime as dt
import re
from tools import gacha_hsr as hsr

JST = hsr.JST
MAINTENANCE = re.compile(r'^Ver\.(\d+\.\d+)アップデートメンテナンスのお知らせ$')
RELEASE = re.compile(r'^Ver\.(\d+\.\d+)「([^」]+)」アップデートについて$')
START = re.compile(r'(20\d{2}/\d{2}/\d{2}) (\d{2}:\d{2})\s*\(JST\)にバージョンアップに伴うメンテナンスを実施')
URL = 'https://www.hoyolab.com/article/'


def discover(now, fetch=hsr.fetch):
    now = now.astimezone(JST)
    result = dict(game='hsr', status='unverified', candidate=None, next=None,
                  errors=[], checked_at=now.isoformat(), read_only=True, changed=False)
    try:
        rows = fetch('getNewsList', gids=6, type=1, page_size=50)['list']
        if not isinstance(rows, list) or len(rows) > 50:
            raise ValueError('invalid HSR news listing')
        notices, releases = {}, {}
        for entry in rows:
            if not hsr.verified(entry):
                continue
            post = entry['post']
            if type(post.get('created_at')) is not int or post['created_at'] > now.timestamp():
                continue
            title = post.get('subject', '')
            maintenance, release = MAINTENANCE.fullmatch(title), RELEASE.fullmatch(title)
            match = maintenance or release
            if not match:
                continue
            group = notices if maintenance else releases
            if not str(post.get('post_id', '')).isdigit():
                raise ValueError('invalid HSR article identity')
            if match[1] in group and group[match[1]] != post:
                raise ValueError('conflicting HSR version articles')
            group[match[1]] = post
        if not notices:
            raise ValueError('no verified HSR maintenance announcement')
        versions = sorted(notices, key=lambda v: tuple(map(int, v.split('.'))), reverse=True)[:2]
        if releases and max(releases, key=lambda v: tuple(map(int, v.split('.')))) not in notices:
            raise ValueError('release without matching maintenance')
        def details(post):
            entry = fetch('getPostFull', post_id=post['post_id'])['post']
            if not hsr.verified(entry) or any(entry['post'].get(k) != post.get(k)
                                              for k in ('post_id','subject','created_at')):
                raise ValueError('HSR listing/detail identity mismatch')
            intro = hsr.Intro(); intro.feed(entry['post']['content'])
            return ' '.join(''.join(intro.parts).split())
        def source(post):
            return URL + str(post['post_id']) + '?lang=ja-jp'
        candidates = []
        for version in versions:
            notice = notices[version]
            body = details(notice)
            dates = set(START.findall(body))
            if len(dates) != 1:
                raise ValueError('HSR maintenance time missing or conflicting')
            day, time = dates.pop()
            when = dt.datetime.strptime(day + ' ' + time, '%Y/%m/%d %H:%M').replace(tzinfo=JST)
            if dt.datetime.fromtimestamp(notice['created_at'], JST) > when:
                raise ValueError('HSR maintenance publication after start')
            row = dict(game='hsr', version=version, region='JP', official_url=source(notice),
                       announced_release_date=when.date().isoformat(),
                       scheduled_maintenance_start=when.isoformat(), effective_from=None,
                       evidence_kind='hsr_official_maintenance')
            release = releases.get(version)
            if release:
                name = RELEASE.fullmatch(release['subject'])[2]
                welcome = f'Ver.{version}「{name}」へようこそ'
                if (welcome not in details(release)
                        or dt.datetime.fromtimestamp(release['created_at'], JST).date() != when.date()):
                    raise ValueError('HSR release title/body/date mismatch')
                row.update(release_name=name, official_url=source(release),
                           maintenance_evidence_url=source(notice),
                           evidence_kind='hsr_official_release_and_maintenance')
            candidates.append(row)
        if len(candidates) > 1 and candidates[0]['announced_release_date'] <= candidates[1]['announced_release_date']:
            raise ValueError('HSR version date order conflict')
        newest = candidates[0]
        day = dt.date.fromisoformat(newest['announced_release_date'])
        if day >= now.date() or newest['evidence_kind'] != 'hsr_official_release_and_maintenance':
            # Publisher release bulletins can appear during maintenance.
            result['next'] = dict(newest, status='scheduled' if day > now.date() else 'availability_unconfirmed')
            if day <= now.date():
                return result
            candidates = candidates[1:]
        if candidates and candidates[0]['evidence_kind'] == 'hsr_official_release_and_maintenance':
            result.update(status='current_estimate', candidate=candidates[0])
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        result.update(status='unverified', candidate=None, next=None, errors=[str(exc)])
    return result
