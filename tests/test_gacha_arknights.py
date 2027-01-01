import datetime as dt
import unittest
from pathlib import Path
import shutil
import subprocess
from tools import gacha_arknights as a
from tools import update_gacha_official as u

NOW=dt.datetime(2026,12,22,15,tzinfo=a.JST)
ARTICLE={'id':5335,'type':'イベント','title':'オムニバスストーリー「密林の腫瘍」','publishTime':1797217200019,'content':'''<p>◆イベントスカウト「確定せし混沌」</p><p>頼もしいオペレーターを採用するチャンス！</p><p>▼ピックアップ対象</p><p>★6 アフリッサ</p><p>★5 ペドロ</p><p>★5 ケルン</p><p>▼開催期間</p><p>2026年12月17日（木）16:00 ~ 2026年12月31日（木）3:59</p><p>◆新着オペレーター</p><p>★6 アフリッサ</p><p>▼獲得信頼度上昇期間</p><p>2026年12月17日（木）16:00 ~ 2026年12月24日（木）3:59</p>'''}


def table(title,start,end,names):
    return ('<p><strong>'+title+'</strong></p><div class="ie5"><table><tr><th>開始</th><th>終了</th><th>スカウト</th><th>ピックアップ対象</th></tr><tr>'+''.join('<td>'+x+'</td>' for x in [start,end,'',*names])+'</tr></table></div>')


WIKI='<h2>スカウト履歴 <a></a></h2><h3>2026年 <a></a></h3>'+table('常設スカウト','12/18','01/01',['ナラントゥヤ','ムリナール','ヴァンデラ','ベースライン','ウォーミー'])+table('中堅スカウト','12/15','12/29',['エイヤフィヤトラ','シージ','スペクター','テキサス','ファイヤーウォッチ'])+'<h2>大陸版情報</h2>'+table('常設スカウト','12/18','01/01',['大陸版','A','B','C','D'])

