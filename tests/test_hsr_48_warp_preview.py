import datetime as dt
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest

from tools import preview_hsr_48_warps as hsr

NOW = dt.datetime(2026, 12, 18, 11, tzinfo=hsr.JST)
MAINT = dict(id='hsr-maintenance-official-999', game='hsr', kind='メンテナンス',
             name='Ver.4.8 アップデートメンテナンス（終了予定）', start='2026-12-23',
             end='2026-12-23', start_time='07:00', end_time='12:00', time_zone='Asia/Tokyo',
             official_url='https://www.hoyolab.com/article/999')


class PreviewTests(unittest.TestCase):
    def test_publisher_names_and_phase_mapping(self):
        rows = hsr.preview([], NOW)['warps']
        self.assertEqual(len({r['preview_id'] for r in rows}), 8)
        self.assertEqual([r['name'] for r in rows], [
            'エレン', '雨の日はシフトに入れないで', 'アストラ・ヤオ', '彼女のように耀いて',
            'ロビン・夏空の歌', '立ち上がり高らかな歌を',
            'アベンチュリン・波と戯れる夏', '波しぶきが躍る夏へ'])
        self.assertEqual([r['phase'] for r in rows], ['after_update']*4 + ['first_half']*2 + ['second_half']*2)
        self.assertEqual([r['pickup'] for r in rows], ['new']*4 + ['rerun']*4)
        self.assertTrue(all(r['state'] == '開催予定' and r['official_end_at'] is None for r in rows))
        self.assertEqual(rows[0]['display'], '開催予定｜12/23 アプデ後・時刻未定')
        self.assertIsNone(rows[-1]['announced_start_date'])

    def test_only_after_update_uses_maintenance_forecast(self):
        rows = hsr.preview([MAINT], NOW)['warps']
        self.assertEqual({r['predicted_start_at'] for r in rows[:4]}, {'2026-12-23T12:00:00+09:00'})
        self.assertIn('12:00ごろ（予測・日本時間）', rows[0]['display'])
        self.assertTrue(all(r['official_start_at'] is None for r in rows))
        self.assertTrue(all(r['predicted_start_at'] is None for r in rows[4:]))

    def test_wrong_date_region_version_or_conflicting_source_is_not_a_forecast(self):
        conflict = dict(MAINT, id='hsr-maintenance-official-1000',
                        official_url='https://www.hoyolab.com/article/1000', end_time='13:00')
        for events in (
            [dict(MAINT, name=MAINT['name'].replace('4.8', '4.7'))],
            [dict(MAINT, end='2026-12-24')],
            [dict(MAINT, time_zone='UTC')],
            [dict(MAINT, official_url='https://www.hoyolab.com.example/article/999')],
            [MAINT, conflict],
        ):
            with self.subTest(events=events):
                self.assertIsNone(hsr.preview(events, NOW)['warps'][0]['predicted_start_at'])

    def test_elapsed_forecast_waits_for_confirmation(self):
        later = dt.datetime(2026, 12, 23, 13, tzinfo=hsr.JST)
        rows = hsr.preview([MAINT], later)['warps']
        self.assertEqual(rows[0]['state'], '開催確認待ち')
        self.assertIsNone(rows[0]['predicted_start_at'])
        self.assertEqual(rows[-1]['state'], '開催予定')

    def test_cli_keeps_input_untouched(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'events.json'
            path.write_text('[]', encoding='utf-8')
            out = io.StringIO()
            with redirect_stdout(out):
                hsr.main(['--dry-run', '--events', str(path)])
            self.assertEqual(path.read_bytes(), b'[]')
            self.assertEqual(list(path.parent.iterdir()), [path])
            result = json.loads(out.getvalue())
            self.assertTrue(result['read_only'])
            self.assertFalse(result['changed'])


if __name__ == '__main__':
    unittest.main()
