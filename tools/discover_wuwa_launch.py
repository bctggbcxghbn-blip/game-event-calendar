"""Corroborate a JP WuWa release with the publisher's official video metadata.

The publisher's channel and version-specific affirmative launch wording are
required independently of the official JP maintenance schedule. An upload
timestamp proves a publication time, not the playable opening time.
"""
import datetime as dt
from html.parser import HTMLParser
import json
import re
from urllib.request import Request, build_opener
from urllib.parse import urlencode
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
# Independently verified official JP publisher upload, same launch-day
# affirmative statement. Do not infer the playable clock from publication.
REVIEWED_JP = {
    ('4.0', '夕映えの郷、消えぬ傷跡', '2026-12-22'):
        ('Xt5qOntWTUc', '『鳴潮』Ver.4.0オープニング映像 | 朽骨のレクイエム',
         '『鳴潮：永遠に灯る残り火』年間大型新章がついに開幕！'),
}
JP_CHANNEL = 'UCGc93NguHRwzv1Rw9MyIcxQ'
JP_OWNER = '鳴潮 (Wuthering Waves)公式'
# Direct official X oEmbed response independently reviewed on 12/26 JST.
X_POST = 'https://x.com/Wuthering_Waves/status/2135261553909715225'
X_EMBED = 'https://publish.x.com/oembed?' + urlencode({'url': X_POST})
X_KEY = ('4.0', '夕映えの郷、消えぬ傷跡', '2026-12-22')
X_WORDING = 'Wuthering Waves Version 4.0 is now live!'
X_DATE_LINK = X_POST + '?ref_src=twsrc%5Etfw'
# X's pinned post identifier embeds its publication epoch milliseconds.
X_PUBLISHED = dt.datetime(2026,12,22,15,30,0,350000,tzinfo=JST)

# Reviewed direct publisher metadata on 2026-12-26 JST. This historical
# fact can survive delivery outages; never use it for a conflicting live
# response or any other version, name, date, official article pair or
# maintenance interval. It is not a cached future schedule.
REVIEWED_AT = '2026-12-26T00:50:04+09:00'
RETAINED = {
    ('4.0', '夕映えの郷、消えぬ傷跡', '2026-12-22'): (
        'https://wutheringwaves.kurogames.com/jp/main/news/detail/5928',
        'https://wutheringwaves.kurogames.com/jp/main/news/detail/6028',
        '2026-12-22T05:00:00+09:00', '2026-12-22T12:00:00+09:00',
        WATCH + 'Xt5qOntWTUc', '2026-12-22T13:00:07+09:00',
    ),
}
CMS_URL = re.compile(r'https://wutheringwaves[.]kurogames[.]com/jp/main/news/detail/[1-9][0-9]{0,11}')
MAX_WATCH = 3 * 1024 * 1024


def fetch(url):
    if url == X_EMBED:
        with build_opener(publisher.NoRedirect).open(
                Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=8) as response:
            if response.geturl() != url:
                raise ValueError('publisher embed redirect')
            data = response.read(65537)
        if len(data) > 65536:
            raise ValueError('oversized publisher embed')
        return data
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


def video_proof(row, now, reviewed, get, channel=CHANNEL, owner='Wuthering Waves'):
    vid, title, wording = reviewed
    url = WATCH + vid
    content = get(url)
    page = content.decode('utf-8') if isinstance(content, bytes) else content
    parts = list(re.finditer(r'\bytInitialPlayerResponse\s*=\s*', page))
    if len(parts) != 1:
        raise ValueError('publisher video schema unavailable')
    data, _ = json.JSONDecoder().raw_decode(page[parts[0].end():].lstrip())
    details = data['videoDetails']
    micro = data['microformat']['playerMicroformatRenderer']
    if (not isinstance(details, dict) or not isinstance(micro, dict)
            or not {'videoId', 'channelId', 'title', 'shortDescription'} <= details.keys()
            or not {'canonicalUrl', 'externalVideoId', 'ownerChannelName', 'isUnlisted', 'publishDate'} <= micro.keys()):
        raise ValueError('publisher video fields unavailable')
    published = publisher.stamp(micro.get('publishDate'))
    if (details.get('videoId') != vid or details.get('channelId') != channel
            or details.get('title') != title or micro.get('canonicalUrl') != url
            or micro.get('externalVideoId') != vid or micro.get('ownerChannelName') != owner
            or micro.get('isUnlisted') is not False
            or not publication_matches(row, published, now)
            or wording not in str(details.get('shortDescription', '')).splitlines()):
        return None
    return url, published


