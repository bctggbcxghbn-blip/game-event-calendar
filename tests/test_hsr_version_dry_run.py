import datetime as dt
import unittest
from unittest.mock import patch

from tools.update_versions import (HSR_OFFICIAL_HOME, discover_hsr_dry_run,
                                   hsr_dry_run_from_candidates,
                                   parse_hsr_home_current)


def candidate(version, effective_from):
    return {'game': 'hsr', 'version': version, 'status': 'official',
            'official_url': f'https://hsr.hoyoverse.com/ja-jp/news/{version}',
            'checked_at': '2026-12-01T00:00:00+09:00',
            'effective_from': effective_from, 'region': 'JP'}


class HsrVersionDryRunTests(unittest.TestCase):
    def test_official_home_release_title_is_inferred_current(self):
        row = parse_hsr_home_current('<title>公式サイト Ver.4.7「いま、群星は笑いに包まれる」リリース！</title>', checked_at='2026-12-17')
        self.assertEqual(row['version'], '4.7')
        self.assertEqual(row['official_url'], HSR_OFFICIAL_HOME)
        self.assertEqual(row['confidence'], 'inferred_current')
        self.assertIsNone(row['effective_from'])

    def test_scheduled_home_title_is_rejected(self):
        self.assertIsNone(parse_hsr_home_current('<title>Ver.4.8「次」リリース予定</title>'))

    def test_home_title_with_unknown_wording_is_rejected(self):
        self.assertIsNone(parse_hsr_home_current('<title>Ver.4.8 最新PV公開</title>'))

    def test_listing_to_article_fetch_keeps_current_and_preview_separate(self):
        listing = '<a href="https://www.hoyolab.com/article/1">記事</a><a href="https://www.hoyolab.com/article/2">記事</a>'
        pages = {
            'https://www.hoyolab.com/article/1': '<p>日本語 Ver. 4.7 2026年12月1日</p>',
            'https://www.hoyolab.com/article/2': '<p>日本語 Ver. 4.8 2026年12月23日</p>',
        }

        class Response:
            def __init__(self, body): self.body = body
            def read(self): return self.body.encode('utf-8')

        def fake_open(request, timeout=0):
            url = request.full_url
            return Response(listing if url.endswith('honkai-star-rail') else pages[url])

        with patch('tools.update_versions.urlopen', side_effect=fake_open):
            result = discover_hsr_dry_run(today=dt.date(2026, 12, 17))
        self.assertEqual(result['status'], 'current')
        self.assertEqual(result['candidate']['version'], '4.7')
        self.assertEqual(result['next']['version'], '4.8')
        self.assertTrue(result['read_only'])
        self.assertFalse(result['changed'])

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
