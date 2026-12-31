"""Offline Silver Palace fixtures and production entry-point regressions."""
import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from games.silverpalace import import_official as sp
from event_dates import valid_event_dates
from tools import calendar_source_health as health
import update_events

ROOT=Path(__file__).resolve().parents[1]
NOW=dt.datetime(2026,12,31,23,18,tzinfo=sp.JST)

def article(id,title,html,category='events',published='2026-12-14'):
    return dict(id=str(id),title=title,category=category,publish_date=published,content=html)

CHARACTER=article(257,'期間限定演目「復讐の蟻」開幕',
    '<h1>◇ 【開催期間】</h1><p>◆ サーバーオープン後 ~ 2027/1/4 11:59:59（サーバー時間）</p>'
    '<h1>◇【ピックアップ対象】</h1><p>◆ 限定★5キャラクター「シンデレラ」／★4キャラクター「ベリンダ」「アーガス」「ファソ」</p>')
WEAPON=article(293,'期間限定モノローグ「彼女の心、炉心」開幕',
    '<h1>◇ 【開催期間】</h1><p>◆ サーバーオープン後 ~ 2027/1/4 11:59:59（サーバー時間）</p>'
    '<h1>◇【ピックアップ対象】</h1><p>◆ 限定★5モーティヴ「石中を流れる炎の謎」／★4モーティヴ「オフィスの謎」「偽心の謎」「心拍数の謎」</p>')
EXPLICIT=article(413,'「小旅行ガイド」について',
    '<h1>◇【開催期間】</h1><p>◆ 2026/12/31 4:00:00（サーバー時間） ~ 2027/1/14 3:59:59（サーバー時間）</p>',
    published='2026-12-31')
GIFT=article(377,'『白銀の城』開発チームからの手紙',
    '<p>「アシスタントの履歴書・★5」「無心の謎集・★5」</p><p>※ 配布期間：2026/12/19 19:00（JST） - 2027/1/25 6:59（JST）バージョンアップに伴うメンテナンス開始前まで</p>',
    'news','2026-12-19')
ISSUE=article(449,'Ver.1.0 確認済みの不具合について-2026/12/31','<p>現在、ゲーム内で以下の不具合を確認しております。</p>',
    'announcements','2026-12-31')
ROADMAP=article(209,'イベントカレンダー','<p>イベントカレンダーを公開しました。</p>' + ''.join(f'<img src="{u}">' for u in sp.IMAGES),
    published='2026-12-12')
OTHER=dict(id='other',game='hsr',name='別作品',kind='イベント',start='2026-12-31',end='2027-01-01')


