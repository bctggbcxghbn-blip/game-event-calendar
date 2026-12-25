import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tools import reconcile_wuwa_40_memo as memo


ROOT = Path(__file__).resolve().parents[1]


def sample():
    matrix = dict(id=memo.MATRIX_ID, game='wuwa', name=memo.MATRIX_OLD,
                  original_name=memo.MATRIX_API, start=memo.MATRIX_START,
                  end='2027-02-01', kind='チャレンジ', source_status='外部API・要確認')
    banners = [
        dict(id=event_id, game='wuwa', kind='gacha', name=name,
             start=memo.BANNER_START, end=memo.BANNER_END,
             gacha_type=typ, phase='4.0前', source_status=memo.WIKI_STATUS,
             source_url=memo.WIKI, time_zone='unverified_date_only')
        for event_id, name, typ, _ in memo.BANNERS
    ]
    unrelated = [
        dict(id='prior-matrix', game='wuwa', kind='challenge', name='終焉マトリクス',
             start='2026-11-19', end='2026-12-22'),
        dict(id='later-anna', game='wuwa', kind='gacha', name='アンナ',
             start='2027-03-01', end='2027-03-10'),
        dict(id='other-game', game='hsr', kind='gacha', name='アンナ',
             start=memo.BANNER_START, end=memo.BANNER_END),
    ]
    return [matrix, *banners, *unrelated]


