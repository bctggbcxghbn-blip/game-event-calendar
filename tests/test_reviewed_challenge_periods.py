import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools.reconcile_challenge_periods import (
    HSR_NOTICE, HSR_PERIODS, WUWA_ID, WUWA_NOTICE, WUWA_WIKI, activity_id, reconcile,
)

ROOT = Path(__file__).resolve().parents[1]


def sample():
    result = [
        dict(id=activity_id(original, start), game='hsr', name=original,
             start=start, end=end, kind='イベント')
        for _, original, start, end in HSR_PERIODS
    ]
    result.append(dict(id=WUWA_ID, game='wuwa', name='終焉マトリクス', kind='challenge',
                       start='2026-11-19', end='2026-12-22', time_zone='unverified (wiki)',
                       official_url=WUWA_WIKI))
    result.append(dict(id='tower', game='wuwa', name='逆境深塔', kind='challenge',
                       start='2026-12-07', end='2027-01-04', time_zone='unverified (wiki)'))
    result.append(dict(id='unrelated', game='arknights', name='混沌の記憶', kind='challenge',
                       start='2026-12-14', end='2027-01-25'))
    return result


class ReviewedChallengeTests(unittest.TestCase):
    def test_precise_once_and_keeps_original_data(self):
        rows = sample()
        before = json.dumps(rows)
        after, _ = reconcile(rows)
        self.assertEqual(json.dumps(rows), before)
        self.assertEqual([r['id'] for r in after], [r['id'] for r in rows])
        for row, (name, original, start, end) in zip(after, HSR_PERIODS):
            self.assertEqual((row['name'], row['original_name']), (name, original))
            self.assertEqual((row['start'], row['end']), (start, end))
            self.assertEqual(row['kind'], 'チャレンジ')
            self.assertEqual((row['start_time'], row['end_time']), ('05:00', '04:59'))
            self.assertEqual(row['time_zone'], 'Asia/Tokyo')
            self.assertEqual(row['url'], HSR_NOTICE)
        matrix = after[3]
        self.assertEqual(matrix['end_time'], '04:59')
        self.assertNotIn('start_time', matrix)
        self.assertIn('未確認', matrix['start_label'])
        self.assertEqual(matrix['url'], WUWA_NOTICE)
        self.assertNotIn('reward_deadline', matrix)
        self.assertEqual(after[4:], rows[4:])
        self.assertEqual(reconcile(after)[0], after)

    def test_missing_and_ambiguous_matches_never_add_or_replace(self):
        self.assertEqual(reconcile([])[0], [])
        rows = sample()
        rows += [dict(rows[0], id='other-feed')]
        result, _ = reconcile(rows)
        self.assertEqual(result[0], rows[0])
        self.assertEqual(result[-1], rows[-1])

    def test_competing_time_or_source_stays_untouched(self):
        for info in [{'end_time': '04:00'}, {'official_url': 'https://example.com/news/new'},
                     {'start_time_zone': 'UTC'}, {'start_label': 'アップデート後'}]:
            with self.subTest(info=info):
                rows = sample()
                rows[0].update(info)
                self.assertEqual(reconcile(rows)[0][0], rows[0])
        rows = sample()
        rows[3]['end_time'] = '03:00'
        self.assertEqual(reconcile(rows)[0][3], rows[3])

    def test_cli_preview_and_apply_on_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'events.json'
            path.write_text(json.dumps(sample()), encoding='utf-8')
            orig = path.read_bytes()
            cmd = [sys.executable, '-B', '-m', 'tools.reconcile_challenge_periods',
                   '--events', str(path)]
            result = subprocess.run(cmd, check=True, cwd=ROOT, capture_output=True)
            self.assertIn(b'mode=preview; changes=4', result.stdout)
            self.assertEqual(path.read_bytes(), orig)
            subprocess.run(cmd + ['--apply'], check=True, cwd=ROOT, capture_output=True)
            self.assertEqual(json.loads(path.read_bytes()), reconcile(sample())[0])