class SilverOfficial(unittest.TestCase):
    def roadmap(self):
        images={url:url.encode() for url in sp.IMAGES}
        with patch.object(sp,'IMAGES',{url:hashlib.sha256(data).hexdigest() for url,data in images.items()}):
            return sp.reviewed_roadmap(ROADMAP,NOW,images.__getitem__)

    def test_gacha_pickups_and_time_evidence(self):
        rows=sp.parse_detail(CHARACTER)+sp.parse_detail(WEAPON)
        self.assertEqual(len(rows),8)
        self.assertEqual({r['name'] for r in rows if r['rarity']==5},{'シンデレラ','石中を流れる炎の謎'})
        self.assertTrue(all(r['start_time']=='12:00' and r['start_time_zone']=='JST' for r in rows))
        self.assertTrue(all(r['end']=='2027-01-04' and r['end_time']=='11:59:59' and r['end_time_zone']==sp.UNKNOWN_ZONE for r in rows))
        self.assertTrue(all(update_events.valid(r) for r in rows))

    def test_unverified_clock_never_becomes_jst_and_gift_has_exact_clock(self):
        row=sp.parse_detail(EXPLICIT)[0]
        self.assertEqual((row['name'],row['start'],row['end']),('小旅行ガイド','2026-12-31','2027-01-14'))
        self.assertEqual(row['start_time_zone'],sp.UNKNOWN_ZONE)
        gift=sp.parse_detail(GIFT)[0]
        self.assertEqual((gift['start'],gift['start_time'],gift['end'],gift['end_time'],gift['end_time_zone']),
                         ('2026-12-19','19:00','2027-01-25','06:59','JST'))

    def test_roadmap_hash_and_strict_markers(self):
        self.assertEqual(sp.reviewed_roadmap(ROADMAP,NOW,lambda _:b'changed'),[])
        rows=self.roadmap()
        self.assertTrue(all(r['end'] is None and r['start_confirmation_pending'] and valid_event_dates(r) for r in rows))
        self.assertTrue({'レッドローズ','ブンゼン','メビウス回廊','開幕ログイン'} <= {r['name'] for r in rows})
        for changes in (dict(official_url='https://silverpalace.elementagames.com.evil/ja-jp/newsDetail?id=209'),
                        dict(start_confirmation_pending=False),dict(end_time='12:00'),dict(id='wrong')):
            self.assertFalse(valid_event_dates(dict(rows[0],**changes)))

    def test_detailed_banner_retires_only_matching_preview(self):
        previews=self.roadmap()
        red=article(501,'期間限定演目「血染めの聖像に咲くバラ」開幕',
            '<h1>◇【開催期間】</h1><p>◆ 2027/1/4 13:00（JST） ~ 2027/1/25 06:59（JST）</p>'
            '<h1>◇【ピックアップ対象】</h1><p>◆ 限定★5キャラクター「レッドローズ」／★4キャラクター「ファソ」</p>',published='2026-12-31')
        detailed=sp.parse_detail(red)
        result=sp.reconcile([OTHER,*previews],detailed)
        self.assertEqual([r for r in result if r['game']=='hsr'],[OTHER])
        self.assertEqual(len([r for r in result if r['name']=='レッドローズ']),1)
        self.assertTrue(any(r['name']=='バラの血戦（モーティヴ告知）' for r in result))
        self.assertEqual(sp.reconcile(result,[*previews,*detailed]),result)
        relative=dict(red,content=red['content'].replace('2027/1/4 13:00（JST）','メンテナンス終了後'))
        fallback=sp.parse_detail(relative,previews)[0]
        self.assertEqual(fallback['start'],'2027-01-04')
        self.assertNotIn('start_time',fallback)
        with self.assertRaises(ValueError):sp.parse_detail(relative)

    def test_malformed_or_inconsistent_gacha_rejected(self):
        for bad in (dict(CHARACTER,content=CHARACTER['content'].replace('11:59:59','25:59:59')),
                    dict(CHARACTER,content=CHARACTER['content'].replace('★5キャラクター','★4キャラクター'))):
            with self.assertRaises(ValueError):sp.parse_detail(bad)
        identity={k:CHARACTER[k] for k in ('id','title','category','publish_date')}
        with self.assertRaises(ValueError):
            sp.detail(identity,lambda *args,**kwargs:dict(CHARACTER,title='別記事'))

    def test_version_current_not_future_and_no_rollback(self):
        current=sp.version_candidate([ISSUE],NOW)
        self.assertEqual(current['version'],'1.0')
        self.assertEqual(current['official_url'],sp.ARTICLE+'449')
        self.assertIsNone(sp.version_candidate([dict(ISSUE,content='開催予定です')],NOW))
        self.assertIsNone(sp.version_candidate([ISSUE],dt.datetime(2027,1,25,7,tzinfo=sp.JST)))
        old={'version':'1.1','status':'official'}
        self.assertEqual(sp.merge_version({'silverpalace':old},current)['silverpalace'],old)
        self.assertEqual(sp.merge_version({'hsr':{'version':'4.8'}},current)['hsr'],{'version':'4.8'})
        future=dict(ISSUE,title='Ver.1.1 確認済みの不具合について-2027/1/25',publish_date='2027-01-25')
        self.assertEqual(sp.version_candidate([ISSUE,future],NOW)['version'],'1.0')

    def test_listing_pagination_and_identity(self):
        sample=[{k:a[k] for k in ('id','title','category','publish_date')} for a in (CHARACTER,EXPLICIT,ISSUE)]
        def get(endpoint,**kwargs):
            self.assertEqual(endpoint,'news_list')
            self.assertEqual(kwargs['lang'],'ja-jp')
            return dict(total_page=2,current_page=kwargs['page'],list=sample[:2] if kwargs['page']==1 else sample[2:])
        self.assertEqual(set(sp.collect_listing(NOW,get)),{'257','413','449'})
        with self.assertRaises(ValueError):sp.collect_listing(NOW,lambda *a,**kw:dict(list=[],total_page=1,current_page=1))

    def test_cli_dry_run_apply_source_health_and_shared_updater(self):
        rows=sp.parse_detail(CHARACTER)+sp.parse_detail(EXPLICIT)+self.roadmap()
        version=sp.version_candidate([ISSUE],NOW)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name,data in [('events.json',[OTHER]),('versions_ja.json',{'hsr':{'version':'4.8'}}),('labels_ja.json',{}),('sources.json',{'feeds':[]})]:
                (root/name).write_text(json.dumps(data),encoding='utf8')
            before={name:(root/name).read_bytes() for name in health.FILES}
            args=['--root',tmp,'--now',NOW.isoformat(),'--report',str(root/'report.json')]
            with patch.object(sp,'collect',return_value=(rows,version)):
                sp.main(args)
                self.assertEqual(before,{name:(root/name).read_bytes() for name in health.FILES})
                sp.main(args+['--apply'])
                applied=json.loads((root/'events.json').read_bytes())
                self.assertEqual(len(applied),len(rows)+1)
                self.assertEqual(json.loads((root/'versions_ja.json').read_bytes())['silverpalace']['version'],'1.0')
                sp.main(args+['--apply'])
                self.assertEqual(json.loads((root/'events.json').read_bytes()),applied)
            with patch.object(update_events,'ROOT',root):update_events.main()
            self.assertCountEqual(json.loads((root/'events.json').read_bytes()),applied)
            self.assertIn(sp.GAME,health.GAMES)
            state=root/'state.json';health.init(root,state)
            health.note_failure(state,sp.GAME,'simulated transport error')
            # Other game changes must continue, while Silver rows are restored.
            (root/'events.json').write_text(json.dumps([dict(OTHER,name='別作品更新')]),encoding='utf8')
            health.freeze_failed_games(root,state)
            final=json.loads((root/'events.json').read_bytes())
            self.assertCountEqual([r for r in final if r['game']==sp.GAME],rows)
            self.assertEqual([r['name'] for r in final if r['game']=='hsr'],['別作品更新'])
            self.assertIn(sp.GAME,json.loads((root/'update_status.json').read_bytes())['stopped_games'])

    def test_ui_filter_version_preview_and_production_workflow(self):
        html=(ROOT/'index.html').read_text()
        script=html.split('<script>',1)[1].split('let detailItems=',1)[0]
        data=json.dumps(self.roadmap(),ensure_ascii=False)
        node=shutil.which('node')
        self.assertIsNotNone(node)
        bootstrap="global.document={getElementById:()=>({})}; global.localStorage={getItem:()=>JSON.stringify({games:['genshin','wuwa','hsr','zzz','nte','arknights','endfield']})};global.setTimeout=()=>1;global.clearTimeout=()=>{};\n"
        assertions="""
const assert=require('node:assert/strict');
assert.equal(G.silverpalace[0],'白銀の城');assert.ok(enabledGames.has('silverpalace'));
const rows=JSON.parse(process.argv[1]);
const markup=openEndGachaMarkup(rows,'2026-12-31',enabledGames,enabledTypes,hiddenEvents);
assert.match(markup,/レッドローズ/);assert.match(markup,/ブンゼン/);assert.match(markup,/newsDetail\?id=209/);
assert.equal(openEndGachaMarkup(rows,'2026-12-31',new Set(),enabledTypes,hiddenEvents),'');
"""
        result=subprocess.run([node,'-e',bootstrap+script+assertions,data],capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)
        workflow=(ROOT/'.github/workflows/update.yml').read_text()
        self.assertIn('tools.calendar_source_health run silverpalace games/silverpalace/import_official.py --apply',workflow)
        self.assertLess(workflow.index('Import Silver Palace official Japanese calendar'),workflow.index('Keep last good data for paused game sources'))
