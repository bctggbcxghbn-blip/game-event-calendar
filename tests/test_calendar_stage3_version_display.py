import json
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
HTML = (ROOT / 'index.html').read_text(encoding='utf-8')


class VersionDisplayTests(unittest.TestCase):
    def test_version_file_has_all_games_and_strict_schema(self):
        data = json.loads((ROOT / 'versions_ja.json').read_text(encoding='utf-8'))
        self.assertEqual(set(data), {'genshin','wuwa','hsr','zzz','nte','arknights','endfield'})
        required = {'version', 'release_name', 'version_kind', 'status',
                    'official_url', 'checked_at', 'effective_from',
                    'expires_at', 'region'}
        for game, row in data.items():
            self.assertTrue(required <= set(row), game)
            self.assertIn(row['status'], {'official', 'scheduled',
                                          'released_candidate',
                                          'historical_candidate', 'unverified'})
            self.assertEqual(row['region'], 'JP')
            if row['status'] == 'unverified':
                self.assertIsNone(row['version'], game)
                self.assertIsNone(row['official_url'], game)
            else:
                self.assertIsInstance(row['official_url'], str, game)
                self.assertTrue(row['official_url'].startswith('https://'), game)
                self.assertIsNotNone(row['checked_at'], game)
            if row['version_kind'] == 'named_reference':
                self.assertEqual(game, 'endfield')
                self.assertIsInstance(row.get('reference_source'), str)
            if row['status'] in {'scheduled', 'released_candidate',
                                 'historical_candidate'}:
                self.assertTrue(row.get('release_name') or row.get('version'), game)

    def test_endfield_supports_named_release_diagnostics_without_auto_data(self):
        self.assertEqual(data := json.loads((ROOT / 'versions_ja.json').read_text(encoding='utf-8'))['endfield']['version_kind'], 'named')
        self.assertIn("row.status==='scheduled'", HTML)
        self.assertIn('公開告知・適用未確認', HTML)
        self.assertIn('公開予定', HTML)
        self.assertIn("row.status==='historical_candidate'", HTML)
        self.assertIn("row.version_kind==='named_reference'", HTML)
        self.assertIn('versionTitle', HTML)
        self.assertIn('reference_source', HTML)

    def test_safe_version_loading_and_fallback_exist(self):
        self.assertIn('async function loadVersions()', HTML)
        self.assertIn("row.status!=='official'", HTML)
        self.assertIn("'Ver.未確認'", HTML)
        self.assertIn("catch(e){console.warn('Version data unavailable',e)}", HTML)

    def test_version_validity_requires_dates_url_and_jp_region(self):
        self.assertIn('row.checked_at', HTML)
        self.assertIn('row.effective_from', HTML)
        self.assertIn("row.region==='JP'", HTML)
        self.assertIn('expires_at', HTML)

    def test_existing_display_features_remain(self):
        for token in ('hiddenEvents', 'enabledGames', 'enabledTypes', 'days===31', 'light=!light', 'border-width:3px'):
            self.assertIn(token, HTML)


if __name__ == '__main__':
    unittest.main()
