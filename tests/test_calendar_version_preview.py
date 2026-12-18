import datetime as dt
import io
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from tools import preview_calendar_versions as preview

NOW = dt.datetime(2026, 12, 18, 1, tzinfo=dt.timezone.utc)
SAVED = dict(version='4.7', version_kind='numeric', status='official', region='JP',
             official_url='https://hsr.hoyoverse.com/ja-jp/', checked_at='2026-12-01',
             effective_from='2026-12-01', expires_at=None)


def live(version='4.8', evidence_kind='explicit_official_effective_date'):
    return dict(game='hsr', status='current', read_only=True, changed=False,
                candidate=dict(version=version, official_url='https://hsr.hoyoverse.com/ja-jp/news/4048',
                               region='JP', effective_from='2026-12-17', evidence_kind=evidence_kind))


class PreviewTests(unittest.TestCase):
    def summary(self, report, saved=SAVED):
        return preview.summarize('hsr', saved, report, NOW)

    def test_valid_candidate_is_a_hypothetical_change_only(self):
        row = self.summary(live())
        self.assertEqual(row['decision'], 'preview_change')
        self.assertEqual(row['current_display'], 'Ver.4.7')
        self.assertEqual(row['display_if_applied'], 'Ver.4.8')
        self.assertEqual(SAVED['version'], '4.7')

    def test_preview_is_only_shown_as_next_announcement(self):
        result = live()
        result['status'] = 'scheduled'
        result['next'] = result['candidate']
        row = self.summary(result)
        self.assertEqual(row['decision'], 'keep')
        self.assertEqual(row['display_if_applied'], 'Ver.4.7')
        self.assertEqual(row['next_announcement']['version'], '4.8')
        self.assertIsNone(row['candidate'])

    def test_official_home_estimate_is_visible_but_not_applied(self):
        result = live()
        result['status'] = 'current_estimate'
        result['candidate']['effective_from'] = None
        row = self.summary(result, {})
        self.assertEqual(row['display_if_applied'], 'Ver.未確認')
        self.assertEqual(row['candidate_display'], 'Ver.4.8')
        self.assertEqual(row['reason'], 'current_unconfirmed')

    def test_generic_date_without_effective_date_proof_never_replaces(self):
        row = self.summary(live(evidence_kind=None))
        self.assertEqual(row['display_if_applied'], 'Ver.4.7')
        self.assertEqual(row['candidate_display'], 'Ver.4.8')
        self.assertEqual(row['reason'], 'current_unconfirmed')

    def test_timeout_and_maintenance_keep_the_display(self):
        for result in (None, dict(live(), status='maintenance'), dict(live(), errors=['timeout'])):
            with self.subTest(result=result):
                row = self.summary(result)
                self.assertEqual(row['display_if_applied'], 'Ver.4.7')
                self.assertIsNone(row['candidate'])

    def test_future_expired_and_invalid_dates_do_not_replace(self):
        for field, value, reason in [('effective_from', '2026-12-23', 'not_yet_effective'),
                                     ('expires_at', '2026-12-17', 'expired'),
                                     ('effective_from', 'not a date', 'invalid_candidate_dates')]:
            with self.subTest(field=field, value=value):
                result = live()
                result['candidate'][field] = value
                self.assertEqual(self.summary(result)['reason'], reason)

    def test_same_and_older_do_not_replace(self):
        self.assertEqual(self.summary(live('4.7.0'))['reason'], 'same_version')
        self.assertEqual(self.summary(live('4.6'))['reason'], 'older_candidate')

    def test_invalid_source_or_region_does_not_replace(self):
        for field, value, reason in [('official_url', 'https://hsr.hoyoverse.com.evil.example/ja-jp/',
                                      'invalid_candidate_source'),
                                     ('region', 'US', 'invalid_candidate'),
                                     ('status', 'preview', 'invalid_candidate')]:
            with self.subTest(field=field):
                result = live()
                result['candidate'][field] = value
                self.assertEqual(self.summary(result)['reason'], reason)

    def test_competing_dated_hsr_candidates_are_not_applied(self):
        result = live()
        result['candidates'] = [dict(result['candidate']), dict(result['candidate'], version='4.9')]
        self.assertEqual(self.summary(result)['reason'], 'source_error_or_conflict')

    def test_cli_never_writes_and_leaves_excluded_games_out(self):
        saved = {game: dict(SAVED) for game in (*preview.GAMES, 'arknights', 'endfield')}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'versions_ja.json'
            path.write_text(json.dumps(saved), encoding='utf-8')
            original = path.read_bytes()
            output = io.StringIO()
            with patch.object(preview, 'discover_all', return_value={'hsr': live('4.9')}), redirect_stdout(output):
                preview.main(['--dry-run', '--path', str(path)])
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(path.parent.iterdir()), [path])
        report = json.loads(output.getvalue())
        self.assertEqual(set(report['games']), set(preview.GAMES))
        self.assertTrue(report['read_only'])
        self.assertFalse(report['changed'])
        self.assertEqual(report['games']['hsr']['display_if_applied'], 'Ver.4.9')
