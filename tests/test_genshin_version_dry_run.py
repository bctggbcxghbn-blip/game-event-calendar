import contextlib
import datetime as dt
import io
import json
import unittest
from unittest.mock import patch

from tools.discover_genshin_version import discover, main


NOW = '2026-12-17T11:47:00+00:00'
TODAY = dt.date(2026, 12, 17)


def release(version='7.3', day='2026-12-16', article_id=168359):
    return {
        'sTitle': f'Ver.{version}「検証用の固有名」正式リリース',
        'iInfoId': article_id,
        'dtStartTime': f'{day} 07:00:00',
        'sContent': f'<p>〓メンテナンス時間〓</p><p>{day.replace("-", "/")} 06:00 (UTC+8)からおよそ5時間</p>',
    }


def preview(day='2027/01/27'):
    return {
        'sTitle': 'Ver.7.4バージョンアップのお知らせ',
        'iInfoId': 167569,
        'sContent': f'{day} 06:00 (UTC+8)よりバージョンアップに伴うメンテナンスを実施いたします。',
    }


def fixture(*rows, detail=None):
    def fetch(operation, **params):
        if operation == 'getContentList':
            return {'list': list(rows)}
        return rows[0] if detail is None else detail
    return fetch


class GenshinDryRunTests(unittest.TestCase):
    def test_current_uses_release_not_preview_or_unrelated_date(self):
        row = release()
        row['sContent'] = '<p>特典期限 2026/12/01</p>' + row['sContent']
        report = discover(TODAY, NOW, fixture(row, preview()))
        self.assertEqual(report['status'], 'current_estimate')
        self.assertEqual(report['candidate']['version'], '7.3')
        self.assertEqual(report['candidate']['official_url'], 'https://genshin.hoyoverse.com/ja/news/detail/168359')
        self.assertEqual(report['candidate']['release_date'], '2026-12-16')
        self.assertIsNone(report['candidate']['effective_from'])
        self.assertEqual(report['next']['version'], '7.4')
        self.assertTrue(report['read_only'])
        self.assertFalse(report['changed'])

    def test_previews_and_future_release_only_are_not_current(self):
        report = discover(TODAY, NOW, fixture(preview(), release(day='2026-12-18')))
        self.assertIsNone(report['candidate'])

    def test_same_day_is_not_assumed_live(self):
        current = release()
        same_day = release(version='7.4', day='2026-12-17', article_id=168500)
        report = discover(TODAY, NOW, fixture(same_day, current))
        self.assertIsNone(report['candidate'])
        self.assertEqual(report['status'],'unverified')
        self.assertEqual(report['next']['status'],'availability_unconfirmed')
        self.assertEqual(report['next']['version'],'7.4')
        self.assertEqual(report['next']['scheduled_maintenance_start'],'2026-12-17T07:00:00+09:00')

    def test_mature_preview_without_confirmed_release_keeps_candidate_empty(self):
        report = discover(TODAY, NOW, fixture(release(), preview('2026/12/17')))
        self.assertIsNone(report['candidate'])
        self.assertIn('newer_update_without_confirmed_release', report['errors'])

    def test_mismatch_or_arbitrary_dates_do_not_qualify(self):
        row = release()
        for detail in (dict(row, iInfoId=168350), dict(row, sContent='2026/12/16')):
            with self.subTest(detail=detail):
                self.assertIsNone(discover(TODAY, NOW, fixture(row, detail=detail))['candidate'])

    def test_conflicting_release_records_do_not_qualify(self):
        report = discover(TODAY, NOW, fixture(release(), release(article_id=168360)))
        self.assertIsNone(report['candidate'])
        self.assertIn('conflicting_release_records', report['errors'])

    def test_network_error_is_read_only_and_unverified(self):
        def down(*args, **kwargs):
            raise OSError
        report = discover(TODAY, NOW, down)
        self.assertIsNone(report['candidate'])
        self.assertEqual(report['status'], 'unverified')
        self.assertTrue(report['read_only'])
        self.assertFalse(report['changed'])

    def test_cli_requires_dry_run_and_prints_json(self):
        with patch('tools.discover_genshin_version.discover', return_value={'read_only': True}):
            capture = io.StringIO()
            with contextlib.redirect_stdout(capture):
                main(['--dry-run'])
            self.assertEqual(json.loads(capture.getvalue()), {'read_only': True})
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main([])