class WuWa40MemoTests(unittest.TestCase):
    def test_reconciles_only_exact_dates_and_sources_and_is_idempotent(self):
        rows = sample()
        before = copy.deepcopy(rows)
        after, log = memo.reconcile(rows)
        self.assertEqual(rows, before)
        self.assertEqual(len(log), 3)
        self.assertEqual([row['id'] for row in after], [row['id'] for row in rows])
        self.assertEqual(after[3:], rows[3:])
        self.assertEqual(after[0]['name'], memo.MATRIX_PHASE)
        self.assertEqual(after[0]['end'], '2027-02-02')
        self.assertEqual(after[0]['start'], memo.MATRIX_START)
        self.assertNotIn('original_name', after[0])
        self.assertEqual(after[0]['reference_original_name'], memo.MATRIX_API)
        self.assertEqual(after[0]['kind'], 'チャレンジ')
        for row in after[:3]:
            self.assertEqual(row['official_url'], memo.MEMO)
            self.assertEqual(row['date_source_url'], memo.MEMO_IMAGE)
            self.assertEqual(row['date_source_sha256'], memo.MEMO_SHA256)
            for key in ('start_time', 'start_label', 'end_label', 'reward_deadline'):
                self.assertNotIn(key, row)
        self.assertEqual(after[0]['source_status'], memo.STATUS)
        self.assertEqual(after[0]['time_zone'], 'unverified_date_only')
        self.assertNotIn('end_time', after[0])
        self.assertNotIn('time_source_url', after[0])
        self.assertEqual(after[0]['name_source_url'], memo.MEMO)
        for row, (_, name, typ, kind) in zip(after[1:3], memo.BANNERS):
            self.assertEqual(row['name'], name)
            self.assertEqual(row['kind'], kind)
            self.assertEqual(row['gacha_type'], typ)
            self.assertEqual((row['start'], row['end']), (memo.BANNER_START, memo.BANNER_END))
            self.assertEqual(row['name_source_url'], memo.CONTENT)
            self.assertEqual(row['source_status'], memo.BANNER_STATUS)
            self.assertEqual(row['time_zone'], 'JST')
            self.assertEqual(row['end_time'], '10:59')
            self.assertEqual(row['time_source_url'], memo.BANNER_TIME_URLS[name])
        self.assertEqual(memo.reconcile(after), (after, []))

    def test_existing_memo_rows_gain_only_reviewed_banner_clocks(self):
        rows = sample()
        before, _ = memo.reconcile(rows)
        previous = copy.deepcopy(before)
        for r in previous[1:3]:
            r.update(source_status=memo.STATUS, time_zone='unverified_date_only')
            del r['end_time']
            del r['time_source_url']
        actual, changes = memo.reconcile(previous)
        self.assertEqual(actual, before)
        self.assertEqual(len(changes), 2)
        for fields in (dict(end_time='11:00'), dict(start_time='12:00'),
                       dict(date_source_sha256='different'), dict(official_url=memo.CONTENT)):
            changed = copy.deepcopy(previous)
            changed[1].update(fields)
            self.assertEqual(memo.reconcile(changed)[0][1], changed[1])

    def test_accepts_english_alias_and_date_already_corrected_by_feed(self):
        rows = sample()
        rows[0].update(name=memo.MATRIX_API, end=memo.MATRIX_END)
        del rows[0]['original_name']
        after, log = memo.reconcile(rows)
        self.assertEqual(len(log), 3)
        self.assertEqual(after[0]['name'], memo.MATRIX_PHASE)
        self.assertEqual(after[0]['reference_original_name'], memo.MATRIX_API)

    def test_missing_rows_are_not_synthesized(self):
        self.assertEqual(memo.reconcile([]), ([], []))
        rest = sample()[3:]
        self.assertEqual(memo.reconcile(rest), (rest, []))

    def test_newer_official_clocks_and_conflicting_dates_are_held(self):
        for index, changes in (
            (0, dict(end='2027-02-03')),
            (0, dict(start_time='05:00')),
            (0, dict(official_url=memo.CONTENT)),
            (0, dict(time_zone='JST')),
            (0, dict(source_status='公式日本語告知・JST確認済み')),
            (0, dict(name='終焉マトリクス・別のサイクル')),
            (0, dict(original_name='different original')),
            (1, dict(end='2027-01-15')),
            (1, dict(end_time='10:59')),
            (1, dict(endDateTime='2027-01-14T10:59:00+09:00')),
            (1, dict(end_note='詳細未確認')),
            (1, dict(source_url='https://example.invalid/')),
            (1, dict(official_url='https://wutheringwaves.kurogames.com/jp/main/news/detail/6034')),
            (1, dict(source_status='official_explicit_jst')),
            (1, dict(time_zone='JST')),
            (1, dict(phase='4.0後')),
            (1, dict(gacha_type='weapon')),
        ):
            with self.subTest(index=index, changes=changes):
                rows = sample()
                rows[index].update(changes)
                self.assertEqual(memo.reconcile(rows)[0][index], rows[index])

    def test_ambiguous_matching_rows_neither_replaced_nor_added(self):
        for index, override in (
            (0, dict(name=memo.MATRIX_PHASE, end=memo.MATRIX_END)),
            (0, dict(name='終焉マトリクス', kind='challenge')),
            (1, dict(kind='共鳴者集音（イベント）')),
            (2, dict(kind='武器集音（イベント）')),
        ):
            with self.subTest(index=index):
                rows = sample()
                competing = dict(rows[index], id='competing', official_url=memo.CONTENT,
                                 **override)
                rows.append(competing)
                after, log = memo.reconcile(rows)
                self.assertEqual(len(log), 2)
                self.assertEqual(after[index], rows[index])
                self.assertEqual(after[-1], competing)
                self.assertEqual(len(after), len(rows))

    def test_invalid_or_duplicate_input_refused(self):
        rows = sample()
        with self.assertRaises(ValueError):
            memo.reconcile(rows + rows[:1])
        rows[0]['end'] = 'not-a-date'
        with self.assertRaises(ValueError):
            memo.reconcile(rows)

    def test_cli_preview_and_apply_only_on_temporary_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'events.json'
            data = json.dumps(sample(), ensure_ascii=False).encode()
            path.write_bytes(data)
            cmd = [sys.executable, '-B', '-m', 'tools.reconcile_wuwa_40_memo',
                   '--events', str(path)]
            preview = subprocess.run(cmd, cwd=ROOT, check=True, capture_output=True)
            self.assertIn(b'mode=preview; changes=3', preview.stdout)
            self.assertEqual(path.read_bytes(), data)
            applied = subprocess.run(cmd + ['--apply'], cwd=ROOT, check=True, capture_output=True)
            self.assertIn(b'mode=apply; changes=3', applied.stdout)
            self.assertEqual(json.loads(path.read_text(encoding='utf8')), memo.reconcile(sample())[0])
            second = subprocess.run(cmd + ['--apply'], cwd=ROOT, check=True, capture_output=True)
            self.assertIn(b'mode=apply; changes=0', second.stdout)

    @unittest.skipUnless(shutil.which('node'), 'Node unavailable')
    def test_browser_uses_phase_not_old_season_alias_and_exact_banner_cutoffs(self):
        html = (ROOT / 'index.html').read_text(encoding='utf8')
        start = html.index('function translatedEvent(e, labels)')
        fmt_line = next(line for line in html.splitlines() if line.startswith('const $=id=>') and 'fmt=d=>' in line)
        script = fmt_line + '\n' + html[start:html.index('// V54:', start)]
        start = html.index('function eventMoment(e,side)')
        script += html[start:html.index('function eventTime(', start)]
        script += """
const [rows,labels] = JSON.parse(process.argv[1]);
console.log(JSON.stringify(rows.map(r => {
  const e=translatedEvent(r,labels);
  return [e.name, eventMoment(e,'start'), eventMoment(e,'end')];
})));
"""
        rows = memo.reconcile(sample())[0][:3]
        # This old alias must never relabel the dated phase as the entire season.
        labels = {'wuwa': {memo.MATRIX_API: {'name': memo.MATRIX_OLD}}}
        completed = subprocess.run(['node', '-e', script, json.dumps([rows, labels])],
                                   cwd=ROOT, capture_output=True, check=True, text=True, timeout=15)
        rendered = json.loads(completed.stdout)
        self.assertEqual(rendered[0], [memo.MATRIX_PHASE, {'date': memo.MATRIX_START, 'time': '時刻未確認'},
                                      {'date': memo.MATRIX_END, 'time': '時刻未確認'}])
        for row, (_, name, _, _) in zip(rendered[1:], memo.BANNERS):
            self.assertEqual(row, [name, {'date': memo.BANNER_START, 'time': '時刻未確認'},
                                   {'date': memo.BANNER_END, 'time': '10:59 JST'}])


if __name__ == '__main__':
    unittest.main()
