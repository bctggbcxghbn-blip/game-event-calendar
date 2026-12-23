import unittest, ast, pathlib, types
P = pathlib.Path(__file__).resolve().parents[1] / 'games/wuwa/wuwa_dynamic_gacha_import_v29.py'
tree = ast.parse(P.read_text(encoding='utf-8'))
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'validate')
from event_dates import is_unknown_end_marker
namespace = {'is_unknown_end_marker': is_unknown_end_marker}
exec(compile(ast.Module(body=[fn], type_ignores=[]), str(P), 'exec'), namespace)
mod = types.SimpleNamespace(validate=namespace['validate'])

class TestV48(unittest.TestCase):
    def setUp(self):
        self.marker = {'id':'endfield-v92-test','game':'endfield','kind':'イベント','name':'test','start':'2026-11-05','end':None,'source_status':'公式開始日確認済み・終了日未定','end_note':'次回メンテナンス前','official_url':'https://endfield.gryphline.com/ja-jp/news/1234'}
    def test_v92_marker_allowed(self):
        mod.validate([self.marker], [])
    def zzz_marker(self):
        return dict(id='official-gacha-zzz-f2b07e9e4c436b67106d', game='zzz',
                    kind='ガチャ（新規・復刻未確認）', name='カフカ',
                    start='2027-01-01', end=None,
                    source_status='公式開始日確認済み・終了日未定',
                    start_confirmation_pending=True, end_note='個別の終了日時は未発表',
                    official_url='https://zenless.hoyoverse.com/ja-jp/news/167400')

    def test_verified_zzz_marker_does_not_block_wuwa_import(self):
        existing = [self.marker, self.zzz_marker()]
        candidate = dict(id='wuwa-test', game='wuwa', kind='gacha',
                         name='武器集音', start='2026-12-23T13:00:00+09:00',
                         end='2027-01-14T10:59:00+09:00')
        mod.validate(existing, [])
        mod.validate(existing + [candidate], existing)

    def test_invalid_zzz_markers_rejected(self):
        marker = self.zzz_marker()
        for changes in (
            dict(official_url='https://zenless.hoyoverse.com.evil/ja-jp/news/167400'),
            dict(official_url='https://zenless.hoyoverse.com/ja-jp/news/'),
            dict(start_confirmation_pending=False), dict(end_note=''),
            dict(id='forged-id'), dict(start='2027-02-30'), dict(end=''),
            dict(source_status='unknown'), dict(game='wuwa'),
        ):
            with self.subTest(changes=changes):
                with self.assertRaisesRegex(ValueError, 'invalid event schema'):
                    mod.validate([dict(marker, **changes)], [])
        missing = dict(marker)
        del missing['end']
        with self.assertRaisesRegex(ValueError, 'invalid event schema'):
            mod.validate([missing], [])

    def test_other_game_missing_end_rejected(self):
        bad = dict(self.marker, game='wuwa')
        with self.assertRaisesRegex(ValueError,'invalid event schema'): mod.validate([bad], [])
    def test_unverified_endfield_missing_end_rejected(self):
        bad = dict(self.marker, source_status='unknown')
        with self.assertRaisesRegex(ValueError,'invalid event schema'): mod.validate([bad], [])
    def test_valid_ordinary_event(self):
        mod.validate([dict(self.marker,game='wuwa',end='2026-12-01')], [])
    def test_existing_event_immutability(self):
        with self.assertRaisesRegex(ValueError,'existing event records changed'): mod.validate([dict(self.marker,name='changed')],[self.marker])
    def test_duplicate_ids_rejected(self):
        with self.assertRaisesRegex(ValueError,'missing or duplicate IDs'): mod.validate([self.marker,self.marker], [])

if __name__ == '__main__': unittest.main()
