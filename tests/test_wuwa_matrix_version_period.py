"""Regression tests for the V22 substep used by the V23 daily runner."""
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch


FILE = (Path(__file__).resolve().parents[1] / 'games/wuwa/wuwa_challenge_import_v22.py')
SPEC = importlib.util.spec_from_file_location('wuwa_challenge_v22', FILE)
v22 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(v22)
SOURCE = v22.SOURCES[-1]
PERIOD = '2026/12/22 05:00 ～ 2027/01/04 04:59'
VERSION_ONLY = '「終焉マトリクス」第3周期「心に光を、悪夢に終焉を」の開催期間はVer.4.0～Ver.4.4です。'


class Response(io.BytesIO):
    status = 200


def html_response(body):
    return Response(f'<html><li>{body}</li></html>'.encode())


def parse(body):
    with patch.object(v22.urllib.request, 'urlopen', return_value=html_response(body)):
        return v22.extract(*SOURCE)


class MatrixVersionPeriodTests(unittest.TestCase):
    def test_version_span_is_deferred_without_guessing(self):
        self.assertIsNone(parse(VERSION_ONLY))

    def test_dated_period_is_used_even_when_version_span_also_exists(self):
        result = parse(f'{SOURCE[2]} {PERIOD} </li><li>{VERSION_ONLY}')
        self.assertEqual(('2026-12-22', '2027-01-04'), (result[0]['start'], result[0]['end']))
        self.assertNotIn('start_time', result[0])

    def test_unrecognized_or_ambiguous_markup_remains_a_failure(self):
        for body in (
            '終焉マトリクス 2026 更新予定',
            VERSION_ONLY.replace('4.4', '3.8'),
            VERSION_ONLY + VERSION_ONLY.replace('4.4', '4.5'),
            f'{SOURCE[2]} 未定。 {VERSION_ONLY}',
            f'{SOURCE[2]} {PERIOD} </li><li>{SOURCE[2]} {PERIOD.replace("01/04", "01/05")}',
        ):
            with self.subTest(body=body), self.assertRaises(ValueError):
                parse(body)

    def test_apply_keeps_existing_matrix_and_adds_other_verified_rows(self):
        old = {'id': 'old-matrix', 'game': 'wuwa', 'name': '終焉マトリクス',
               'start': '2026-11-19', 'end': '2026-12-22'}
        pages = [html_response(f'{h} {PERIOD}') for _, _, h in v22.SOURCES[:2]]
        pages.append(html_response(VERSION_ONLY))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'events.json'
            path.write_text(json.dumps([old]))
            out = io.StringIO()
            with patch.object(v22, 'PATH', path), patch.object(v22.urllib.request, 'urlopen',
                    side_effect=pages), patch('sys.argv', [str(FILE), '--apply']), redirect_stdout(out):
                v22.main()
            rows = json.loads(path.read_text())
        self.assertEqual(rows[0], old)
        self.assertEqual([r['name'] for r in rows[1:]], [s[0] for s in v22.SOURCES[:2]])
        self.assertIn('HOLD VERSION ONLY: 終焉マトリクス', out.getvalue())
