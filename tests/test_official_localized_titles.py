import copy
import datetime as dt
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from tools import auto_labels_ja as labels
from tools import discover_localized_titles as official
from tools import discover_wuwa_labels as wuwa

TODAY='2026-12-22'
URL=lambda aid,lang:f'https://www.hoyolab.com/article/{aid}?lang={lang}'

class OfficialLocalizationTests(unittest.TestCase):
    def post(self,lang,aid='1',uid='1015537',game=2,title=None):
        return dict(post=dict(post_id=aid,uid=uid,game_id=game,lang=lang,created_at=1797000000,
                              subject=title or ('"New Example" Event: Challenge' if lang=='en-us' else 'イベント「新しい例」：挑戦')),
                    user=dict(uid=uid,certification=dict(type=1,desc='Official Big Boss')))

    def test_same_id_and_publisher_pair_and_exact_alias(self):
        left=dict([official.verified_post('genshin',self.post('en-us'),'en-us')])
        right=dict([official.verified_post('genshin',self.post('ja-jp'),'ja-jp')])
        pairs=official.join_records('genshin',left,right,URL,'hoyolab_same_id',TODAY)
        self.assertEqual({p['english_name'] for p in pairs},{'New Example','"New Example" Event: Challenge'})
        self.assertEqual({p['japanese_name'] for p in pairs},{'新しい例'})
        e=dict(game='genshin',name='New Example',start='2026-12-22',end='2027-01-01')
        old=copy.deepcopy(e)
        result,report=labels.reconcile([e],{},pairs)
        self.assertEqual(result['genshin']['New Example'],{'name':'新しい例','source_url':URL('1','ja-jp')})
        self.assertEqual(e,old)
        self.assertEqual(report['pending'],[])
        self.assertEqual(labels.reconcile([dict(e,name='New Example II')],{},pairs)[0],{})

    def test_incompatible_locale_identity_and_certification_are_refused(self):
        for change in (dict(lang='en-us'),dict(game_id=6),dict(uid='999'),dict(post_id='bad')):
            row=self.post('ja-jp');row['post'].update(change)
            self.assertIsNone(official.verified_post('genshin',row,'ja-jp'))
        row=self.post('ja-jp');row['user']['certification']['type']=0
        self.assertIsNone(official.verified_post('genshin',row,'ja-jp'))

    def test_diff_ids_dates_or_author_do_not_pair(self):
        en={'1':('Example',123,'1015537')}
        for ja in ({'2':('例',123,'1015537')},{'1':('例',124,'1015537')},{'1':('例',123,'206178201')}):
            self.assertEqual(official.join_records('genshin',en,ja,URL,'hoyolab_same_id',TODAY),[])

    def test_cms_listing_same_id_and_channel(self):
        def fetch(url,lang):
            return {'list':[dict(sChanId=['296'],iInfoId=100001,sTitle='"Example" Event Details' if lang=='en-us' else '「例題」イベント詳細',dtStartTime='2026-12-22 12:00:00'),
                            dict(sChanId=['295'],iInfoId=100002,sTitle='Unrelated',dtStartTime='2026-12-22 12:00:00')]}
        en=official.cms_listing('zzz','296','en-us',fetch)
        ja=official.cms_listing('zzz','296','ja-jp',fetch)
        self.assertEqual(list(en),['100001'])
        pairs=official.join_records('zzz',en,ja,URL,'cms_same_id',TODAY)
        self.assertEqual({p['japanese_name'] for p in pairs},{'例題'})

    def test_foreign_source_does_not_override_japanese_name(self):
        e=dict(game='hsr',name='誤った名称？',original_name='Example',id='id',
               source_status='公式確認済み',official_url='https://hsr.hoyoverse.com/en-us/news/123')
        self.assertEqual(labels.source_pairs([e]),[])
        old={'hsr':{'Example':{'name':'既存の日本語名'}}}
        self.assertEqual(labels.reconcile([e],old,[])[0],old)

    def test_official_latin_spelling_does_not_require_translation(self):
        e=dict(game='nte',name='Exe',official_url='https://nte.perfectworld.com/jp/article/news/gamenews/20261201/265324.html',
               source_status='公式日本語告知・JST確認済み')
        result,report=labels.reconcile([e],{},[])
        self.assertEqual(result,{})
        self.assertEqual(report['pending'],[])
        e['source_status']='外部API・要確認'
        self.assertEqual(len(labels.reconcile([e],{},[])[1]['pending']),1)

    def test_calendar_status_suffix_is_preserved(self):
        pair=dict(game='genshin',english_name='Version 7.2 Update Maintenance Preview',japanese_name='Ver.7.2バージョンアップのお知らせ',
                  source_url='https://genshin.hoyoverse.com/ja/news/detail/167131',source_type='official',reviewed_on=TODAY)
        e=dict(game='genshin',name=pair['english_name']+'（終了予定）')
        result,_=labels.reconcile([e],{},[pair])
        self.assertEqual(result['genshin'][e['name']]['name'],pair['japanese_name']+'（終了予定）')

    def test_partial_alias_does_not_replace_full_title_with_conflicting_evidence(self):
        base=dict(game='genshin',english_name='Example',japanese_name='例題',source_url=URL('1','ja-jp'),source_type='official',reviewed_on=TODAY)
        full=dict(base,english_name='"Example" Event: Challenge',japanese_name='異なる例')
        result,report=labels.reconcile([dict(game='genshin',name=full['english_name'])],{},[base,full])
        self.assertEqual(result,{})
        self.assertEqual(len(report['conflicts']),1)

    @unittest.skipUnless(shutil.which('node'),'Node unavailable')
    def test_browser_preserves_dates_and_exposes_separate_language_source(self):
        html=Path('index.html').read_text()
        start=html.index('function translatedEvent(e, labels)')
        code=html[start:html.index('// V54:',start)]
        code+="""
const e={game:'hsr',name:'Example',start:'2026-12-22',end:'2026-12-24',official_url:'https://example.org/date'};
const row=translatedEvent(e,{hsr:{Example:{name:'例題',source_url:'https://www.hoyolab.com/article/123?lang=ja-jp'}}});
console.log(JSON.stringify(row));
"""
        row=json.loads(subprocess.run(['node','-e',code],capture_output=True,text=True,check=True).stdout)
        self.assertEqual(row['name'],'例題')
        self.assertEqual(row['original_name'],'Example')
        self.assertEqual(row['start'],'2026-12-22')
        self.assertEqual(row['official_url'],'https://example.org/date')
        self.assertEqual(row['name_source_url'],'https://www.hoyolab.com/article/123?lang=ja-jp')


