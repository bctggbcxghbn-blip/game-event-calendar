"""Parallel event headings from verified, same-ID HSR update articles.

Only an exact matching, unique article-section signature establishes a label.
Dates/versions below are used solely to verify the identity of a heading, not
as new calendar scheduling evidence.
"""
from collections import Counter
import datetime as dt
from html.parser import HTMLParser
import re
from urllib.parse import urlencode

EN_RELEASE = re.compile(r'Version (\d+\.\d+) "[^"]+" Update Details')
JA_RELEASE = re.compile(r'Ver\.(\d+\.\d+)「[^」]+」アップデートについて')
UID = '172534910'
JST = dt.timezone(dt.timedelta(hours=9))
DATE = r'20\d\d/\d\d/\d\d'
MODES = {
    'en-us': ('Apocalyptic Shadow: ', 'Pure Fiction: ', 'Memory of Chaos: '),
    'ja-jp': ('末日の幻影・', '虚構叙事・', '混沌の記憶・'),
}
HEADINGS = {
    'en-us': ('6. New Events', '7. Others', '■ Gameplay', '■ Others'),
    'ja-jp': ('6. 新イベント', '7. その他', '■ プレイモード', '■ その他'),
}


class Lines(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.parts, self.lines = [], []
        self.feed(source)
        self.flush()

    def flush(self):
        text = ' '.join(''.join(self.parts).split())
        if text:
            self.lines.append(text)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ('p', 'br', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li'):
            self.flush()

    def handle_endtag(self, tag):
        if tag in ('p', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li'):
            self.flush()

    def handle_data(self, data):
        self.parts.append(data)


def _unique_index(lines, marker, start=0, end=None):
    positions = [i for i in range(start, len(lines) if end is None else end)
                 if lines[i] == marker]
    if len(positions) != 1:
        raise ValueError('HSR patch section missing or ambiguous')
    return positions[0]


def _date(value):
    return dt.datetime.strptime(value, '%Y/%m/%d').date().isoformat()


def _duration_signature(lang, text, article_version):
    # The two locales sometimes display the same official event in different
    # timezones. Compare dates or version-bound endpoints, not their clocks.
    parts = re.split(r'\s+[–～〜~]\s+', text)
    if len(parts) != 2:
        raise ValueError('ambiguous HSR event period')
    begin, end = parts
    begin_version = (re.fullmatch(r'After the Version (\d+\.\d+) update', begin)
                     if lang == 'en-us' else re.fullmatch(r'Ver\.(\d+\.\d+)アップデート後', begin))
    end_version = (re.fullmatch(r'Before the end of Version (\d+\.\d+)', end)
                   if lang == 'en-us' else re.fullmatch(r'Ver\.(\d+\.\d+)終了まで', end))

    def dated(endpoint):
        date = re.fullmatch(r'('+DATE+r') \d\d:\d\d(?: \([^)]+\))?', endpoint)
        if not date:
            raise ValueError('unrecognized HSR event period endpoint')
        dt.datetime.strptime(endpoint[11:16], '%H:%M')
        return ('date', _date(date[1]))

    if begin_version and begin_version[1] != article_version:
        raise ValueError('HSR event references a different update')
    return (('version_start', begin_version[1]) if begin_version else dated(begin),
            ('version_end', end_version[1]) if end_version else dated(end))


def event_rows(lang, lines, version):
    event_section, next_section, _, _ = HEADINGS[lang]
    begin = _unique_index(lines, event_section)
    end = _unique_index(lines, next_section)
    if end <= begin:
        raise ValueError('HSR patch sections reversed')
    marker = 'Event Period: ' if lang == 'en-us' else 'イベント期間：'
    rows = []
    title = None
    durations = []

    def finish():
        if title is not None:
            if len(durations) != 1:
                raise ValueError('HSR heading has no unique duration')
            rows.append((title, _duration_signature(lang, durations[0], version)))

    for line in lines[begin+1:end]:
        if line.startswith('■ '):
            finish()
            title, durations = line[2:], []
        elif line.startswith(marker):
            if title is None:
                raise ValueError('unscoped HSR event duration')
            durations.append(line[len(marker):])
    finish()
    if not 1 <= len(rows) <= 30 or len({t for t, _ in rows}) != len(rows):
        raise ValueError('invalid HSR event heading count')
    return rows


def challenge_rows(lang, lines):
    _, other, gameplay, next_section = HEADINGS[lang]
    begin_other = _unique_index(lines, other)
    start = _unique_index(lines, gameplay, begin_other+1, begin_other+4)
    # "■ Others" may recur in later adjustment sections. Scope just the
    # gameplay subsection immediately after the unique numbered Others heading.
    try:
        end = next(i for i, line in enumerate(lines[start+1:], start+1)
                   if line.startswith('■ ') or line.startswith('▌'))
    except StopIteration as exc:
        raise ValueError('HSR gameplay section not closed') from exc
    if lines[end] != next_section:
        raise ValueError('unexpected HSR gameplay section boundary')
    part = lines[start+1:end]
    theme_re = (r'This Period\'s Theme: "(Anomaly Arbitration: [^"]+)"'
                if lang == 'en-us' else r'今期のテーマ：「(異相の仲裁・[^」]+)」')
    themes = [m[1] for line in part if (m := re.fullmatch(theme_re, line))]
    if len(themes) != 1:
        raise ValueError('HSR anomaly arbitration theme ambiguous')
    rows = [(themes[0], ('arbitration',))]
    tz = 'server time' if lang == 'en-us' else 'サーバー時間'
    pattern = re.compile(r'('+DATE+r') \d\d:\d\d\s+[–～〜~]\s+('+DATE+r') \d\d:\d\d \('+tz+r'\)')
    for i, line in enumerate(part):
        for mode, prefix in enumerate(MODES[lang]):
            if line.startswith(prefix) and len(line) > len(prefix):
                match = pattern.fullmatch(part[i+1]) if i+1 < len(part) else None
                if not match:
                    raise ValueError('HSR challenge period missing')
                rows.append((line, ('challenge', mode, _date(match[1]), _date(match[2]))))
    if len(rows) != 4 or len({sig[1] for _, sig in rows[1:]}) != 3:
        raise ValueError('HSR challenge headings missing or repeated')
    return rows


def _matched(rows_en, rows_ja):
    signatures = [sig for _, sig in rows_en]
    # Equal count and complete ordered signature list; duplicated periods
    # cannot prove which translated title corresponds to which English title.
    if signatures != [sig for _, sig in rows_ja]:
        return []
    counts = Counter(signatures)
    return [(en, ja) for (en, sig), (ja, _) in zip(rows_en, rows_ja)
            if counts[sig] == 1]


def collect_from_listing(en, ja, needed, today, fetch, api, verify, errors=None):
    """Only use at most the latest two published same-ID main-publisher patches."""
    candidates = {}
    for aid in en.keys() & ja.keys():
        left, right = en[aid], ja[aid]
        a, b = EN_RELEASE.fullmatch(left[0]), JA_RELEASE.fullmatch(right[0])
        if not a or not b or a[1] != b[1] or left[1:] != right[1:] or left[2] != UID:
            continue
        if dt.datetime.fromtimestamp(left[1], JST).date() > dt.date.fromisoformat(today):
            continue
        if a[1] in candidates:
            raise ValueError('multiple official HSR patch IDs for one version')
        candidates[a[1]] = aid
    pairs = []
    for version in sorted(candidates, key=lambda v: tuple(map(int, v.split('.'))), reverse=True)[:2]:
        aid = candidates[version]
        rows = []
        try:
            for lang, listing in (('en-us', en), ('ja-jp', ja)):
                entry = fetch(api+'getPostFull?'+urlencode({'post_id':aid}), lang)['post']
                if verify('hsr', entry, lang) != (aid, listing[aid]):
                    raise ValueError('HSR patch detail identity mismatch')
                rows.append(Lines(entry['post']['content']).lines)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
            if errors is None:
                raise
            errors.append(f'{aid}: {exc}')
            continue
        groups = []
        # Section-level failure is independent: newly formatted events must
        # not erase verified high-difficulty names, or the inverse.
        try:
            groups.extend(_matched(event_rows('en-us',rows[0],version),
                                   event_rows('ja-jp',rows[1],version)))
        except ValueError:
            pass
        try:
            groups.extend(_matched(challenge_rows('en-us',rows[0]),
                                   challenge_rows('ja-jp',rows[1])))
        except ValueError:
            pass
        for english, japanese in groups:
            if ('hsr', english) not in needed:
                continue
            url = 'https://www.hoyolab.com/article/'+aid
            pairs.append(dict(game='hsr', english_name=english, japanese_name=japanese,
                              source_url=url+'?lang=ja-jp', english_source_url=url+'?lang=en-us',
                              source_type='official', reviewed_on=today,
                              evidence_kind='hoyolab_same_id_parallel_patch', source_id=aid,
                              version=version))
        if {name for game,name in needed if game=='hsr'} <= {p['english_name'] for p in pairs}:
            break
    return pairs
