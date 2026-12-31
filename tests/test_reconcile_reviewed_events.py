import datetime as dt
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.reconcile_reviewed_events import REVIEWED, reconcile, coverage
from event_dates import valid_event_dates

ROOT=Path(__file__).resolve().parents[1]


class ReviewedEventsTests(unittest.TestCase):
    def test_reviewed_all_valid_and_idempotent(self):
        result,changes=reconcile([])
        self.assertTrue(all(valid_event_dates(r) for r in result))
        self.assertEqual(len(result),len(REVIEWED))
        self.assertEqual(reconcile(result)[0],result)
        self.assertEqual(len({r['id'] for r in result}),len(result))

    def test_no_duplicate_and_no_overwrite_of_conflicting_existing_period(self):
        c=next(r for r in REVIEWED if 'アリーナ' in r['name'])
        old={**c,'id':'future-authoritative','name':'上級者イベント「方興！アリーナ！」',
             'end':'2027-01-03','source_status':'公式'}
        del old['end_note']
        out,log=reconcile([old],(c,))
        self.assertEqual(out,[old])
        self.assertEqual(log,[('HOLD_EXISTING',c['id'])])

    def test_later_official_row_retires_only_supplement(self):
        c=next(r for r in REVIEWED if 'アリーナ' in r['name'])
        official={**c,'id':'official-future','name':'上級者イベント「方興！アリーナ！」',
                  'end':'2027-01-05','end_time':'04:59','source_status':'公式'}
        official.pop('end_note')
        out,log=reconcile([c,official],(c,))
        self.assertEqual(out,[official])
        self.assertEqual(log,[('RETIRE_SUPPLEMENT',c['id'])])
        self.assertEqual(reconcile(out,(c,))[0],out)
        conflicting={**official,'official_url':'https://endfield.gryphline.com/ja-jp/news/9999'}
        self.assertEqual(reconcile([c,conflicting],(c,))[0],[c,conflicting])

    def test_classify_without_editing_dates_or_sources(self):
        r=dict(id='s',game='genshin',name='Spiral Abyss: Crowning Moon',
               start='2027-01-16',end='2027-02-16',kind='イベント',source_status='API')
        out,_=reconcile([r],())
        self.assertEqual(out,[{**r,'kind':'チャレンジ'}])
        self.assertEqual(r['kind'],'イベント')
        self.assertEqual(set(coverage(out,dt.date(2026,12,22))),
                         {'genshin','wuwa','hsr','zzz','nte','endfield','arknights','silverpalace'})

    def test_date_unknown_end_not_guessed_or_counted_as_dated(self):
        a=next(r for r in REVIEWED if 'アリーナ' in r['name'])
        self.assertIsNone(a['end'])
        self.assertEqual(a['start_time'],'13:00')
        self.assertEqual(coverage([a],dt.date(2026,12,22))['endfield'],
                         {'dated_events':0,'challenges':0,'open_ended':1})

    def test_cli_preview_and_apply_to_copy(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'events.json'
            p.write_text('[]\n',encoding='utf8')
            cmd=[sys.executable,'-B','-m','tools.reconcile_reviewed_events','--events',str(p)]
            subprocess.run(cmd,check=True,cwd=ROOT,capture_output=True)
            self.assertEqual(p.read_text(),'[]\n')
            subprocess.run(cmd+['--apply'],check=True,cwd=ROOT,capture_output=True)
            self.assertEqual(json.loads(p.read_text()),list(REVIEWED))
