import datetime as dt
import unittest

from tools.update_versions import hsr_dry_run_from_candidates


def candidate(version, effective_from):
    return {'game': 'hsr', 'version': version, 'status': 'official',
            'official_url': f'https://hsr.hoyoverse.com/ja-jp/news/{version}',
            'checked_at': '2026-12-01T00:00:00+09:00',
            'effective_from': effective_from, 'region': 'JP'}


class HsrVersionDryRunTests(unittest.TestCase):
    def test_current_version_is_selected_not_future_preview(self):
        result = hsr_dry_run_from_candidates(
            [candidate('4.0', '2026-12-20'), candidate('3.8', '2026-11-19')],
            existing={'version': '3.7'}, today=dt.date(2026, 12, 1))
        self.assertEqual(result['status'], 'current')
        self.assertEqual(result['candidate']['version'], '3.8')
        self.assertEqual(result['next']['version'], '4.0')
        self.assertFalse(result['changed'])
        self.assertTrue(result['read_only'])

    def test_next_version_only_is_scheduled(self):
        result = hsr_dry_run_from_candidates(
            [candidate('4.0', '2026-12-20')], today=dt.date(2026, 12, 1))
        self.assertEqual(result['status'], 'scheduled')
        self.assertIsNone(result['candidate'])
        self.assertEqual(result['next']['version'], '4.0')

    def test_unverified_keeps_existing_value(self):
        existing = {'version': '3.8'}
        result = hsr_dry_run_from_candidates([], existing=existing, today=dt.date(2026, 12, 1))
        self.assertEqual(result['status'], 'unverified')
        self.assertIsNone(result['candidate'])
        self.assertEqual(result['existing'], existing)
        self.assertFalse(result['changed'])


if __name__ == '__main__':
    unittest.main()
