from datetime import datetime, timedelta
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.discover_zzz_version import JST, corroborate_release
from tools import reconcile_calendar_versions as sync
from tools.preview_calendar_versions import GAMES

NOW = datetime(2026, 12, 18, 13, tzinfo=JST)
SOURCES = ('https://zenless.hoyoverse.com/ja-jp/news/167562',
           'https://store.steampowered.com/news/app/4162040/view/667252863011917055?l=japanese')
BASE = dict(version=None, version_kind='numeric', region='JP', status='unverified')
PUBLISHER = {'game': 'zzz', 'read_only': True, 'changed': False, 'status': 'current_estimate',
             'candidate': dict(version='3.4', release_name='テスト版', region='JP',
                               release_date='2026-12-02', expires_at='2027-01-13T07:00:00+09:00',
                               source_url=SOURCES[1], playable_from=None)}
LISTING = dict(iInfoId=167562, sChanId=['295'], sTitle='テスト版｜Ver.3.4最新情報一覧（前半）',
               dtStartTime='2026-12-02 11:00:00')
DETAIL = dict(LISTING, sContent='<p>プロキシの皆様、Ver.3.4がついに開幕しました！</p>')


def evidence(rows=(LISTING,), detail=DETAIL, now=NOW):
    return corroborate_release(PUBLISHER, now, lambda id=None: {'list': list(rows)} if id is None else detail)


class ReconcileTests(unittest.TestCase):
    def saved(self):
        return {**{g: dict(BASE) for g in GAMES}, 'arknights': dict(BASE),
                'endfield': dict(version='1.7', version_kind='named_reference')}

    def test_confirmed_candidate_changes_only_zzz(self):
        outcome = evidence()
        self.assertEqual(outcome['status'], 'current')
        self.assertNotIn('availability_confirmed_at', PUBLISHER['candidate'])
        proposed, report = sync.reconcile(self.saved(), {'zzz': outcome}, NOW)
        self.assertTrue(report['would_change'])
        self.assertEqual(report['games']['zzz']['decision'], 'eligible')
        self.assertEqual(proposed['zzz']['evidence_urls'], list(SOURCES))
        self.assertEqual(proposed['zzz']['effective_from'], NOW.isoformat())
        self.assertIsNone(proposed['zzz']['playable_from'])
        self.assertEqual({k for k in proposed if self.saved()[k] != proposed[k]}, {'zzz'})

    def test_competing_future_wrong_language_or_article_fails_closed(self):
        for rows, detail, now in (
            ((), DETAIL, NOW),
            ((LISTING, dict(LISTING, iInfoId=167563)), DETAIL, NOW),
            ((LISTING,), dict(DETAIL, sContent='<p>プロキシの皆様、Ver.3.4が開幕予定です！</p>'), NOW),
            ((LISTING,), dict(DETAIL, sContent='<p>Ver.3.4のお知らせ</p><p>プロキシの皆様、Ver.3.4が開幕しました！</p>'), NOW),
            ((LISTING,), dict(DETAIL, iInfoId=167563), NOW),
            ((LISTING,), dict(DETAIL, sChanId=['other']), NOW),
            ((LISTING,), DETAIL, datetime(2026, 12, 2, 19, tzinfo=JST)),
            ((LISTING, dict(LISTING, iInfoId=167563, dtStartTime='2026-12-15 11:00:00')), DETAIL, NOW),
        ):
            with self.subTest(rows=rows, detail=detail, now=now):
                out = evidence(rows=rows, detail=detail, now=now)
                self.assertEqual(out['status'], 'current_estimate')
                self.assertEqual(sync.reconcile(self.saved(), {'zzz': out}, NOW)[0], self.saved())

    def test_forecast_expired_stale_older_manual_wrong_source_or_error_held(self):
        out = evidence()
        for change in (
            {'status': 'scheduled'}, {'status': 'current_estimate'}, {'errors': ['conflict']},
            {'candidate': dict(out['candidate'], expires_at=NOW.isoformat())},
            {'candidate': dict(out['candidate'], availability_confirmed_at=(NOW-timedelta(hours=1)).isoformat())},
            {'candidate': dict(out['candidate'], official_url='https://zenless.hoyoverse.com.evil.invalid/ja-jp/news/167562')},
            {'candidate': dict(out['candidate'], evidence_kind='explicit_official_effective_date')},
        ):
            with self.subTest(change=change):
                proposed, report = sync.reconcile(self.saved(), {'zzz': dict(out, **change)}, NOW)
                self.assertEqual(proposed, self.saved())
                self.assertFalse(report['would_change'])
        for override in (dict(manual_override=True), dict(version='4.0', status='official'),
                         dict(version='3.4', status='official'), dict(version_kind='named')):
            old = self.saved()
            old['zzz'].update(override)
            self.assertEqual(sync.reconcile(old, {'zzz': out}, NOW)[0], old)

    def test_cli_dry_run_preserves_file_and_apply_is_idempotent(self):
        saved = self.saved()
        initial = json.dumps(saved).encode()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'versions_ja.json'
            path.write_bytes(initial)
            for index, mode in enumerate(('--dry-run', '--apply', '--apply')):
                with patch('sys.stdout', new_callable=StringIO) as buf:
                    self.assertEqual(sync.main(['--path', str(path), mode],
                                               discover=lambda now: {'zzz': evidence(now=now)}, now=NOW), 0)
                    report = json.loads(buf.getvalue())
                if mode == '--dry-run':
                    self.assertEqual(path.read_bytes(), initial)
                    self.assertTrue(report['read_only'])
                else:
                    result = json.loads(path.read_text())
                    self.assertEqual({k for k in result if saved[k] != result[k]}, {'zzz'})
                    self.assertEqual(result['zzz']['version'], '3.4')
                self.assertEqual(report['changed'], index == 1)
                self.assertEqual(report['would_change'], index < 2)
