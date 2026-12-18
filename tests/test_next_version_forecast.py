import datetime as dt
import unittest

from tools import preview_calendar_versions as preview


NOW = dt.datetime(2026, 12, 18, 2, tzinfo=dt.timezone.utc)
WUWA = dict(version='4.0', region='JP',
            official_url='https://wutheringwaves.kurogames.com/jp/main/news/detail/5928',
            scheduled_maintenance_start='2026-12-22T04:00:00+08:00',
            scheduled_maintenance_end='2026-12-22T11:00:00+08:00')


class ForecastTests(unittest.TestCase):
    def row(self, upcoming, now=NOW, **kwargs):
        result = dict(game='wuwa', status='current_estimate', read_only=True, changed=False,
                      next=upcoming, **kwargs)
        return preview.summarize('wuwa', {}, result, now)

    def test_maintenance_is_predicted_in_jst_only_for_next_version(self):
        row = self.row(WUWA)
        self.assertEqual(row['next_announcement']['display'], '開催予定｜12/22 12:00ごろ（予測・日本時間）')
        self.assertEqual(row['next_announcement']['predicted_start'], '2026-12-22T12:00:00+09:00')
        self.assertIsNone(row['next_announcement']['scheduled_start'])
        self.assertEqual(row['decision'], 'keep')
        self.assertIsNone(self.row(WUWA, candidate={'version': '4.0'})['next_announcement'])

    def test_explicit_official_clock_supersedes_estimate(self):
        row = self.row(dict(WUWA, effective_from='2026-12-22T12:30:00+09:00',
                            evidence_kind='explicit_official_effective_date'))
        self.assertEqual(row['next_announcement']['display'], '開催予定｜12/22 12:30（公式予定・日本時間）')
        self.assertIsNone(row['next_announcement']['predicted_start'])

    def test_no_prediction_without_unambiguous_zone_and_date(self):
        for update in ({'scheduled_maintenance_end': '2026-12-22T11:00:00'},
                       {'announced_release_date': '2026-12-23'}):
            with self.subTest(update=update):
                row = self.row(dict(WUWA, **update))
                self.assertIn('時刻未定', row['next_announcement']['display'])
                self.assertIsNone(row['next_announcement']['predicted_start'])

    def test_elapsed_forecast_does_not_activate_version(self):
        now = dt.datetime(2026, 12, 22, 4, tzinfo=dt.timezone.utc)
        row = self.row(WUWA, now)
        self.assertEqual(row['next_announcement']['display'], '開催確認待ち｜12/22')
        self.assertEqual(row['decision'], 'keep')

    def test_untrusted_or_conflicting_sources_are_not_shown(self):
        self.assertIsNone(self.row(dict(WUWA, region='US'))['next_announcement'])
        self.assertIsNone(self.row(WUWA, errors=['conflict'])['next_announcement'])

    def test_reviewed_hsr_date_only_fallback_expires_and_html_shows_it(self):
        result = dict(game='hsr', read_only=True, changed=False, status='current_estimate',
                      candidate={'version': '4.7'})
        row = preview.summarize('hsr', {}, result, NOW)
        self.assertEqual(row['next_announcement']['display'], '開催予定｜12/23 時刻未定')
        self.assertIn('スタレ Ver.4.8', preview.html_preview({'games': {'hsr': row}}))
        later = NOW + dt.timedelta(days=6)
        self.assertIsNone(preview.summarize('hsr', {}, result, later)['next_announcement'])


if __name__ == '__main__':
    unittest.main()
