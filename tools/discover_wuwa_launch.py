"""Corroborate a JP WuWa release with the publisher's official video metadata.

The publisher's channel and version-specific affirmative launch wording are
required independently of the official JP maintenance schedule. An upload
timestamp proves a publication time, not the playable opening time.
"""
import datetime as dt
import json
import re
from urllib.request import Request, build_opener
import xml.etree.ElementTree as ET

from tools import discover_publisher_launch as publisher

JST = publisher.JST
CHANNEL = 'UC0Bi5KMcECRVYis5Gb_ZYZQ'
CHANNEL_URL = 'https://www.youtube.com/channel/' + CHANNEL
FEED = 'https://www.youtube.com/feeds/videos.xml?channel_id=' + CHANNEL
WATCH = 'https://www.youtube.com/watch?v='
VIDEO = re.compile(r'[A-Za-z0-9_-]{11}')
NAMESPACES = {'a': 'http://www.w3.org/2005/Atom',
              'yt': 'http://www.youtube.com/xml/schemas/2015',
              'm': 'http://search.yahoo.com/mrss/'}
KIND = 'wuwa_publisher_confirmed_launch'
# Reviewed 4.0 proof uses opening cinematic metadata, not a guessed time.
# Its title explicitly binds version 4.0 and the description confirms the
# corresponding Chapter of the Year has opened. A retained ID avoids a
# rolling RSS feed dropping this evidence before the first approved run.
REVIEWED = {
    ('4.0', '夕映えの郷、消えぬ傷跡', '2026-12-22'):
        ('pFtrVt8lUbs', "Wuthering Waves Version 4.0 Opening Cinematics | Rustbone's Plaint",
         'Wuthering Waves: Embers of the Everbright—Chapter of the Year is now live!'),
}
CMS_URL = re.compile(r'https://wutheringwaves[.]kurogames[.]com/jp/main/news/detail/[1-9][0-9]{0,11}')
MAX_WATCH = 3 * 1024 * 1024


def fetch(url):
    if url == FEED:
        return publisher.fetch(url)
    if not url.startswith(WATCH) or not VIDEO.fullmatch(url[len(WATCH):]):
        raise ValueError('invalid publisher video URL')
    with build_opener(publisher.NoRedirect).open(
            Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=12) as response:
        if response.geturl() != url:
            raise ValueError('publisher video redirect')
        data = response.read(MAX_WATCH + 1)
    if len(data) > MAX_WATCH:
        raise ValueError('oversized publisher video response')
    return data


def publication_matches(row, published, now):
    try:
        day = dt.date.fromisoformat(row['announced_release_date'])
        start = publisher.stamp(row.get('scheduled_maintenance_start'))
        end = publisher.stamp(row.get('scheduled_maintenance_end'))
        return (day <= now.date() and published is not None
                and start is not None and end is not None
                and dt.timedelta(0) < end - start <= dt.timedelta(days=1)
                and day == end.date() == published.date()
                and end <= published <= now)
    except (KeyError, ValueError, TypeError):
        return False


def video_proof(row, now, reviewed, get):
    vid, title, wording = reviewed
    url = WATCH + vid
    content = get(url)
    page = content.decode('utf-8') if isinstance(content, bytes) else content
    parts = list(re.finditer(r'\bytInitialPlayerResponse\s*=\s*', page))
    if len(parts) != 1:
        return None
    data, _ = json.JSONDecoder().raw_decode(page[parts[0].end():].lstrip())
    details = data['videoDetails']
    micro = data['microformat']['playerMicroformatRenderer']
    published = publisher.stamp(micro.get('publishDate'))
    if (details.get('videoId') != vid or details.get('channelId') != CHANNEL
            or details.get('title') != title or micro.get('canonicalUrl') != url
            or micro.get('externalVideoId') != vid or micro.get('ownerChannelName') != 'Wuthering Waves'
            or micro.get('isUnlisted') is not False
            or not publication_matches(row, published, now)
            or wording not in str(details.get('shortDescription', '')).splitlines()):
        return None
    return url, published


def rss_proof(row, now, get):
    feed = ET.fromstring(get(FEED))
    ns = NAMESPACES
    field = lambda entry, tag: entry.findtext(tag, default='', namespaces=ns)
    if (feed.tag != '{' + ns['a'] + '}feed'
            or field(feed, 'a:author/a:uri') != CHANNEL_URL
            or field(feed, 'a:author/a:name') != 'Wuthering Waves'):
        return None
    wording = 'Wuthering Waves Version ' + row['version'] + ' is now live!'
    hits = []
    for item in feed.findall('a:entry', ns):
        vid = field(item, 'yt:videoId')
        if not VIDEO.fullmatch(vid):
            continue
        url = WATCH + vid
        links = {link.get('href') for link in item.findall('a:link', ns)
                 if link.get('rel') == 'alternate'}
        title = field(item, 'a:title')
        published = publisher.stamp(field(item, 'a:published'))
        updated = publisher.stamp(field(item, 'a:updated'))
        if (field(item, 'yt:channelId') != CHANNEL or field(item, 'a:id') != 'yt:video:' + vid
                or field(item, 'a:author/a:uri') != CHANNEL_URL or links != {url}
                or title != field(item, 'm:group/m:title')
                or not publication_matches(row, published, now)
                or updated is None or not published <= updated <= now):
            continue
        # Unknown future editions require a direct version-specific statement;
        # generic "event now live" or "coming soon" text is not sufficient.
        if title == wording and wording in field(item, 'm:group/m:description').splitlines():
            hits.append((url, published))
    hits = list(dict.fromkeys(hits))
    return hits[0] if len(hits) == 1 else None


def corroborate(outcome, now, get=fetch):
    if (not isinstance(outcome, dict) or outcome.get('game') != 'wuwa'
            or outcome.get('errors') or outcome.get('read_only') is not True
            or outcome.get('changed') is not False
            or outcome.get('status') not in ('current_estimate', 'undetermined')):
        return outcome
    now = now.astimezone(JST)
    row = outcome.get('next')
    if not isinstance(row, dict) or row.get('status') != 'availability_unconfirmed':
        row = outcome.get('candidate')
    if (not isinstance(row, dict) or row.get('evidence_kind') != 'wuwa_maintenance_and_launch_announcement'
            or row.get('region') != 'JP' or not row.get('release_name')
            or row.get('effective_from') is not None):
        return outcome
    # The independent JP maintenance and launch articles were gathered by the
    # version adapter. Verify both URLs before consulting the publisher feed.
    source, launch = row.get('official_url'), row.get('launch_evidence_url')
    if (not isinstance(source, str) or not isinstance(launch, str)
            or not CMS_URL.fullmatch(source) or not CMS_URL.fullmatch(launch) or source == launch):
        return outcome
    end = publisher.stamp(row.get('scheduled_maintenance_end'))
    if end is None or end > now:
        return outcome
    try:
        reviewed = REVIEWED.get((row['version'], row['release_name'], row['announced_release_date']))
        proof = video_proof(row, now, reviewed, get) if reviewed else rss_proof(row, now, get)
        if not proof:
            return outcome
        url, published = proof
        candidate = dict(row, status='official', evidence_kind=KIND,
                         source_url=url, publisher_published_at=published.isoformat(),
                         availability_confirmed_at=now.isoformat(), playable_from=None)
        upcoming = outcome.get('next')
        if isinstance(upcoming, dict) and upcoming.get('version') == row['version']:
            upcoming = None
        return dict(outcome, status='current', candidate=candidate, next=upcoming)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ET.ParseError, OverflowError):
        return dict(outcome, publisher_launch_error='source_unavailable_or_invalid')