class ArknightsGachaTests(unittest.TestCase):
    def test_official_scout_ignores_trust_and_sales_dates(self):
        rows=a.parse_article(ARTICLE,NOW)
        self.assertEqual([r['name'] for r in rows],['アフリッサ','ペドロ','ケルン'])
        self.assertTrue(all(r['end']=='2026-12-31' and r['end_time']=='03:59' and r['start_time']=='16:00' for r in rows))
        self.assertEqual(rows[0]['rarity'],6)
        self.assertTrue(all(r['official_url']=='https://arknights.jp/news/5335' for r in rows))
        self.assertEqual(u.validate('arknights',rows),rows)

    def test_restricted_scout_candidates(self):
        body=ARTICLE['content'].replace('確定せし混沌','連合作戦').replace('▼ピックアップ対象','▼スカウト候補者（★6、★5）')
        self.assertEqual(len(a.parse_article(dict(ARTICLE,content=body),NOW)),3)
    def test_wrong_weekday_or_missing_period_fails_closed(self):
        for body in (ARTICLE['content'].replace('12月31日（木）','12月31日（金）'),ARTICLE['content'].replace('▼開催期間','▼販売期間')):
            with self.assertRaises(ValueError):a.parse_article(dict(ARTICLE,content=body),NOW)
        self.assertEqual(a.parse_article(ARTICLE,dt.datetime(2027,1,1,tzinfo=a.JST)),[])
    def test_rotations_japan_only_year_rollover_and_no_guess(self):
        rows=a.parse_rotations(WIKI,NOW.date())
        self.assertEqual(len(rows),10)
        self.assertEqual(rows[0]['end'],'2027-01-01')
        self.assertFalse(any('start_time' in r or 'end_time' in r or 'official_url' in r for r in rows))
        self.assertEqual(u.validate('arknights',rows),rows)
        with self.assertRaises(ValueError):u.validate('arknights',[dict(rows[0],url='https://example.org')])
        with self.assertRaises(ValueError):u.validate('arknights',[dict(rows[0],end_time='03:59')])
    def test_partial_new_year_rollover(self):
        wiki=('<h2>スカウト履歴 <a></a></h2><h3>2026年 <a></a></h3>'
              +table('常設スカウト','12/18','01/01',['旧A','旧B','旧C','旧D','旧E'])
              +table('中堅スカウト','12/29','01/12',['ヘラグ','マドロック','A','B','C'])
              +'<h3>2027年 <a></a></h3>'
              +table('常設スカウト','01/01','01/15',['ティティ','焔影リード','セメント','ミトム','ノウエル']))
        rows=a.parse_rotations(wiki,dt.date(2027,1,2))
        self.assertEqual(len(rows),10)
        self.assertEqual({(r['banner_title'],r['start'],r['end']) for r in rows},
                         {('常設スカウト','2027-01-01','2027-01-15'),
                          ('中堅スカウト','2026-12-29','2027-01-12')})
        self.assertFalse(any('start_time' in r or 'end_time' in r for r in rows))
        with self.assertRaises(ValueError):
            a.parse_rotations(wiki,dt.date(2027,1,13))
        with self.assertRaises(ValueError):
            a.parse_rotations(wiki+table('常設スカウト','01/01','01/15',['A','B','C','D','E']),dt.date(2027,1,2))

    def test_independent_arknights_subprocesses_and_reconciliation(self):
        from unittest.mock import patch
        official=a.parse_article(ARTICLE,NOW)
        wiki=a.parse_rotations(WIKI,NOW.date())
        for failed, good_rows, expected_status in [('wiki',official,'ready'),('official',wiki,'held')]:
            def source(game,now,source):
                if source==failed:raise OSError('test failure')
                return good_rows
            with patch.object(u,'run_source',side_effect=source) as runner:
                old=wiki if failed=='wiki' else official
                current,reports=u.plan(old,NOW,('arknights',))
                self.assertEqual(runner.call_count,2)
                self.assertEqual({r['id'] for r in current},{r['id'] for r in old+good_rows})
                self.assertEqual(reports['arknights']['status'],expected_status)
                self.assertEqual(reports['arknights']['wiki_status'],'held' if failed=='wiki' else 'ready')
                self.assertEqual(reports['arknights']['sources'][failed]['status'],'held')

    def test_arknights_source_validates_and_holds_only_conflicting_source(self):
        official=a.parse_article(ARTICLE,NOW)
        wiki=a.parse_rotations(WIKI,NOW.date())
        old=dict(official[0],id='old',end='2026-12-30')
        result,report=u.reconcile_arknights_sources([old],{'official':{'rows':official},'wiki':{'rows':wiki}})
        self.assertEqual(report['status'],'held')
        self.assertEqual(report['wiki_status'],'ready')
        self.assertEqual({r['id'] for r in result},{r['id'] for r in [old]+wiki})
        result,report=u.reconcile_arknights_sources([],{'official':{'rows':wiki},'wiki':{'rows':official}})
        self.assertEqual(result,[])
        self.assertEqual(report['status'],'held')
        self.assertEqual(report['wiki_status'],'held')

    def test_stale_wiki_rotations_fail_closed(self):
        with self.assertRaises(ValueError):a.parse_rotations(WIKI,dt.date(2027,1,3))
    def test_wiki_scope_required(self):
        with self.assertRaises(ValueError):a.parse_rotations(WIKI.replace('スカウト履歴','大陸版ガチャ'),NOW.date())
    def test_same_target_different_scouts_do_not_overlap(self):
        official=a.parse_article(ARTICLE,NOW)[0]
        wiki=a.parse_rotations(WIKI,NOW.date())[0]
        wiki=dict(wiki,name=official['name'])
        self.assertEqual(len(u.reconcile([official],[wiki])),2)
    def test_official_source_not_downgraded(self):
        wiki=a.parse_rotations(WIKI,NOW.date())[0]
        official=dict(wiki,official_url='https://arknights.jp/news/5335',source_status='日本語公式告知・JST',start_time='04:00',end_time='03:59')
        self.assertEqual(u.reconcile([official],[wiki]),[official])
    def test_list_detail_mismatch(self):
        def get(endpoint,**kwargs):
            return {'rows':[dict(ARTICLE)]} if endpoint=='list' else dict(ARTICLE,id=1234)
        with self.assertRaises(ValueError):a.collect(NOW,get,lambda:WIKI)

    @unittest.skipUnless(shutil.which('node'),'browser JS tests require Node')
    def test_ui_keeps_different_scouts_separate_and_shows_reference(self):
        html=(Path(__file__).resolve().parents[1]/'index.html').read_text(encoding='utf-8')
        script=html.split('<script>',1)[1].split('let detailItems=',1)[0]
        bootstrap="const assert=require('node:assert/strict');global.document={getElementById:()=>({})};global.localStorage={getItem:()=>null};global.setTimeout=()=>1;global.clearTimeout=()=>{};"
        js=r'''
start='2026-12-15'; days=31;
const a={id:'a',game:'arknights',kind:'常設スカウトガチャ',name:'ムリナール',start:'2026-12-18',end:'2027-01-01',banner_title:'常設スカウト',source_status:'日本語Wiki・常設/中堅スカウト日付確認（公式時刻未確認）'};
const b={...a,id:'b',banner_title:'連合作戦',kind:'イベントスカウトガチャ'};
assert.equal(displayItems([a,b]).length,2);
assert.match(detailText({...a,displayStart:a.start,displayEnd:a.end}),/常設スカウト/);
assert.match(detailText({...a,displayStart:a.start,displayEnd:a.end}),/公式時刻未確認/);
'''
        result=subprocess.run(['node','-e',bootstrap+script+js],capture_output=True,encoding='utf-8',timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)
