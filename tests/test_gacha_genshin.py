import datetime as dt
import unittest
from tools.gacha_genshin import collect, parse_article

NOW=dt.datetime(2026,12,22,tzinfo=dt.timezone.utc)
DAY=dt.date(2026,12,16)
def article(content):
    return {'iInfoId':168308,'sTitle':'Ver.7.3イベント祈願のお知らせ 第1期',
            'dtStartTime':'2026-12-14 16:00:00','sContent':content}

def block(banner, featured, period='7.3バージョンアップ後~2027/01/05 18:59', category='キャラクター'):
    return ''.join('<p>'+v+'</p>' for v in [
        'イベント祈願「'+banner+'」：'+featured+'確率UP！',
        '〓祈願期間〓',period,'〓祈願詳細〓',
        '●イベント期間中、限定★5'+category+featured+'の出現確率が大幅にUP！',
        '●イベント期間中、★4キャラクター「星四・除外（氷）」の出現確率が大幅にUP！'])

ARTICLE=article(block('極夜の明ける時','「蘇る霜冠・アナスターシャ（氷）」')
                +block('星に仕える者','「称号・ダニカ（雷）」')
                +block('神鋳賦形','「弓・白銀の夜明け」「両手剣・春の水」',category='武器'))
RELEASE_ROW={'iInfoId':168359,'sTitle':'Ver.7.3「彼女が愛する世界」正式リリース',
             'dtStartTime':'2026-12-16 12:00:00',
             'sContent':'<p>〓メンテナンス時間〓</p><p>2026/12/16 06:00(UTC+8)</p>'}

class GachaGenshinTest(unittest.TestCase):
    def test_relative_release_date_and_four_featured(self):
        rows=parse_article(ARTICLE,DAY)
        self.assertEqual(['アナスターシャ','ダニカ','白銀の夜明け','春の水'],[x['name'] for x in rows])
        self.assertEqual({'2026-12-16'},{x['start'] for x in rows})
        self.assertEqual({'2027-01-05'},{x['end'] for x in rows})
        self.assertTrue(all('start_time' not in x and 'end_time' not in x for x in rows))
        self.assertEqual(4,len(set(x['id'] for x in rows)))
    def test_relative_without_date_refused(self):
        with self.assertRaises(ValueError):parse_article(ARTICLE)
    def test_explicit_timezone_conversion(self):
        body=block('テスト','「称号・ダニカ（雷）」','2026/12/22 23:55~2027/01/05 18:59 (UTC+8)')
        row=parse_article(article(body))[0]
        self.assertEqual(('2026-12-23','00:55','19:59'),(row['start'],row['start_time'],row['end_time']))
    def test_ambiguous_feature_refused(self):
        bad=article(ARTICLE['sContent'].replace('限定★5キャラクター','★4キャラクター',1))
        with self.assertRaises(ValueError):parse_article(bad,DAY)
    def test_invalid_period_refused(self):
        bad=article(ARTICLE['sContent'].replace('18:59','25:59'))
        with self.assertRaises(ValueError):parse_article(bad,DAY)
    def test_collect_dedupes_channels_and_verifies_release(self):
        def fetch(operation,**params):
            if operation=='getContentList':return {'list':[RELEASE_ROW,ARTICLE] if params['iChanId']==395 else [ARTICLE]}
            return {'168359':RELEASE_ROW,'168308':ARTICLE}[params['iInfoId']]
        self.assertEqual(4,len(collect(NOW,fetch)))
    def test_collect_fetches_only_latest_release_detail(self):
        old={**RELEASE_ROW,'iInfoId':160000,'sTitle':'Ver.7.2「旧版」正式リリース',
             'dtStartTime':'2026-11-04 12:00:00'}
        def fetch(operation,**params):
            if operation=='getContentList':return {'list':[old,RELEASE_ROW,ARTICLE]}
            return {'168359':RELEASE_ROW,'168308':ARTICLE}[params['iInfoId']]
        self.assertEqual(4,len(collect(NOW,fetch)))
    def test_collect_lacks_release_evidence(self):
        def fetch(operation,**params): return {'list':[ARTICLE]}
        with self.assertRaises(ValueError):collect(NOW,fetch)
