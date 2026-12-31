import datetime as dt
import unittest

from tools.gacha_zzz import collect, parse_notice, preview_rows, JST
from tools.update_gacha_official import validate, reconcile


NOW = dt.datetime(2026,12,22,15,tzinfo=JST)
HEAD = '<p>今期のエージェントおよび音動機の変調期間は「Ver.3.4アップデート後 ～ 2027/01/12 15:59（JST）」となります。</p>'
PAIR = ('<p>イベント期間中、限定S級エージェント「サンブリンガー（燎源・鋭御）」の変調受信確率が大幅にアップ！</p>'
        '<p>イベント期間中、限定S級音動機「夢幻の黒炎（鋭御）」の変調受信確率が大幅にアップ！</p>')
NOTICE=dict(iInfoId=167503,sTitle='Ver.3.4期間限定チャンネル',sChanId=['296'],dtStartTime='2026-11-30 12:10:00',sContent=HEAD+PAIR)
LAUNCH=dict(iInfoId=167562,sTitle='ついには長き、日の終わり｜Ver.3.4最新情報一覧（前半）',sChanId=['295'],dtStartTime='2026-12-02 11:00:00',
            sContent='<p>プロキシの皆様、Ver.3.4が開幕しました！</p>')

# Verified JP CMS notice #168538, minimal fixture with the relevant sections.
# The public audition repeats time ranges but does not grant another banner.
SECTION_START = '<p>今期のエージェントおよび音動機変調詳細は以下の通りです。</p>'
PHASE2_NOW = dt.datetime(2026,12,31,20,tzinfo=JST)
def section(item,name,end):
    return (f'<p>イベント期間：2027/01/01 13:00（JST） ～ 2027/01/{end} 15:59（JST）</p>'
            f'<p>イベント期間中、限定S級{item}「{name}」の変調受信確率が大幅にアップ！</p>')
KAFKA = section('エージェント','カフカ（電気・異常）','21')
KAFKA_WEAPON = section('音動機','蜘蛛の遺せる楽章（異常）','21')
ALICE = section('エージェント','アリス（物理・異常）','12')
ALICE_WEAPON = section('音動機','十面百錬の星（異常）','12')
TRIAL = ('<p>※ 変調についての詳細は、変調画面でご確認ください。</p>'
         '<p>• イベント期間：</p>'
         '<p>「公開オーディション - カフカ」開放期間：2027/01/01 13:00（JST）～ 2027/01/21 15:59（JST）</p>'
         '<p>「公開オーディション - アリス」開放期間：2027/01/01 13:00（JST）～ 2027/01/12 15:59（JST）</p>')
INDIVIDUAL = dict(iInfoId=168538,sTitle='Ver.3.4期間限定チャンネル（後半）',
                  sChanId=['296'],dtStartTime='2026-12-30 12:00:00',
                  sContent=SECTION_START+KAFKA+KAFKA_WEAPON+ALICE+ALICE_WEAPON+TRIAL)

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

    def test_individual_section_windows_and_trial_not_banners(self):
        out=collect(PHASE2_NOW,lambda ch:{'list':[INDIVIDUAL] if ch=='296' else [LAUNCH]},
                    lambda i: INDIVIDUAL)
        self.assertEqual(len(out),4)
        self.assertEqual({r['name']:r['end'] for r in out},
                         {'カフカ':'2027-01-21','蜘蛛の遺せる楽章':'2027-01-21',
                          'アリス':'2027-01-12','十面百錬の星':'2027-01-12'})
        self.assertTrue(all(r['start']=='2027-01-01' and r['start_time']=='13:00'
                            and r['end_time']=='15:59' for r in out))
        self.assertEqual({r['name'] for r in out if r['kind']=='武器・装備ガチャ'},
                         {'蜘蛛の遺せる楽章','十面百錬の星'})
        self.assertEqual(validate('zzz',out),out)

    def test_individual_notice_partly_expired_or_fully_expired(self):
        for day,expected in [(15,{'カフカ','蜘蛛の遺せる楽章'}),(22,set())]:
            now=dt.datetime(2027,1,day,12,tzinfo=JST)
            calls=[]
            def detail(i):
                calls.append(i)
                return INDIVIDUAL
            out=collect(now,lambda ch:{'list':[INDIVIDUAL] if ch=='296' else [LAUNCH]},detail)
            self.assertEqual({r['name'] for r in out},expected)
            self.assertEqual(calls,[168538] if expected else [])

    def test_individual_malformed_mixed_duplicate_or_unbound(self):
        for body in [SECTION_START+KAFKA+ALICE_WEAPON.replace('イベント期間：','日程：'),
                     SECTION_START+KAFKA+KAFKA_WEAPON+ALICE+ALICE,
                     SECTION_START+HEAD+PAIR+KAFKA,
                     SECTION_START+KAFKA+TRIAL+ALICE,
                     SECTION_START+KAFKA.replace('2027/01/21','2026/12/21'),
                     SECTION_START+KAFKA.replace('（JST） ～','（UTC） ～')]:
            with self.subTest(body=body):
                with self.assertRaises(ValueError):
                    parse_notice(dict(INDIVIDUAL,sContent=body),PHASE2_NOW,lambda _:self.fail('No launch lookup'))

    def test_individual_detail_listing_disagreement_fails_closed(self):
        other=dict(INDIVIDUAL,sContent=INDIVIDUAL['sContent'].replace(ALICE,ALICE.replace('01/12','01/21')))
        with self.assertRaisesRegex(ValueError,'detail/list mismatch'):
            collect(PHASE2_NOW,lambda ch:{'list':[INDIVIDUAL] if ch=='296' else [LAUNCH]},
                    lambda i:other)

    def test_individual_stable_id_replaces_existing_preview_without_touching_others(self):
        marker=dict(id='official-gacha-zzz-f2b07e9e4c436b67106d',game='zzz',name='カフカ',
                    kind='ガチャ（新規・復刻未確認）',start='2027-01-01',end=None,
                    official_url='https://zenless.hoyoverse.com/ja-jp/news/167400',
                    start_confirmation_pending=True)
        unrelated=dict(id='other',game='hsr',name='他のイベント',start='2027-01-01',end='2027-01-31',kind='イベント')
        prior=parse_notice(NOTICE,PHASE2_NOW,lambda _:(dt.date(2026,12,2),'source'))
        rows=parse_notice(INDIVIDUAL,PHASE2_NOW,lambda _:self.fail('No launch lookup'))
        current=reconcile([marker,unrelated,*prior],rows)
        self.assertIn(unrelated,current)
        self.assertTrue(all(r in current for r in prior))
        kafka=[r for r in current if r['name']=='カフカ']
        self.assertEqual(len(kafka),1)
        self.assertEqual(kafka[0]['id'],marker['id'])
        self.assertEqual(kafka[0]['end'],'2027-01-21')
        self.assertNotIn('start_confirmation_pending',kafka[0])

if __name__=='__main__':unittest.main()
