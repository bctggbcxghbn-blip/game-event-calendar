import datetime as dt
import unittest
from tools.gacha_endfield import parse_banner, release_dates, collect, JST
from event_dates import valid_event_dates


class EndfieldGachaTests(unittest.TestCase):
    version='キノコ菌グ！？君との大冒険！'
    title='特別スカウト「『かじ』とバッグとハチミツ！」'
    rerun='再現スカウト「スカーレットパール」#1、再現申請「赤牙・申請」#1開催'
    weapon='「巡旅・申請」期間限定ピックアップについて'
    tz='※Asiaサーバーのタイムゾーン：UTC+8※Americas / Europeサーバーのタイムゾーン：UTC-5'
    releases={version:dt.date(2026,11,25)}
    body=f'親愛なる管理人{title}の開催期間中、★6オペレーター【ケーちゃん】の提供割合が上昇します！▼//{title}について· 開催期間：バージョン「{version}」開始後～2026/12/23 11:59（サーバー時間）· 解放条件：任務完了{tz}'
    rerun_body=f'★6オペレーター【ロッシ】の提供割合が上昇します！★6武器【狼緋（片手剣）】の提供割合が上昇します！▼//開催期間2026/12/16 12:00（サーバー時間）～バージョンアップメンテナンス前▼//開放条件任務完了{tz}'
    weapon_body=f'★6武器【スウィートディール（長柄武器）】の提供割合が上昇します！▼//「巡旅・申請」· 開催期間：「{version}」バージョンアップデートより開始し、「特別スカウト」が3回開催されると終了します（「『かじ』とバッグとハチミツ！」からカウントする）· 解放条件：任務完了{tz}'

    def test_update_relative(self):
        row,=parse_banner('5204',self.title,self.body,self.releases)
        self.assertEqual((row['name'],row['start'],row['end'],row['end_time']),('ケーちゃん','2026-11-25','2026-12-23','12:59'))
        self.assertNotIn('start_time',row)
        self.assertTrue(valid_event_dates(row))

    def test_unknown_end(self):
        rows=parse_banner('0733',self.rerun,self.rerun_body,self.releases)
        self.assertEqual([r['name'] for r in rows],['ロッシ','狼緋'])
        self.assertTrue(all(r['end'] is None and r['start_time']=='13:00' and valid_event_dates(r) for r in rows))
        row,=parse_banner('2659',self.weapon,self.weapon_body,self.releases)
        self.assertEqual(row['name'],'スウィートディール')
        self.assertIsNone(row['end'])
        self.assertTrue(valid_event_dates(row))

    def test_fail_closed(self):
        for body,releases in ((self.body,{}),(self.body.replace(self.tz,''),self.releases),(self.body.replace('ケーちゃん】の提供割合が上昇します','ケーちゃん】を獲得できます'),self.releases),(self.body.replace('2026/12/23','2026/10/23'),self.releases)):
            with self.assertRaises(ValueError):parse_banner('5204',self.title,body,releases)
        self.assertEqual(release_dates('新バージョン「'+self.version+'」が2026年11月25日に公開されます。'),self.releases)

    def test_discovery_identity_and_ended(self):
        devtitle='「'+self.version+'」バージョン開発通信'
        articles={'7011':(devtitle,'新バージョン「'+self.version+'」が2026年11月25日に公開されます。'),'5204':(self.title,self.body),'0733':(self.rerun,self.rerun_body),'2659':(self.weapon,self.weapon_body)}
        def request(url):
            if '/api/bulletin?' in url:
                return {'ok':True,'payload':{'code':0,'data':{'list':[{ 'cid':cid,'title':v[0]} for cid,v in articles.items()]}}}
            cid=url.split('?')[0].split('/')[-1]
            title,body=articles[cid]
            return {'ok':True,'payload':{'code':0,'data':{'cid':cid,'title':title,'data':body}}}
        d=dt.datetime(2026,12,22,tzinfo=JST)
        rows=collect(d,request)
        self.assertEqual({r['name'] for r in rows},{'ケーちゃん','ロッシ','狼緋','スウィートディール'})
        self.assertEqual({r['name'] for r in collect(d+dt.timedelta(days=2),request)},{'ロッシ','狼緋','スウィートディール'})
        self.assertEqual(rows,collect(d,request))
