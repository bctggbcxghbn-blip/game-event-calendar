import datetime as dt
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from urllib.error import HTTPError

from games.wuwa import wiki_rate_limit as rate
from games.wuwa import wuwa_challenge_import_v22 as challenge
from games.wuwa import wuwa_wiki_auto_runner_v43 as wiki
from games.wuwa import wuwa_wiki_auto_runner_v44 as report
from tools import calendar_source_health as health

ROOT = Path(__file__).resolve().parents[1]


class WikiCooldownTests(unittest.TestCase):
    def test_retry_after_date_seconds_missing(self):
        now = dt.datetime(2026, 12, 26, tzinfo=dt.timezone.utc)
        for value, hours, reason in (('86400', 24, 'retry_after'),
                                      ('Sat, 26 Dec 2026 09:00:00 GMT', 9, 'retry_after'),
                                      ('10', 6, 'retry_after'),
                                      (None, 6, 'default'),
                                      ('invalid', 6, 'default')):
            with self.subTest(value=value):
                self.assertEqual(rate._deadline(value, now),
                                 (now + dt.timedelta(hours=hours), reason))

    def test_challenge_429_blocks_other_reader_without_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            failure = HTTPError('https://wikiwiki.jp/w-w/', 429, 'Too Many Requests',
                                {'Retry-After': '86400'}, None)
            with mock.patch.object(rate, 'CACHE_DIR', cache), \
                 mock.patch.object(challenge.urllib.request, 'urlopen', side_effect=failure) as req:
                with self.assertRaisesRegex(rate.WikiRateLimited, 'HTTP_429'):
                    challenge.extract(*challenge.SOURCES[0])
                with self.assertRaisesRegex(rate.WikiRateLimited, 'cooldown'):
                    challenge.extract(*challenge.SOURCES[1])
                with self.assertRaisesRegex(rate.WikiRateLimited, 'cooldown'):
                    wiki.fetch('', cache, 6)
                self.assertEqual(req.call_count, 1)

    def test_expired_or_invalid_marker_allows_next_attempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            now = dt.datetime(2026, 12, 26, tzinfo=dt.timezone.utc)
            with self.assertRaisesRegex(rate.WikiRateLimited, 'observed'):
                rate.observe(cache, '', {}, now=now)
            with self.assertRaisesRegex(rate.WikiRateLimited, 'cooldown'):
                rate.check(cache, '', now + dt.timedelta(hours=5))
            rate.check(cache, '', now + dt.timedelta(hours=6))
            (cache / rate.RECORD).write_text('{"schema":5}', encoding='utf8')
            rate.check(cache, '', now)

    def test_report_distinguishes_actual_response_and_cooldown(self):
        log = ('RATE_LIMIT HTTP_429 page=Ver4.0 state=cooldown '
               'retry_at=2026-12-26T09:00:00+00:00 wait_reason=retry_after\n'
               'STOP INDEX_ERROR HTTP_429 NO_WRITES\n')
        r = report.parse_log(log, 3)
        self.assertEqual(r['rate_limit_details'][0]['state'], 'cooldown')
        self.assertEqual(r['rate_limit_details'][0]['retry_at'], '2026-12-26T09:00:00+00:00')
        self.assertIn('通信を省略', report.markdown(r))

    def test_actual_health_v46_production_entry_under_cooldown(self):
        # Use real V43/V44/V46 from a disposable repo. Existing official
        # updates survive; a later WuWa source can run; no network should occur.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            games = root / 'games/wuwa'
            games.mkdir(parents=True)
            for file in ('wiki_rate_limit.py', 'wuwa_wiki_runner_v46.py',
                         'wuwa_wiki_auto_runner_v44.py', 'wuwa_wiki_auto_runner_v43.py',
                         'wuwa_wiki_merge_preview_v35.py', 'wuwa_wiki_gacha_import_v40.py'):
                shutil.copy2(ROOT / 'games/wuwa' / file, games / file)
            for name in health.FILES:
                (root / name).write_text('[]' if name == 'events.json' else '{}')
            state = root / 'source.json'
            health.init(root, state)
            official = [{'id': 'official', 'game': 'wuwa', 'name': 'official',
                         'start': '2026-12-26', 'end': '2026-12-29'}]
            (root / 'events.json').write_text(json.dumps(official))
            with self.assertRaises(rate.WikiRateLimited):
                rate.observe(root / rate.CACHE_DIR, 'challenge', {'Retry-After':'86400'})
            self.assertTrue(health.run_source(root, state, 'wuwa',
                            [sys.executable, str(games / 'wuwa_wiki_runner_v46.py'), '--apply']))
            self.assertTrue(health.run_source(root, state, 'wuwa',
                            [sys.executable, '-c', "from pathlib import Path; Path('later').touch()"]))
            health.freeze_failed_games(root, state)
            self.assertEqual(json.loads((root / 'events.json').read_text()), official)
            self.assertTrue((root / 'later').exists())
            self.assertEqual(json.loads((root / 'update_status.json').read_text()),
                             {'schema':1, 'stopped_games':[], 'wiki_stopped_games':['wuwa']})
            details = json.loads((root / '.reports/wuwa-v44/report.json').read_text())['rate_limit_details']
            self.assertEqual(details[0]['state'], 'cooldown')


if __name__ == '__main__':
    unittest.main()