class WuWaLocalizationTests(unittest.TestCase):
    def fixture(self, mismatch=False):
        bodies={
            'en':'<p>✦New Events & Gameplay Features✦</p><p>Special Events:</p><p>[Sample Event] Leisure Event</p><p>✦Duration: Version 4.0 Update - 2027-02-01 11:59 (server time)</p><p>[Trial] Combat Event</p><p>✦Duration: 2027-01-14 10:00 - 2027-02-01 03:59 (server time)</p><p>✦New Merch✦</p>',
            'jp':'<p>✦新イベント＆新コンテンツ✦</p><p>【バージョンイベント】：</p><p>ミニイベント「サンプル」</p><p>✦開催期間：Ver4.0のアップデート後 ~ 2027年2月1日12:59（日本標準時）</p><p>戦闘イベント「試練」</p><p>✦開催期間：2027年1月14日11:00 ~ 2027年2月1日04:59（日本標準時）</p><p>✦ストア新商品✦</p>'
        }
        if mismatch:bodies['jp']=bodies['jp'].replace('戦闘イベント','ミニイベント')
        titles={'en':'Patch Notes for Version 4.0: Sample','jp':'Ver.4.0「サンプル」 コンテンツ紹介'}
        def fetch(lang,path):
            aid=123 if lang=='en' else 456
            row=dict(articleId=aid,articleTitle=titles[lang],startTime='2026-12-22 09:50:00',articleContent=bodies[lang])
            return {'article':[row,row]} if path=='MainMenu.json' else row
        return fetch

    def test_parallel_version_section_matches_order_type_and_duration_only(self):
        needed={('wuwa','Sample Event'),('wuwa','Trial')}
        result=wuwa.collect(needed,TODAY,self.fixture())
        self.assertEqual([(p['english_name'],p['japanese_name']) for p in result],[('Sample Event','サンプル'),('Trial','試練')])
        self.assertEqual(wuwa.collect(needed,TODAY,self.fixture(True)),[])
        self.assertEqual(wuwa.collect({('wuwa','Sample Event II')},TODAY,self.fixture()),[])
