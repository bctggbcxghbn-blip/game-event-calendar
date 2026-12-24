import copy
import json
from pathlib import Path
import unittest
from tools import auto_labels_ja
from tools import discover_hsr_labels as hsr
from tools import discover_localized_titles as official


TODAY = '2026-12-25'
AID = '123456'
API = 'https://example.invalid/'
NEEDED = {('hsr', name) for name in ('Event One', 'Event Two', 'Event Three',
    'Anomaly Arbitration: Theme', 'Apocalyptic Shadow: One', 'Pure Fiction: Two',
    'Memory of Chaos: Three')}


def fixture():
    # Minimal structure of verified article 47911800. Names intentionally fake
    # to demonstrate the acquisition adapts to new releases.
    en = [
        '6. New Events', '■ Event One', 'Event Period: After the Version 4.8 update – Before the end of Version 5.0',
        '■ Event Two', 'Event Period: After the Version 4.8 update – 2027/02/01 03:59 (UTC+8)',
        '■ Event Three', 'Event Period: 2027/01/20 20:30 – 2027/02/01 03:59 (UTC+8)',
        '7. Others', '■ Gameplay', 'This Period\'s Theme: "Anomaly Arbitration: Theme"',
        'Apocalyptic Shadow: One', '2026/12/28 04:00 – 2027/02/08 03:59 (server time)',
        'Pure Fiction: Two', '2027/01/11 04:00 – 2027/02/22 03:59 (server time)',
        'Memory of Chaos: Three', '2027/01/25 04:00 – 2027/03/08 03:59 (server time)',
        '■ Others']
    ja = [
        '6. 新イベント', '■ イベント一', 'イベント期間：Ver.4.8アップデート後 ～ Ver.5.0終了まで',
        '■ イベント二', 'イベント期間：Ver.4.8アップデート後 ～ 2027/02/01 04:59 (JST)',
        '■ イベント三', 'イベント期間：2027/01/20 20:30 ～ 2027/02/01 04:59 (JST)',
        '7. その他', '■ プレイモード', '今期のテーマ：「異相の仲裁・例題」',
        '末日の幻影・一', '2026/12/28 04:00 ～ 2027/02/08 03:59 (サーバー時間)',
        '虚構叙事・二', '2027/01/11 04:00 ～ 2027/02/22 03:59 (サーバー時間)',
        '混沌の記憶・三', '2027/01/25 04:00 ～ 2027/03/08 03:59 (サーバー時間)',
        '■ その他']
    def post(lang, title, lines):
        return dict(post=dict(post_id=AID,uid=hsr.UID,game_id=6,lang=lang,created_at=1797980406,
                              subject=title,content=''.join('<p>'+l+'</p>' for l in lines)),
                    user=dict(uid=hsr.UID,certification=dict(type=1,desc='HonkaiSR Official')))
    return {'en-us':post('en-us','Version 4.8 "Traveler" Update Details',en),
            'ja-jp':post('ja-jp','Ver.4.8「旅人」アップデートについて',ja)}


class HsrPatchLocalizationTests(unittest.TestCase):
    def collect(self, data=None, *, check_listing=None):
        data = data or fixture()
        listing = check_listing or data
        en, ja = (dict([official.verified_post('hsr',listing[l],l)]) for l in ('en-us','ja-jp'))
        def fetch(url, lang):
            self.assertEqual(url, API+'getPostFull?post_id='+AID)
            return {'post':data[lang]}
        return hsr.collect_from_listing(en,ja,NEEDED,TODAY,fetch,API,official.verified_post)

    def test_unique_parallel_event_and_challenge_names(self):
        pairs = self.collect()
        self.assertEqual(len(pairs),7)
        self.assertEqual({p['english_name']:p['japanese_name'] for p in pairs},
                         {'Event One':'イベント一','Event Two':'イベント二','Event Three':'イベント三',
                          'Anomaly Arbitration: Theme':'異相の仲裁・例題','Apocalyptic Shadow: One':'末日の幻影・一',
                          'Pure Fiction: Two':'虚構叙事・二','Memory of Chaos: Three':'混沌の記憶・三'})
        sample = dict(game='hsr',name='Event One',start='2026-12-23',end='2027-04-01')
        before = copy.deepcopy(sample)
        updated, report = auto_labels_ja.reconcile([sample],{},pairs)
        self.assertEqual(updated['hsr']['Event One']['name'],'イベント一')
        self.assertEqual(sample,before)
        self.assertEqual(report['pending'],[])

    def test_mismatched_period_skips_only_event_section(self):
        data=fixture()
        data['ja-jp']['post']['content']=data['ja-jp']['post']['content'].replace('2027/02/01','2027/02/02',1)
        self.assertEqual(len(self.collect(data)),4)

    def test_duplicate_period_signature_refuses_ambiguous_rows(self):
        data=fixture()
        en=data['en-us']['post']
        ja=data['ja-jp']['post']
        en['content']=en['content'].replace('2027/01/20 20:30','After the Version 4.8 update')
        ja['content']=ja['content'].replace('2027/01/20 20:30','Ver.4.8アップデート後')
        self.assertEqual({p['english_name'] for p in self.collect(data)},
                         {n for g,n in NEEDED}-{'Event Two','Event Three'})

    def test_unknown_event_format_is_not_a_guess(self):
        data=fixture()
        ja=data['ja-jp']['post']
        ja['content']=ja['content'].replace('イベント期間：','開放期間：')
        self.assertEqual(len(self.collect(data)),4)

    def test_wrong_challenge_period_does_not_match_themes(self):
        data=fixture()
        data['ja-jp']['post']['content']=data['ja-jp']['post']['content'].replace('2027/02/08','2027/02/09')
        self.assertEqual({p['english_name'] for p in self.collect(data)}, {'Event One','Event Two','Event Three'})

    def test_detail_other_article_id_or_publisher_rejected(self):
        original=fixture()
        for changed in ({'post_id':'1234'},{'uid':'206178250'},{'created_at':1797980407}):
            data=copy.deepcopy(original); data['ja-jp']['post'].update(changed)
            with self.assertRaisesRegex(ValueError,'identity mismatch'):
                self.collect(data,check_listing=original)

    def test_listing_different_version_rejected(self):
        data=fixture(); data['ja-jp']['post']['subject']='Ver.4.9「旅人」アップデートについて'
        self.assertEqual(self.collect(data),[])

    def test_reviewed_4_8_pairs_evidence_and_dry_run_idempotence(self):
        root=Path(__file__).resolve().parents[1]
        pairs=[p for p in auto_labels_ja.reviewed_pairs(root) if p.get('evidence_file')=='reviews/v60_verified_translations.csv']
        self.assertGreaterEqual(len(pairs),8)
        self.assertTrue(all(auto_labels_ja.valid_pair(p) for p in pairs))
        events=[dict(game=p['game'],name=p['english_name']) for p in pairs]
        labels,report=auto_labels_ja.reconcile(events,{},pairs)
        self.assertEqual(len(report['applied']),len(pairs))
        self.assertEqual(report['pending'],[])
        self.assertEqual(auto_labels_ja.reconcile(events,labels,pairs)[1]['applied'],[])


if __name__=='__main__':
    unittest.main()
