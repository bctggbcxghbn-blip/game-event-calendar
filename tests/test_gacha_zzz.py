import datetime as dt
import unittest

from tools.gacha_zzz import collect, parse_notice, preview_rows, JST
from tools.update_gacha_official import validate


NOW = dt.datetime(2026,12,22,15,tzinfo=JST)
HEAD = '<p>今期のエージェントおよび音動機の変調期間は「Ver.3.4アップデート後 ～ 2027/01/12 15:59（JST）」となります。</p>'
PAIR = ('<p>イベント期間中、限定S級エージェント「サンブリンガー（燎源・鋭御）」の変調受信確率が大幅にアップ！</p>'
        '<p>イベント期間中、限定S級音動機「夢幻の黒炎（鋭御）」の変調受信確率が大幅にアップ！</p>')
NOTICE=dict(iInfoId=167503,sTitle='Ver.3.4期間限定チャンネル',sChanId=['296'],dtStartTime='2026-11-30 12:10:00',sContent=HEAD+PAIR)
LAUNCH=dict(iInfoId=167562,sTitle='ついには長き、日の終わり｜Ver.3.4最新情報一覧（前半）',sChanId=['295'],dtStartTime='2026-12-02 11:00:00',
            sContent='<p>プロキシの皆様、Ver.3.4が開幕しました！</p>')


class ZZZGacha(unittest.TestCase):
    def test_launch_source_date_no_guessed_hour(self):
        rows=collect(NOW,lambda ch:{'list':[NOTICE if ch=='296' else LAUNCH]},lambda i:NOTICE if i==167503 else LAUNCH)
        self.assertEqual({r['name'] for r in rows},{'サンブリンガー','夢幻の黒炎'})
        self.assertTrue(all(r['start']=='2026-12-02' and r['end']=='2027-01-12' and r['end_time']=='15:59' and 'start_time' not in r for r in rows))
    def test_start_only_preview_and_detailed_notice_replacement(self):
        preview=dict(iInfoId=167400,sTitle='Ver.3.4「ついには長き、日の終わり」特典速報',sChanId=['295'],dtStartTime='2026-11-20 12:00:00',
                     sContent='<p>1月1日より、『ゼンレスゾーンゼロ』×『崩壊：スターレイル』コラボエージェント「カフカ」も「期間限定変調」に追加されます。</p>')
        rows=preview_rows(preview,NOW)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['start'],'2027-01-01')
        self.assertIsNone(rows[0]['end'])
        self.assertTrue(rows[0]['start_confirmation_pending'])
        self.assertEqual(validate('zzz',rows),rows)
        with self.assertRaises(ValueError): validate('zzz',[dict(rows[0],start_confirmation_pending=False)])
        detailed=dict(NOTICE,sContent=NOTICE['sContent'].replace('Ver.3.4アップデート後','2027/01/01 13:00（JST）').replace('サンブリンガー（燎源・鋭御）','カフカ（電気・異常）'))
        out=collect(NOW,lambda ch:{'list':[detailed] if ch=='296' else [LAUNCH,preview]},lambda i:{167503:detailed,167562:LAUNCH,167400:preview}[i])
        self.assertEqual(len([r for r in out if r['name']=='カフカ']),1)
        self.assertEqual(next(r for r in out if r['name']=='カフカ')['start_time'],'13:00')
    def test_explicit_future(self):
        row=dict(NOTICE,sContent=NOTICE['sContent'].replace('Ver.3.4アップデート後','2027/01/01 13:00（JST）'))
        out=parse_notice(row,NOW,lambda _:self.fail('No release lookup needed'))
        self.assertTrue(all(r['start']=='2027-01-01' and r['start_time']=='13:00' for r in out))
    def test_ambiguous_or_unverified(self):
        for row in [dict(NOTICE,sContent=HEAD+HEAD+PAIR),dict(NOTICE,sContent=HEAD),dict(NOTICE,sContent=(HEAD+PAIR).replace('Ver.3.4アップデート後','Ver.3.3アップデート後'))]:
            with self.assertRaises(ValueError):
                parse_notice(row,NOW,lambda _:(dt.date(2026,12,2),'source'))
        with self.assertRaises(ValueError):
            collect(NOW,lambda ch:{'list':[NOTICE if ch=='296' else dict(LAUNCH,sContent='<p>開幕予定</p>')]},
                    lambda i:NOTICE if i==167503 else dict(LAUNCH,sContent='<p>開幕予定</p>'))
    def test_expired(self):
        old=dict(NOTICE,sContent=(HEAD+PAIR).replace('2027/01/12','2026/12/01'))
        self.assertEqual(parse_notice(old,NOW,lambda _:self.fail('Expired')),[])

if __name__=='__main__':unittest.main()
