import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from games.hsr import hsr_gacha_dedupe as dedupe


class TestReviewedV47Warps(unittest.TestCase):
    def setUp(self):
        self.rows = []
        for first_id, second_id, name, _, first_kind, second_kind in dedupe.V47_PAIRS:
            common = {'game': 'hsr', 'name': name, 'url': 'https://wikiwiki.jp/star-rail/warp'}
            self.rows.extend([
                dict(common, id=first_id, kind=first_kind, start='2026-11-11',
                     end='2026-12-02', end_time='12:59'),
                dict(common, id=second_id, kind=second_kind, start='2026-12-02',
                     end='2026-12-22', start_time='13:00', end_time='15:59'),
            ])
        self.other = dict(self.rows[1], id='wiki-hsr-gacha-actual-phase-two', name='黄泉')
        self.rows.append(self.other)

    def run_cli(self, path, *args):
        with patch.object(dedupe, 'PATH', path), patch('sys.argv', ['dedupe', *args]):
            with contextlib.redirect_stdout(io.StringIO()):
                dedupe.main()

    def test_preview_is_read_only_and_apply_preserves_real_phase_two(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'events.json'
            path.write_text(json.dumps(self.rows), encoding='utf-8')
            before = path.read_bytes()
            self.run_cli(path)
            self.assertEqual(path.read_bytes(), before)
            self.run_cli(path, '--apply')
            rows = json.loads(path.read_bytes())
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[-1], self.other)
            self.assertEqual([row['name'] for row in rows[:2]],
                             ['星神★アッハ', 'はじめの『アッハ』が響く時'])
            self.assertEqual(rows[0]['kind'], '新キャラ')
            self.assertEqual(rows[1]['kind'], '武器・装備ガチャ')
            for row in rows[:2]:
                self.assertEqual((row['start'], row['start_label'], row['end'], row['end_time']),
                                 ('2026-11-11', 'アップデート後', '2026-12-22', '15:59'))
                self.assertNotIn('start_time', row)
                self.assertEqual(row['time_zone'], 'Asia/Tokyo')
                self.assertEqual(row['official_url'], dedupe.V47_OFFICIAL)
                self.assertEqual(row['url'], dedupe.V47_OFFICIAL)
            after = path.read_bytes()
            self.run_cli(path, '--apply')
            self.assertEqual(path.read_bytes(), after)

    def test_missing_row_does_not_delete_only_listing(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(dedupe.reviewed_v47_changes({self.rows[1]['id']: self.rows[1]}),
                             ({}, set()))

    def test_conflicting_official_or_clock_preserves_input(self):
        for conflict in ({'official_url': 'https://example.org/conflict'}, {'start_time': '12:00'}):
            with self.subTest(conflict=conflict):
                first, second = copy.deepcopy(self.rows[:2])
                second.update(conflict)
                by_id = {row['id']: row for row in [first, second]}
                before = copy.deepcopy(by_id)
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(dedupe.reviewed_v47_changes(by_id), ({}, set()))
                self.assertEqual(by_id, before)


    def test_existing_official_copy_prevents_ambiguous_cleanup(self):
        first, second = self.rows[:2]
        official = dict(first, id='hsr-official-third', name='星神★アッハ',
                        end='2026-12-22', kind='ガチャ', url=dedupe.V47_OFFICIAL,
                        official_url=dedupe.V47_OFFICIAL)
        by_id = {row['id']: row for row in [first, second, official]}
        before = copy.deepcopy(by_id)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(dedupe.reviewed_v47_changes(by_id), ({}, set()))
        self.assertEqual(by_id, before)

    def test_a_different_rerun_does_not_prevent_reviewed_fix(self):
        first, second = self.rows[:2]
        rerun = dict(first, id='hsr-actual-rerun', name='星神★アッハ',
                     kind='復刻キャラ', start='2027-01-15', end='2027-01-30')
        by_id = {row['id']: row for row in [first, second, rerun]}
        before = copy.deepcopy(by_id)
        with contextlib.redirect_stdout(io.StringIO()):
            replacements, removed = dedupe.reviewed_v47_changes(by_id)
        self.assertEqual(set(replacements), {first['id']})
        self.assertEqual(removed, {second['id']})
        self.assertEqual(by_id, before)


if __name__ == '__main__':
    unittest.main()
