import datetime as dt
import unittest
from tools import gacha_hsr as g

INTRO = ('親愛なる開拓者の皆様へ </p><p>限定★5キャラクター「星神★アッハ（愉悦・量子）」、'
         '限定★5光円錐「はじめの『アッハ』が響く時（愉悦）」、★4キャラクター「アスター（調和・炎）」の出現確率が期間限定でアップします。'
         '跳躍の開催期間は2026/11/11 Ver.4.7アップデート後 ～ 2026/12/22 15:00 (サーバー時間)までとなります。 '
         '限定★5キャラクター「黄泉（虚無・雷）」「丹恒・飲月（壊滅・虚数）」「景元（知恵・雷）」および限定★5光円錐'
         '「流れ逝く岸を歩いて（虚無）」「陽光より輝くもの（壊滅）」「夜明け前（知恵）」が復刻されます。'
         '跳躍の開催期間は2026/12/02 12:00 ～ 2026/12/22 15:00 (サーバー時間)までとなります。</p>'
         '<h4>別の文章</h4>限定★5キャラクター「無関係」')
POST = {'subject':'Ver.4.7イベント跳躍・その2','post_id':'47618004','content':'<p>'+INTRO}
NOW = dt.datetime(2026,12,22,14,45,tzinfo=g.JST)

class TestHSRGacha(unittest.TestCase):
    def test_official_phase_two(self):
        rows = {r['name']:r for r in g.parse(POST,NOW)}
        self.assertEqual(len(rows),8)
        self.assertEqual(rows['星神★アッハ']['start'],'2026-11-11')
        self.assertNotIn('start_time',rows['星神★アッハ'])
        self.assertIn('はじめの『アッハ』が響く時',rows)
        self.assertEqual(rows['黄泉']['start_time'],'13:00')
        self.assertEqual(rows['黄泉']['end_time'],'15:59')
        self.assertEqual(rows['黄泉']['kind'],'復刻キャラ')
        self.assertNotIn('アスター',rows)
        self.assertNotIn('無関係',rows)
    def test_relative_update_is_not_already_active(self):
        self.assertEqual(len(g.parse(POST,dt.datetime(2026,11,11,14,tzinfo=g.JST))),6)
    def test_malformed_period_fails_closed(self):
        bad=dict(POST,content=POST['content'].replace('サーバー時間','日本時間'))
        with self.assertRaises(ValueError): g.parse(bad,NOW)
    def test_explicit_boundary_not_guessed(self):
        rows = g.parse(dict(POST,post_id='123456'),NOW)
        self.assertTrue(all(r['end_time']=='16:00' for r in rows))
    def test_expired(self):
        self.assertEqual(g.parse(POST,dt.datetime(2026,12,23,9,tzinfo=g.JST)),[])
    def test_verification(self):
        e={'post':{'uid':g.UID,'game_id':6,'lang':'ja-jp'},'user':{'uid':g.UID,'nickname':'崩壊：スターレイル公式','certification':{'type':1,'desc':'HonkaiSR Official'}}}
        self.assertTrue(g.verified(e))
        e['user']['uid']='999'
        self.assertFalse(g.verified(e))

if __name__=='__main__': unittest.main()
