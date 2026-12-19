"""Exercise the production V44->V43->V40 path with offline Wiki fixtures."""
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / 'games/wuwa/wuwa_wiki_auto_runner_v44.py'
YEAR = dt.date.today().year + 2
ORIGINAL = b'[{"id":"keep","game":"genshin","kind":"event"}]\n'


def row(phase, period, character='検証キャラ'):
    return (f'<tr><td>{phase}</td><td>{period}</td><td></td>'
            f'<td><a href="#">{character}</a></td><td></td><td>長刃・検証武器</td></tr>')


def v4_front(period, character='新キャラ'):
    return row('4.0前', period, character)


def run_runner(pages, apply=True):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        fixtures = root / 'fixtures'
        fixtures.mkdir()
        links = ''.join(f'<a href="/w-w/{v}">{v}</a>' for v in pages)
        for key, body in {'': links, '集音': links, **pages}.items():
            safe = re.sub(r'[^a-zA-Z0-9_.-]', '_', key) if key else 'index'
            digest = hashlib.sha256(key.encode()).hexdigest()[:12]
            (fixtures / f'{safe}-{digest}.html').write_text(f'<table>{body}</table>', encoding='utf-8')
        ev = root / 'events.json'
        ev.write_bytes(ORIGINAL)
        report_dir = root / 'report'
        args = [sys.executable, '-B', str(RUNNER), '--events', str(ev),
                '--fixture-dir', str(fixtures), '--cache-dir', str(root / 'cache'),
                '--report-dir', str(report_dir), '--no-next-probe', '--seed-version', 'Ver4.0']
        if apply:
            args.append('--apply')
        result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding='utf-8',
                                timeout=15)
        return (result, ev.read_bytes(),
                json.loads((report_dir / 'report.json').read_text(encoding='utf-8')))


class WuwaPendingDatesTests(unittest.TestCase):
    def test_both_actual_placeholder_forms_keep_last_good_data_and_report_hold(self):
        pages = {'Ver4.0': v4_front('2026/12/22<br>~<br>2027/01/') +
                 row('4.0後', '2027/01/ ～ 2027//', '後半キャラ')}
        result, events, report = run_runner(pages)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(events, ORIGINAL)
        self.assertNotIn('RUN_V40 Ver4.0', result.stdout)
        self.assertEqual(report['pending_dates'], [{'version': 'Ver4.0', 'phases': ['4.0前', '4.0後']}])
        self.assertEqual(report['status'], 'ok')
        self.assertIn('::warning', result.stdout)

    def test_a_ready_version_still_imports_without_inventing_any_dates(self):
        pages = {
            'Ver4.0': v4_front(f'{YEAR}/12/22 ~ {YEAR+1}/01/'),
            'Ver3.8': row('3.8後', f'{YEAR}/12/03 ~ {YEAR}/12/21', '前版キャラ'),
        }
        result, events, report = run_runner(pages)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('RUN_V40 Ver3.8', result.stdout)
        self.assertNotIn('RUN_V40 Ver4.0', result.stdout)
        self.assertEqual(report['versions_ready'], 1)
        decoded=json.loads(events)
        self.assertEqual(decoded[0],json.loads(ORIGINAL)[0])
        self.assertIn('前版キャラ', [item['name'] for item in decoded[1:]])
        self.assertNotIn('新キャラ', [item['name'] for item in decoded[1:]])
        dry, unchanged, _ = run_runner(pages, apply=False)
        self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
        self.assertEqual(unchanged, ORIGINAL)

    def test_real_malformed_or_reversed_dates_are_not_treated_as_unconfirmed(self):
        for period in (f'{YEAR}/02/30 ~ {YEAR}/03/', f'{YEAR}/01/05 ~ {YEAR}/13/',
                       f'{YEAR}/02/21 ~ {YEAR}/01/22', f'{YEAR}/02/10 ~ error'):
            with self.subTest(period=period):
                result, events, report = run_runner({
                    'Ver4.0': v4_front(f'{YEAR}/01/ ~ {YEAR}/02/') + row('4.0後',period),
                })
                self.assertEqual(result.returncode, 4, result.stdout + result.stderr)
                self.assertEqual(events, ORIGINAL)
                self.assertEqual(report['status'],'failed')
                self.assertEqual(report['pending_dates'], [])

    def test_complete_dates_resume_the_normal_import(self):
        result, events, report = run_runner({'Ver4.0': v4_front(f'{YEAR}/01/01 ~ {YEAR}/01/20')})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(report['pending_dates'], [])
        self.assertIn('新キャラ', [item['name'] for item in json.loads(events)[1:]])
