#!/usr/bin/env python3
"""Safely merge manually curated HTTPS JSON feeds and explicit-date RSS/Atom announcements."""
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import urllib.request
import xml.etree.ElementTree as ET
from html import unescape
from urllib.parse import urlparse
from event_dates import valid_event_dates, is_hsr_patch_event

ROOT = pathlib.Path(__file__).resolve().parent
GAMES = {'genshin', 'wuwa', 'hsr', 'zzz', 'nte', 'arknights', 'endfield', 'silverpalace'}
REVIEWED_ACTIVITY_OVERRIDES = {
    # Official JP Ver.3.8 notice 5785; apply only to the stale API period.
    ('wuwa', 'Where the Wind Leads', '2026-12-03', '2026-12-21'):
        ('2026-12-07', '2026-12-21', 'https://wutheringwaves.kurogames.com/jp/main/news/detail/5785'),
}
DATE = r'(20\d{2})[年/.-](\d{1,2})[月/.-](\d{1,2})日?'
RANGE = re.compile(DATE + r'\s*(?:\([^)]*\)\s*)?(?:[〜～~–—－]|から|至|to)\s*' + DATE, re.I)

def valid(e):
    if not isinstance(e, dict) or e.get('game') not in GAMES:
        return False
    if any(not isinstance(e.get(k), str) or not e[k].strip() for k in ('id','name','start','kind')):
        return False
    try:
        return valid_event_dates(e) and len(e['id']) <= 180 and len(e['name']) <= 180 and (not e.get('url') or str(e['url']).startswith('https://'))
    except ValueError:
        return False

def download(url):
    if not isinstance(url, str) or urlparse(url).scheme != 'https':
        raise ValueError('HTTPS URL required')
    req = urllib.request.Request(url, headers={'User-Agent':'GameCalendarUpdater/2.0 (public feed reader)'})
    with urllib.request.urlopen(req, timeout=20) as response:
        data = response.read(2_000_001)
    if len(data) > 2_000_000:
        raise ValueError('Feed exceeds 2 MB')
    return data

def get_text(node, names):
    for child in node.iter():
        if child.tag.split('}')[-1] in names and child.text:
            return child.text.strip()
    return ''

def rss_events(blob, config):
    root = ET.fromstring(blob)
    game = config['game']
    if game not in GAMES:
        raise ValueError('Unsupported game')
    result = []
    for item in root.iter():
        if item.tag.split('}')[-1] not in ('item', 'entry'):
            continue
        title = unescape(get_text(item, {'title'}))
        summary = re.sub('<[^>]*>', ' ', unescape(get_text(item, {'description', 'summary', 'content'})))
        # Require both dates to be explicit in the same title or paragraph.
        match = RANGE.search(title) or RANGE.search(summary)
        if not match or not title:
            continue
        try:
            start = dt.date(*map(int, match.groups()[:3]))
            end = dt.date(*map(int, match.groups()[3:]))
        except ValueError:
            continue
        if start > end or (end - start).days > 180:
            continue
        link = ''
        for child in item:
            if child.tag.split('}')[-1] == 'link':
                link = child.get('href') or (child.text or '').strip()
                break
        if link and not link.startswith('https://'):
            link = ''
        kind = 'イベント'
        if any(w in title for w in ('復刻', '復刻祈願', '復刻スカウト')):
            kind = '復刻'
        elif any(w in title for w in ('新キャラ', '新規キャラ', '新オペレーター')):
            kind = '新キャラ'
        elif any(w in title for w in ('ガチャ', '祈願', 'スカウト', '跳躍', '変調')):
            kind = 'ガチャ'
        uid = hashlib.sha256((game + '|' + link + '|' + title).encode()).hexdigest()[:20]
        e = {'id': 'feed-' + uid, 'game': game, 'name': title[:180], 'start': start.isoformat(), 'end': end.isoformat(), 'kind': kind, 'url': link, 'source_status': '自動抽出・要確認'}
        if valid(e):
            result.append(e)
    return result

def classify_activity(category, name):
    """Conservative classification: never guess new vs rerun from a banner name."""
    value = (category + ' ' + name).casefold()
    weapon_words = ('weapon banner', 'weapon event wish', 'light cone event warp', '音擎', '武器祈願', '武器活动祈愿', '光锥活动跃迁', '武器唤取')
    banner_words = ('祈愿', '祈願', '跃迁', '跳躍', '调频', '変調', 'banner', 'event wish', 'warp', 'signal search', '唤取', '共鳴')
    if any(word in value for word in weapon_words):
        return '武器・装備ガチャ'
    if any(word in value for word in banner_words):
        return 'ガチャ（新規・復刻未確認）'
    return 'イベント'

