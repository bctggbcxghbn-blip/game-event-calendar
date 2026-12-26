"""Wiki-only cooldown for WikiWiki readers (separate cache per game).

The runner cache carries this small throttling record between scheduled runs.
This never treats cached HTML as fresh evidence or changes official sources.
"""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import tempfile

CACHE_DIR = Path('.cache/wuwa-wiki')
RECORD = 'wiki-rate-limit.json'
MIN_WAIT = timedelta(hours=6)
MIN_FORBIDDEN_WAIT = timedelta(hours=24)
DEFER_CODES = (403, 429)
UTC = timezone.utc


class WikiRateLimited(RuntimeError):
    pass


def clock():
    return datetime.now(UTC)


def _deadline(value, now, minimum=MIN_WAIT):
    """Respect Retry-After seconds or HTTP-date; wait at least the configured minimum."""
    try:
        value = value.strip()
        if value.isascii() and value.isdecimal():
            deadline = now + timedelta(seconds=int(value))
        else:
            deadline = parsedate_to_datetime(value)
            if deadline.tzinfo is None:
                raise ValueError('missing timezone')
            deadline = deadline.astimezone(UTC)
        return max(deadline, now + minimum), 'retry_after'
    except (AttributeError, TypeError, ValueError, OverflowError):
        return now + minimum, 'default'


def _record(cache):
    try:
        raw = (cache / RECORD).read_text(encoding='utf-8')
        obj = json.loads(raw)
        # Reject unrelated or malformed cache records rather than invent a server error.
        if obj.get('schema') != 1 or obj.get('host') != 'wikiwiki.jp':
            return None
        if obj.get('reason') not in ('retry_after', 'default'):
            return None
        expires = datetime.fromisoformat(obj['retry_at'])
        if expires.tzinfo is None:
            return None
        code = obj.get('http_status', 429)  # Existing cache records were 429-only.
        if type(code) is not int or code not in DEFER_CODES:
            return None
        return expires, obj['reason'], code
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return None


def _raise(page, state, expires, reason, code):
    # Fixed metadata only. Do not log raw server headers.
    print(f'RATE_LIMIT HTTP_{code} page=' + (page or '(top)')
          + ' state=' + state + ' retry_at=' + expires.isoformat()
          + ' wait_reason=' + reason, flush=True)
    raise WikiRateLimited(f'HTTP_{code}: ' + state + '; Wiki deferred until '
                          + expires.isoformat() + '; stale cache never used for apply')


def check(cache, page, now=None):
    """Stop before any request while an observed host-level cooldown is live."""
    active = _record(cache)
    if active and (now or clock()) < active[0]:
        _raise(page, 'cooldown', *active)


def observe(cache, page, headers, now=None, code=429):
    """An actual server 403 or 429. Persist deadline atomically, then stop immediately."""
    if code not in DEFER_CODES:
        raise ValueError('Unsupported Wiki deferral status')
    now = now or clock()
    minimum = MIN_FORBIDDEN_WAIT if code == 403 else MIN_WAIT
    expires, reason = _deadline(headers.get('Retry-After') if headers else None, now, minimum)
    old = _record(cache)
    if old and old[0] > expires:
        expires, reason, code = old
    cache.mkdir(parents=True, exist_ok=True)
    data = {'schema': 1, 'host': 'wikiwiki.jp', 'retry_at': expires.isoformat(),
            'reason': reason, 'http_status': code}
    with tempfile.NamedTemporaryFile(dir=cache, delete=False) as f:
        temp = Path(f.name)
        f.write(json.dumps(data).encode('utf-8'))
    try:
        temp.replace(cache / RECORD)
    finally:
        temp.unlink(missing_ok=True)
    _raise(page, 'observed', expires, reason, code)
