import datetime as dt
import unittest

from tools.discover_wuwa_version import JST, discover


def title(version):
    return f'『鳴潮』Ver.{version} メンテナンスのお知らせ'


def fixture(launch_day=12, next_body=None):
    def row(aid, heading, published):
        return {'articleId': aid, 'articleTitle': heading, 'startTime': f'2026-{published} 00:00:00'}

    current = row(5716, title('3.8'), '11-10')
    upcoming = row(5928, title('4.0'), '12-16')
    launch = row(5747, f'Ver.3.8「テスト」が、11月{launch_day}日に配信開始！', '11-09')
    preview = row(5889, 'Ver.4.0 予告番組', '12-10')

    def body(month, day):
        return (
            '<p>事前ダウンロード：2026年10月1日</p>'
            f'<p>メンテナンス日時：2026年{month}月{day}日04:00 ~ '
            f'2026年{month}月{day}日11:00（UTC+8）</p>'
        )

    return {
        'MainMenu.json': {'article': [current, upcoming, upcoming, launch, preview]},
        'article/5716.json': dict(current, articleContent=body(11, 12)),
        'article/5928.json': dict(upcoming, articleContent=body(12, 22) if next_body is None else next_body),
    }


class WuWaDryRunTests(unittest.TestCase):
    def test_current_and_next_with_separate_date_evidence(self):
        result = discover(dt.datetime(2026, 12, 17, 20, tzinfo=JST), fixture().__getitem__)
        self.assertEqual(result['status'], 'current_estimate')
        self.assertEqual(result['candidate']['version'], '3.8')
        self.assertTrue(result['candidate']['launch_evidence_url'].endswith('/5747'))
        self.assertEqual(result['candidate']['release_name'],'テスト')
        self.assertIsNone(result['candidate']['effective_from'])
        self.assertEqual(result['next']['version'], '4.0')
        self.assertEqual(result['next']['scheduled_maintenance_end'], '2026-12-22T12:00:00+09:00')
        self.assertTrue(result['read_only'])
        self.assertFalse(result['changed'])

    def test_maintenance_and_same_day_unconfirmed(self):
        for hour, status in ((10, 'maintenance'), (14, 'undetermined')):
            with self.subTest(hour=hour):
                result = discover(dt.datetime(2026, 12, 22, hour, tzinfo=JST), fixture().__getitem__)
                self.assertEqual(result['status'], status)
                self.assertIsNone(result['candidate'])
                self.assertEqual(result['next']['version'], '4.0')

    def test_missing_schedule_does_not_fall_back_to_older_version(self):
        result = discover(dt.datetime(2026, 12, 17, 20, tzinfo=JST),
                          fixture(next_body='日付なし').__getitem__)
        self.assertIsNone(result['candidate'])
        self.assertIn('maintenance range', result['errors'][0])

    def test_conflicting_launch_date_is_rejected(self):
        result = discover(dt.datetime(2026, 12, 17, 20, tzinfo=JST), fixture(launch_day=13).__getitem__)
        self.assertIsNone(result['candidate'])
        self.assertIn('conflicts', result['errors'][0])

    def test_article_identity_mismatch_is_rejected(self):
        data = fixture()
        data['article/5716.json']['articleId'] = 9999
        result = discover(dt.datetime(2026, 12, 17, 20, tzinfo=JST), data.__getitem__)
        self.assertIsNone(result['candidate'])
        self.assertIn('identity', result['errors'][0])
