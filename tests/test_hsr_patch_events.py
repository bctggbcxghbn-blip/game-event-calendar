import copy
import datetime as dt
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from event_dates import valid_event_dates, is_hsr_patch_event
from tools import hsr_patch_events as h
import update_events

STAMP = int(dt.datetime(2026,12,23,13,tzinfo=h.JST).timestamp())
NOW = dt.datetime(2026,12,29,13,tzinfo=h.JST)
AID = '47911800'
EN = ['Welcome to Version 4.8 "Traveler"!', 'Begins at 2026/12/23 06:00 (UTC+8). The update will take approximately 5 hours.',
      '6. New Events',
      '■ Intersecting Melodies','Event Period: After the Version 4.8 update – Before the end of Version 5.0',
      '■ Gift of Odyssey','Event Period: After the Version 4.8 update – 2027/01/31 03:59 (server time)',
      '■ "En-nah" Arcadia Symphony!','Event Period: After the Version 4.8 update – 2027/02/01 03:59 (UTC+8)',
      '■ Containment Starts With a Roll','Event Period: 2027/01/13 12:00 (server time) – 2027/02/01 03:59 (UTC+8)',
      '■ Ready to Move Out','Event Period: 2027/01/20 20:30 – 2027/02/01 03:59 (UTC+8)',
      '7. Others']
JA = ['Ver.4.8「旅人」へようこそ！','2026/12/23 07:00 (JST)からおよそ5時間を予定。','6. 新イベント',
      '■ 交わる旋律','ログインすると限定★5キャラクター「アストラ・ヤオ（調和・量子）」×1を受け取れます。',
      'イベント期間：Ver.4.8アップデート後 ～ Ver.5.0終了まで','参加条件：開拓レベル3以上',
      '■ 巡星の礼','累計7日間ログインすると報酬があります。','イベント期間：Ver.4.8アップデート後 ～ 2027/01/31 03:59 (サーバー時間)',
      '■ 「ンナナ」楽園シンフォニー！','イベント期間：Ver.4.8アップデート後 ～ 2027/02/01 04:59 (JST)',
      '■ 収容はサイコロから','イベント期間：2027/01/13 12:00 (サーバー時間) 〜 2027/02/01 04:59 (JST)',
      '■ 旅の支度','イベント期間：2027/01/20 20:30 ～ 2027/02/01 04:59 (JST)','7. その他']


def fixture(lang, lines):
    title = 'Version 4.8 "Traveler" Update Details' if lang=='en-us' else 'Ver.4.8「旅人」アップデートについて'
    return {'post':{'post_id':AID,'uid':h.UID,'game_id':6,'lang':lang,'subject':title,
                    'created_at':STAMP,'content':''.join('<p>'+x+'</p>' for x in lines)},
            'user':{'uid':h.UID,'certification':{'type':1,'desc':'HonkaiSR Official'}}}