class PostQuote(HTMLParser):
    """Only extract the one official post paragraph and linked publication date."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = self.paragraphs = 0
        self.in_block = self.in_para = self.in_date = False
        self.body, self.date = [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'blockquote':
            self.blocks += 1
            self.in_block = attrs.get('class') == 'twitter-tweet'
        elif self.in_block and tag == 'p':
            self.paragraphs += 1
            self.in_para = attrs.get('lang') == 'en'
        elif self.in_block and tag == 'a' and attrs.get('href') == X_DATE_LINK:
            self.in_date = True

    def handle_endtag(self, tag):
        if tag == 'blockquote':
            self.in_block = False
        elif tag == 'p':
            self.in_para = False
        elif tag == 'a':
            self.in_date = False

    def handle_data(self, data):
        if self.in_para:
            self.body.append(data)
        if self.in_date:
            self.date.append(data)


def x_proof(row, now, get):
    data = json.loads(get(X_EMBED))
    if not isinstance(data, dict) or not {'url', 'author_name', 'author_url', 'html', 'provider_name', 'provider_url'} <= data.keys():
        raise ValueError('publisher embed fields unavailable')
    if (data['url'] != X_POST or data['author_name'] != 'Wuthering Waves'
            or data['author_url'] != 'https://x.com/Wuthering_Waves'
            or data['provider_name'] != 'X' or data['provider_url'] != 'https://x.com'):
        return None
    quote = PostQuote()
    quote.feed(data['html'])
    if (quote.blocks != 1 or quote.paragraphs != 1
            or not ''.join(quote.body).startswith(X_WORDING + ' ')
            or ''.join(quote.date).strip() != 'December 22, 2026'
            or not publication_matches(row, X_PUBLISHED, now)):
        return None
    return X_POST, X_PUBLISHED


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
    key = (row.get('version'), row.get('release_name'), row.get('announced_release_date'))
    diagnostics = []
    errors = (OSError, ValueError, KeyError, TypeError, AttributeError, ET.ParseError, OverflowError)

    def attempt(source, fn):
        try:
            value = fn()
        except OSError:
            diagnostics.append({'source': source, 'result': 'fetch_failed'})
            return None
        except errors:
            diagnostics.append({'source': source, 'result': 'schema_unavailable'})
            return None
        diagnostics.append({'source': source, 'result': 'verified' if value else 'evidence_mismatch'})
        return value

    if key in REVIEWED:
        proof = attempt('reviewed_en_video', lambda: video_proof(row, now, REVIEWED[key], get))
        if not proof and diagnostics[-1]['result'] != 'evidence_mismatch':
            proof = attempt('reviewed_jp_video', lambda: video_proof(
                row, now, REVIEWED_JP[key], get, JP_CHANNEL, JP_OWNER))
        if not proof and diagnostics[-1]['result'] != 'evidence_mismatch' and key == X_KEY:
            proof = attempt('reviewed_official_x_post', lambda: x_proof(row, now, get))
        if (not proof and all(d['result'] in ('fetch_failed', 'schema_unavailable') for d in diagnostics)
                and key in RETAINED and publisher.stamp(REVIEWED_AT) <= now):
            src, extra, start, end, url, stamp = RETAINED[key]
            published = publisher.stamp(stamp)
            if (row['official_url'], row['launch_evidence_url'], row.get('scheduled_maintenance_start'),
                    row.get('scheduled_maintenance_end')) == (src, extra, start, end) and publication_matches(row, published, now):
                proof = url, published
                diagnostics.append({'source': 'reviewed_historical_jp_video', 'result': 'reviewed',
                                    'source_url': url, 'reviewed_at': REVIEWED_AT})
    else:
        proof = attempt('publisher_feed', lambda: rss_proof(row, now, get))
    if not proof:
        return dict(outcome, publisher_launch_error=diagnostics[-1]['result'],
                    publisher_launch_diagnostics=diagnostics)
    url, published = proof
    candidate = dict(row, status='official', evidence_kind=KIND,
                     source_url=url, publisher_published_at=published.isoformat(),
                     availability_confirmed_at=now.isoformat(), playable_from=None)
    if diagnostics[-1]['source'] == 'reviewed_historical_jp_video':
        candidate.update(publisher_proof_mode='reviewed_historical', publisher_reviewed_at=REVIEWED_AT)
    upcoming = outcome.get('next')
    if isinstance(upcoming, dict) and upcoming.get('version') == row['version']:
        upcoming = None
    return dict(outcome, status='current', candidate=candidate, next=upcoming,
                publisher_launch_diagnostics=diagnostics)