def overrides():
    """Optional reviewed translations and classifications keyed by game and exact source name."""
    path = ROOT / 'labels_ja.json'
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('labels_ja.json must be an object')
    return data

def activity_events(blob, config):
    """Convert StarRailAssistant-style version/activity payloads to calendar rows."""
    game = config['game']
    if game not in GAMES:
        raise ValueError('Unsupported game')
    payload = json.loads(blob)
    if isinstance(payload, dict):
        versions = payload.get('data', payload)
        if isinstance(versions, dict):
            versions = versions.get('versions', versions.get('list', [versions]))
    else:
        versions = payload
    if not isinstance(versions, list):
        raise ValueError('Expected version list or version object')
    result = []
    reviewed = overrides()
    def date(value):
        if not isinstance(value, str):
            return None
        try:
            return dt.date.fromisoformat(value[:10]).isoformat()
        except ValueError:
            return None
    for version in versions:
        if not isinstance(version, dict):
            continue
        rows = version.get('activities', [])
        if not isinstance(rows, list):
            continue
        for item in rows:
            if not isinstance(item, dict):
                continue
            name = item.get('name')
            start, end = date(item.get('startTime')), date(item.get('endTime'))
            if not isinstance(name, str) or not name.strip() or not start or not end:
                continue
            category = str(item.get('kind') or '')
            kind = classify_activity(category, name)
            source_start = start
            reviewed_period = REVIEWED_ACTIVITY_OVERRIDES.get((game, name, start, end))
            if reviewed_period:
                start, end, reviewed_url = reviewed_period
            entry = reviewed.get(game, {}).get(name, {})
            if isinstance(entry, dict):
                jp_name = entry.get('name')
                if isinstance(jp_name, str) and jp_name.strip():
                    display_name = jp_name.strip()
                else:
                    display_name = name
                reviewed_kind = entry.get('kind')
                if reviewed_kind in {'イベント','チャレンジ','ガチャ（新規・復刻未確認）','武器・装備ガチャ','新キャラ','復刻キャラ','新武器・装備','復刻武器・装備','報酬2倍','報酬3倍','ログイン'}:
                    kind = reviewed_kind
            else:
                display_name = name
            # Keep the activity ID stable when a reviewed period corrects the API dates.
            uid = hashlib.sha256((game+'|'+name+'|'+source_start).encode('utf-8')).hexdigest()[:20]
            row = {'id':'activity-'+uid,'game':game,'name':display_name[:180], 'start':start,'end':end,'kind':kind,
                   'source_status':('公式日本語告知・JST確認済み' if reviewed_period else '外部API・要確認')}
            if reviewed_period:
                row['official_url'] = reviewed_url
            if display_name != name:
                row['original_name'] = name
            if valid(row):
                result.append(row)
    return result

def main():
    path = ROOT / 'events.json'
    current = json.loads(path.read_text(encoding='utf-8'))
    merged = {e['id']: e for e in current if valid(e)}
    config = json.loads((ROOT / 'sources.json').read_text(encoding='utf-8'))
    feeds = config.get('feeds', [])
    for feed in feeds:
        try:
            if isinstance(feed, str):
                url, mode = feed, 'json'
            elif isinstance(feed, dict):
                url, mode = feed['url'], feed.get('type', 'json')
            else:
                raise ValueError('Invalid feed entry')
            raw = download(url)
            if mode == 'json':
                rows = json.loads(raw)
                if not isinstance(rows, list):
                    raise ValueError('Expected JSON array')
            elif mode == 'rss':
                rows = rss_events(raw, feed)
            elif mode == 'activity':
                rows = activity_events(raw, feed)
            else:
                raise ValueError('Feed type must be json, rss or activity')
            added = 0
            for e in rows:
                if valid(e):
                    # Never downgrade official HSR schedules when the activity feed is refreshed.
                    if is_hsr_patch_event(merged.get(e['id'])) and e.get('source_status') == '外部API・要確認':
                        continue
                    merged[e['id']] = e
                    added += 1
            print(f'{url}: {added} valid events')
        except Exception as exc:
            print(f'WARNING: feed skipped ({feed}): {exc}')
            if os.environ.get('CALENDAR_SOURCE_HEALTH') == '1':
                from tools.calendar_source_health import GAMES, note_failure, state_path
                game = feed.get('game') if isinstance(feed, dict) else None
                if isinstance(game, str) and game in GAMES:
                    note_failure(state_path(), game, 'calendar-feed')
                else:
                    raise
    output = sorted(merged.values(), key=lambda e: (e['start'], e['game'], e['name']))
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'{len(output)} total events; {len(feeds)} configured feeds')

if __name__ == '__main__':
    main()
