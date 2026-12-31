"""Shared date contract; unknown ends are restricted to verified official preview markers."""
import datetime as dt
import hashlib
import re
from urllib.parse import urlsplit


def is_hsr_patch_event(event):
    """Recognize only a verified patch-import record with stable feed identity."""
    if not isinstance(event, dict) or event.get('game') != 'hsr' or event.get('kind') not in ('イベント', 'ログイン'):
        return False
    if event.get('source_status') != 'HoYoLAB公式認証投稿・日程確認済み' or event.get('time_zone') != 'Asia/Tokyo':
        return False
    original, start, version = (event.get(k) for k in ('original_name','start','hsr_patch_version'))
    if not isinstance(original,str) or not original or not _date(start) or not isinstance(version,str) or not re.fullmatch(r'\d+\.\d+',version):
        return False
    ident = 'activity-'+hashlib.sha256(f'hsr|{original}|{start}'.encode()).hexdigest()[:20]
    url = event.get('official_url')
    return (event.get('id')==ident and isinstance(url,str) and
            re.fullmatch(r'https://www\.hoyolab\.com/article/[1-9][0-9]*\?lang=ja-jp',url) is not None and
            event.get('time_source_url')==url.replace('lang=ja-jp','lang=en-us'))


def is_unknown_end_marker(event):
    if not isinstance(event, dict) or 'end' not in event or event['end'] is not None:
        return False
    game=event.get('game')
    if game == 'hsr':
        version = event.get('end_version')
        return (is_hsr_patch_event(event) and isinstance(version,str) and
                re.fullmatch(r'\d+\.\d+',version) is not None and
                tuple(map(int,version.split('.'))) >= tuple(map(int,event['hsr_patch_version'].split('.'))) and
                event.get('end_note')==f'Ver.{version}終了まで（日時未発表）' and not event.get('end_time'))
    if game == 'silverpalace':
        return (event.get('source_status') == '公式開始日確認済み・終了日未定'
                and isinstance(event.get('id'),str) and re.fullmatch(r'silverpalace-[0-9a-f]{20}',event['id']) is not None
                and isinstance(event.get('official_url'),str)
                and re.fullmatch(r'https://silverpalace\.elementagames\.com/ja-jp/newsDetail\?id=[1-9][0-9]*',event['official_url']) is not None
                and all(isinstance(event.get(k),str) and event[k].strip() for k in ('name','kind','end_note'))
                and event.get('start_confirmation_pending') is True
                and not event.get('end_time') and _date(event.get('start')) is not None)
    if game not in ('endfield','zzz') or event.get('source_status') != '公式開始日確認済み・終了日未定':
        return False
    if any(not isinstance(event.get(k), str) or not event[k].strip()
           for k in ('id', 'name', 'kind', 'start', 'end_note', 'official_url')):
        return False
    try:
        url = urlsplit(event['official_url'])
        host='endfield.gryphline.com' if game=='endfield' else 'zenless.hoyoverse.com'
        if game=='zzz' and (event.get('start_confirmation_pending') is not True or not re.fullmatch(r'official-gacha-zzz-[0-9a-f]{20}',event['id'])):
            return False
        return (url.scheme == 'https' and url.netloc == host
                and re.fullmatch(r'/ja-jp/news/[0-9]+', url.path) is not None
                and not url.query and not url.fragment and _date(event['start']) is not None)
    except ValueError:
        return False


def _date(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        return None


def valid_event_dates(event):
    if not isinstance(event, dict):
        return False
    start = _date(event.get('start'))
    if start is None:
        return False
    if is_unknown_end_marker(event):
        return True
    end = _date(event.get('end'))
    return end is not None and start <= end
