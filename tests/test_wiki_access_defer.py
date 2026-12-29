"""Offline regression for 403/429: real production entries and narrow no-write defers."""
import datetime as dt
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from urllib.error import HTTPError

from games.hsr import wiki_hsr_import as hsr_events, wiki_hsr_gacha as hsr_gacha
from games.wuwa import wiki_rate_limit as rate
from games.wuwa import wuwa_challenge_import_v22 as challenge
from games.wuwa import wuwa_wiki_auto_runner_v43 as v43
from games.wuwa import wuwa_wiki_auto_runner_v44 as v44
from games.wuwa import wuwa_wiki_runner_v46 as v46
from tools import calendar_source_health as health

ROOT = Path(__file__).resolve().parents[1]


def forbidden(url, code=403):
    return HTTPError(url, code, 'fixture', {}, None)


class WikiAccessDeferTests(unittest.TestCase):
    def test_wuwa_403_observed_then_cooldown_and_24h_minimum(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            now = dt.datetime(2026, 12, 26, tzinfo=dt.timezone.utc)
            with mock.patch.object(rate, 'CACHE_DIR', cache), mock.patch.object(rate, 'clock', return_value=now), \
                 mock.patch.object(challenge.urllib.request, 'urlopen', side_effect=forbidden(challenge.SOURCES[0][1])) as fetch:
                with self.assertRaisesRegex(rate.WikiRateLimited, 'HTTP_403: observed'):
                    challenge.extract(*challenge.SOURCES[0])
                with self.assertRaisesRegex(rate.WikiRateLimited, 'HTTP_403: cooldown'):
                    v43.fetch('', cache, 6)
                self.assertEqual(fetch.call_count, 1)
                with self.assertRaisesRegex(rate.WikiRateLimited, 'cooldown'):
                    rate.check(cache, '', now + dt.timedelta(hours=23))
                rate.check(cache, '', now + dt.timedelta(hours=24))

    def test_wuwa_version_fetch_actual_403_is_nonretrying(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(v43.urllib.request, 'urlopen',
                side_effect=forbidden(v43.BASE)) as fetch, mock.patch.object(v43.time, 'sleep') as sleep:
            with self.assertRaisesRegex(rate.WikiRateLimited, 'HTTP_403'):
                v43.fetch('', Path(tmp), 6)
            self.assertEqual(fetch.call_count, 1)
            sleep.assert_not_called()

    def test_403_report_does_not_masquerade_as_429(self):
        log = ('RATE_LIMIT HTTP_403 page=Ver4.0 state=observed '
               'retry_at=2026-12-27T00:00:00+00:00 wait_reason=default\n'
               'STOP INDEX_ERROR HTTP_403 NO_WRITES\n')
        report = v44.parse_log(log, 3)
        self.assertEqual(report['forbidden_count'], 1)
        self.assertEqual(report['rate_limits'], 0)
        self.assertEqual(report['rate_limit_details'][0]['http_status'], 403)
        self.assertTrue(v46.safe_rate_limit_abort(3, report, log))
        self.assertFalse(v46.safe_rate_limit_abort(3, report, log.replace('NO_WRITES', 'WRITES')))

    def test_both_hsr_readers_actual_403_429_no_writes(self):
        for code in (403, 429):
            for first, second in ((hsr_events, hsr_gacha), (hsr_gacha, hsr_events)):
                with self.subTest(code=code, first=first), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    data = root / 'events.json'
                    data.write_text('[{"id":"old"}]', encoding='utf8')
                    before = data.read_bytes()
                    cache = root / 'hsr-cache'
                    with mock.patch.object(first, 'ROOT', root), mock.patch.object(second, 'ROOT', root), mock.patch.object(first, 'WIKI_CACHE', cache), mock.patch.object(second, 'WIKI_CACHE', cache), \
                         mock.patch.object(first, 'urlopen', side_effect=forbidden(first.URL, code)) as fetch, \
                         mock.patch.object(second, 'urlopen') as later:
                        self.assertEqual(first.main(), 75)
                        self.assertEqual(second.main(), 75)
                        fetch.assert_called_once()
                        later.assert_not_called()
                    self.assertEqual(data.read_bytes(), before)

    def test_hsr_other_http_errors_fail_closed(self):
        for module in (hsr_events, hsr_gacha):
            for code in (401, 404, 500):
                with self.subTest(module=module, code=code), tempfile.TemporaryDirectory() as tmp, \
                     mock.patch.object(module, 'WIKI_CACHE', Path(tmp)), \
                     mock.patch.object(module, 'urlopen', side_effect=forbidden(module.URL, code)):
                    with self.assertRaises(HTTPError):
                        module.main()
                    self.assertFalse((Path(tmp) / rate.RECORD).exists())

    def test_real_workflow_sources_continue_after_both_wiki_403s(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ('games/hsr', 'games/wuwa'):
                (root / folder).mkdir(parents=True)
            for file in ('wiki_rate_limit.py', 'wuwa_auto_runner_v23.py', 'wuwa_challenge_import_v22.py',
                         'wuwa_wiki_runner_v46.py', 'wuwa_wiki_auto_runner_v44.py', 'wuwa_wiki_auto_runner_v43.py',
                         'wuwa_wiki_merge_preview_v35.py', 'wuwa_wiki_gacha_import_v40.py'):
                shutil.copy2(ROOT / 'games/wuwa' / file, root / 'games/wuwa' / file)
            for file in ('wiki_hsr_import.py', 'wiki_hsr_gacha.py'):
                shutil.copy2(ROOT / 'games/hsr' / file, root / 'games/hsr' / file)
            shutil.copy2(ROOT / 'event_dates.py', root / 'event_dates.py')
            # Fixture official entry points append an event before actual V22 executes.
            official = {'id':'wuwa-new', 'game':'wuwa', 'name':'confirmed', 'start':'2026-12-26', 'end':'2027-01-14'}
            for name in ('wuwa_safe_import_v14.py','wuwa_gacha_import_v17.py',
                         'wuwa_server_date_import_v20.py','wuwa_safe_import_v13.py','wuwa_server_date_preview_v19.py'):
                (root/'games/wuwa'/name).write_text(
                    'import json\nfrom pathlib import Path\np=Path("events.json")\n'
                    f'rows=json.loads(p.read_text());rows.append({official!r});p.write_text(json.dumps(rows))\n'
                    if name=='wuwa_safe_import_v14.py' else 'pass\n', encoding='utf8')
            rows = [{'id':'wiki-old-'+g, 'game':g, 'name':'previous wiki', 'start':'2026-12-25', 'end':'2027-01-01'}
                    for g in ('hsr','wuwa')]
            (root/'events.json').write_text(json.dumps(rows),encoding='utf8')
            for name in health.FILES[1:]:
                (root/name).write_text('{}',encoding='utf8')
            state = root/'state.json'
            health.init(root,state)
            # Seed actual 403 cooldown records, exactly as both fetchers would on a rejection.
            for cache in (root/rate.CACHE_DIR, root/'.cache/hsr-wiki'):
                with self.assertRaises(rate.WikiRateLimited):
                    rate.observe(cache,'fixture',{},code=403)
            def run(game, file, *args):
                return health.run_source(root,state,game,[sys.executable,str(root/'games'/game/file),*args])
            self.assertTrue(run('wuwa','wuwa_auto_runner_v23.py','--apply'))
            self.assertTrue(run('wuwa','wuwa_wiki_runner_v46.py','--apply'))
            self.assertTrue(run('hsr','wiki_hsr_import.py','--wiki-only'))
            self.assertTrue(run('hsr','wiki_hsr_import.py','--official-only'))
            self.assertTrue(run('hsr','wiki_hsr_gacha.py'))
            self.assertTrue(health.run_source(root,state,'hsr',[sys.executable,'-c',
                "from pathlib import Path;Path('official-hsr-ran').touch()"]))
            (root/'versions_ja.json').write_text('{"wuwa":{"version":"4.0"},"hsr":{"version":"4.8"}}')
            health.freeze_failed_games(root,state)
            self.assertTrue((root/'official-hsr-ran').exists())
            self.assertEqual(json.loads((root/'events.json').read_text()),rows+[official])
            self.assertEqual(json.loads((root/'versions_ja.json').read_text()),
                             {'wuwa':{'version':'4.0'},'hsr':{'version':'4.8'}})
            self.assertEqual(json.loads((root/'update_status.json').read_text()),
                             {'schema':1,'stopped_games':[],'wiki_stopped_games':['hsr','wuwa']})

    def test_hsr_defer_rejected_if_writes_or_unapproved_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); state=root/'state.json'
            for name in health.FILES:
                (root/name).write_text('[]' if name=='events.json' else '{}')
            scripts=root/'games/hsr'; scripts.mkdir(parents=True)
            allowed=scripts/'wiki_hsr_gacha.py'
            allowed.write_text("from pathlib import Path;Path('events.json').write_text('[1]');raise SystemExit(75)")
            health.init(root,state)
            self.assertFalse(health.run_source(root,state,'hsr',[sys.executable,str(allowed)]))
            self.assertEqual((root/'events.json').read_text(),'[]')
            health.init(root,state)
            wrong=scripts/'hsr_maintenance_import.py'
            wrong.write_text('raise SystemExit(75)')
            self.assertFalse(health.run_source(root,state,'hsr',[sys.executable,str(wrong)]))

if __name__ == '__main__':
    unittest.main()
