import json
import pathlib
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
HTML = (ROOT / 'index.html').read_text(encoding='utf-8')


class VersionDisplayTests(unittest.TestCase):
    def test_version_file_has_all_games_and_strict_schema(self):
        data = json.loads((ROOT / 'versions_ja.json').read_text(encoding='utf-8'))
        self.assertEqual(set(data), {'genshin','wuwa','hsr','zzz','nte','arknights','endfield', 'silverpalace'})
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
        node = shutil.which('node')
        if node is None:
            self.skipTest('Node unavailable; version display regression needs Node')

        # Keep the display cases independent of the periodically updated live JSON.
        fixture = {
            'version': None,
            'release_name': 'エンドフィールドのテスト用固有名',
            'version_kind': 'named',
            'status': 'released_candidate',
            'official_url': 'https://endfield.gryphline.com/ja-jp/news/7011',
            'checked_at': '2026-12-01T00:00:00Z',
            'effective_from': None,
            'expires_at': None,
            'region': 'JP',
        }
        source = 'https://bannerhistory.app/ja/endfield-pickup-formula'
        reference = dict(fixture, version_kind='named_reference', version='1.7')
        rows = [
            fixture,
            dict(fixture, status='scheduled', announced_release_date='2026-12-20'),
            dict(reference, reference_source=source),
            reference,
        ]

        start = HTML.index('function validVersion(row)')
        end = HTML.index('if(document.createElement', start)
        script = HTML[start:end] + """
Date.now = () => Date.parse('2026-12-17T00:00:00Z');
const rows = JSON.parse(process.argv[1]);
console.log(JSON.stringify(rows.map(row => ({
  valid: validVersion(row),
  label: versionLabel(row),
  title: versionTitle(row),
}))));
"""
        result = subprocess.run(
            [node, '-e', script, json.dumps(rows)],
            cwd=ROOT, capture_output=True, encoding='utf-8', check=True, timeout=15,
        )
        legacy, scheduled, with_reference, missing_reference = json.loads(result.stdout)
        self.assertEqual(legacy['label'], fixture['release_name'] + '（公開告知・適用未確認）')
        self.assertEqual(scheduled['label'], fixture['release_name'] + '（公開予定）')
        self.assertEqual(with_reference['label'], 'Ver.1.7')
        self.assertIn('参考情報源: ' + source, with_reference['title'])
        self.assertFalse(missing_reference['valid'])
        self.assertEqual(missing_reference['label'], 'Ver.未確認')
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