class PatchEventTests(unittest.TestCase):
    def setUp(self):
        self.rows=h.extract(AID,'4.8',EN,JA,STAMP)
        self.by_name={e['name']:e for e in self.rows}

    def test_all_five_and_clocks(self):
        self.assertEqual(len(self.rows),5)
        self.assertEqual(self.by_name['巡星の礼']['end_time'],'04:59')
        self.assertEqual(self.by_name['巡星の礼']['end'],'2027-01-31')
        self.assertEqual(self.by_name['巡星の礼']['reward_note'],'累計7日間ログイン')
        self.assertEqual(self.by_name['収容はサイコロから']['start_time'],'13:00')
        self.assertEqual(self.by_name['「ンナナ」楽園シンフォニー！']['end_time'],'04:59')
        self.assertEqual(self.by_name['旅の支度']['end_time'],'04:59')
        self.assertNotIn('start_time',self.by_name['旅の支度'])
        self.assertNotIn('start_time',self.by_name['巡星の礼'])
        self.assertTrue(all(valid_event_dates(x) for x in self.rows))

    def test_section_number_changes_do_not_require_a_code_update(self):
        en=[x.replace('6. New Events','7. New Events').replace('7. Others','8. Brand-New Season') for x in EN]
        ja=[x.replace('6. 新イベント','7. 新イベント').replace('7. その他','8. 新シーズン') for x in JA]
        self.assertEqual(h.extract(AID,'4.8',en,ja,STAMP),self.rows)

    def test_unrecognized_period_isolated_when_both_locales_agree_on_position(self):
        en=[x.replace('2027/01/20 20:30 – 2027/02/01 03:59 (UTC+8)','Unannounced') for x in EN]
        ja=[x.replace('2027/01/20 20:30 ～ 2027/02/01 04:59 (JST)','後日発表') for x in JA]
        self.assertEqual(len(h.extract(AID,'4.8',en,ja,STAMP)),4)

    def test_version_end_has_no_invented_date(self):
        row=self.by_name['交わる旋律']
        self.assertIsNone(row['end'])
        self.assertEqual(row['end_version'],'5.0')
        self.assertIn('無料配布',row['reward_note'])
        self.assertIn('開拓レベル3以上',row['reward_note'])
        for changes in ({'id':'forged'},{'end_version':'4.7'},{'end_time':'04:59'},
                        {'official_url':'https://example.com/1'},{'time_source_url':'https://example.com/1'}):
            self.assertFalse(valid_event_dates({**row,**changes}))

    def test_clock_contradiction_and_unrecognized_timezone(self):
        for replacement in ('05:59 (JST)','04:59 (UTC+9)'):
            ja=[line.replace('04:59 (JST)',replacement) for line in JA]
            with self.assertRaises(ValueError):
                h.extract(AID,'4.8',EN,ja,STAMP)

    def test_unreleased_patch_not_claimed(self):
        with self.assertRaisesRegex(ValueError,'publication date'):
            h.extract(AID,'4.8',EN,JA,STAMP-86400)

    def test_identity_validation_and_live_discovery_shape(self):
        details={'en-us':fixture('en-us',EN),'ja-jp':fixture('ja-jp',JA)}
        def fetch(url,lang):
            return {'list':[fixture(lang,EN if lang=='en-us' else JA)]} if 'getNewsList' in url else {'post':details[lang]}
        rows,errors=h.collect(NOW,fetch)
        self.assertEqual(rows,self.rows)
        self.assertEqual(errors,[])
        details['ja-jp']['post']['post_id']='12345'
        with self.assertRaisesRegex(ValueError,'identity mismatch'):
            h.collect(NOW,fetch)

    def test_external_row_replaced_in_place_and_idempotent(self):
        stale=[{k:r[k] for k in ('id','game','name','original_name','start','kind')}|
               {'end':r['end'] or '2027-04-26','source_status':'外部API・要確認'} for r in self.rows]
        other={'id':'other','game':'wuwa','name':'別','start':'2027-01-01','end':'2027-01-02'}
        stale.append(other)
        before=copy.deepcopy(stale)
        out, log=h.reconcile(stale,self.rows,'2026-12-29')
        self.assertEqual(len(out),6)
        self.assertEqual(stale,before)
        self.assertEqual(len(log),5)
        self.assertEqual(h.reconcile(out,self.rows,'2026-12-29'),(out,[]))
        self.assertIn(other,out)
        self.assertEqual(h.reconcile([],self.rows,'2026-12-29')[0],sorted(self.rows,key=lambda x:(x['start'],x['game'],x['name'])))

    def test_conflicting_official_and_ambiguous_rows_unchanged(self):
        row=self.by_name['巡星の礼']
        other={**row,'source_status':'独立公式','end_time':'05:59'}
        self.assertEqual(h.reconcile([other],[row],'2026-12-29')[0],[other])
        duplicate={**other,'id':'other'}
        self.assertEqual(h.reconcile([other,duplicate],[row],'2026-12-29')[0],[other,duplicate])

    def test_feed_refresh_retains_official_rows_during_outage(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            (root/'events.json').write_text(json.dumps(self.rows),encoding='utf-8')
            (root/'sources.json').write_text(json.dumps({'feeds':[{'type':'activity','game':'hsr','url':'https://example.com/feed'}]}))
            (root/'labels_ja.json').write_text('{}')
            data=[{'activities':[{'name':r['original_name'],'startTime':r['start'],'endTime':r['end'] or '2027-04-26'} for r in self.rows]}]
            with patch.object(update_events,'ROOT',root),patch.object(update_events,'download',return_value=json.dumps(data).encode()):
                update_events.main()
            retained=json.loads((root/'events.json').read_bytes())
            self.assertEqual({r['id']:r for r in retained},{r['id']:r for r in self.rows})

    def test_workflow_runs_after_feed_before_publication(self):
        workflow=Path('.github/workflows/update.yml').read_text()
        step='python -B -m tools.hsr_patch_events --apply'
        self.assertLess(workflow.index('python update_events.py'),workflow.index(step))
        self.assertLess(workflow.index(step),workflow.index('calendar_source_health freeze'))

    def test_version_relative_panel_does_not_make_an_infinite_bar(self):
        html=Path('index.html').read_text()
        js=html[html.index('function hsrVersionEndMarkup'):html.index('function renderHsrVersionEndEvents')]
        row=self.by_name['交わる旋律']
        script=js+'''
const assert=require('node:assert/strict');
const safe=s=>String(s??'');
const type=e=>'event';
const row=ROW;
const meta={version:'4.8',status:'official'};
const view=(v=meta,hidden=new Set())=>hsrVersionEndMarkup([row],'2026-12-29',new Set(['hsr']),new Set(['event']),hidden,v);
assert.match(view(),/アストラ・ヤオ/);
assert.match(view({version:'5.0',status:'official'}),/Ver.5.0/);
assert.equal(view({version:'5.1',status:'official'}),'');
assert.equal(view({version:'5.0',status:'unverified'}),'');
assert.equal(view(meta,new Set([row.id])),'');
'''.replace('ROW',json.dumps(row,ensure_ascii=False))
        subprocess.run(['node','-e',script],check=True)


if __name__=='__main__':
    unittest.main()
