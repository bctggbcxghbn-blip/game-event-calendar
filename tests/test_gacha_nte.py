import datetime as dt
import unittest
from unittest.mock import patch
from tools import gacha_nte as nte

URL = 'https://nte.perfectworld.com/jp/article/news/gamenews/20261201/265324.html'
TITLE = '2026年12月2日 メンテナンスのお知らせ'
BODY = """● メンテナンス時間：2026年12月2日 07:00～12:00 (JST)
● 新限定Sランクキャラ「Exe」 開放期間：12月2日メンテナンス終了後～12月23日06:59 (JST)
ボード詳細：「圏外の数式」限定ボードから「Exe」を獲得。
● 新限定Sランク弧盤「虚線の彼方」 開放期間：12月2日メンテナンス終了後～12月23日06:59 (JST)
● 限定Sランクキャラ「カオス」復刻 開放期間：12月2日メンテナンス終了後～12月23日06:59 (JST)
● 限定Sランク弧盤「オムニ・デザイア」復刻 開放期間：12月2日メンテナンス終了後～12月23日06:59 (JST)
● Exe新コスチューム「雨に消えず」 割引期間：12月2日メンテナンス終了後～12月23日06:59 (JST)"""


def page(body, title=TITLE, lang='ja'):
    return f'<html lang="{lang}"><h1 class="articleTitle">{title}</h1><div class="articleContent"><p>{body}</p></div></html>'


class NTEGachaTests(unittest.TestCase):
    def test_four_named_rows_no_extra_cosmetics(self):
        rows=nte.parse(page(BODY),TITLE,URL)
        self.assertEqual([r['name'] for r in rows],['Exe','虚線の彼方','カオス','オムニ・デザイア'])
        self.assertEqual([r['kind'] for r in rows],['新キャラ','新武器・装備','復刻キャラ','復刻武器・装備'])
        for row in rows:
            self.assertEqual((row['start'],row['end'],row['end_time']),('2026-12-02','2026-12-23','06:59'))
            self.assertNotIn('start_time',row)
            self.assertEqual(row['official_url'],URL)
    def test_conflicts_fail_closed(self):
        for body in [BODY.replace('2026年12月2日','2026年12月3日'),BODY.replace('12月23日06:59 (JST)','12月23日06:59 (UTC+8)'),BODY.replace('開放期間：','期間：',1)]:
            with self.subTest(body=body),self.assertRaises(ValueError):
                nte.parse(page(body),TITLE,URL)
        with self.assertRaises(ValueError):
            nte.parse(page(BODY,lang='en'),TITLE,URL)
    def test_explicit_clocks_and_year_rollover(self):
        body='● 新限定Sランク弧盤「X」 開放期間：12月23日 12:00～1月13日 06:59 (JST)'
        row=nte.parse(page(body),TITLE,URL)[0]
        self.assertEqual((row['start_time'],row['end'],row['end_time']),('12:00','2027-01-13','06:59'))
    def test_dynamic_discovery_filters_expired(self):
        index=f'<a href="{URL}"><h2 class="title">{TITLE}</h2></a>'
        with patch.object(nte,'fetch',side_effect=lambda url: index if url==nte.NEWS else page(BODY)):
            self.assertEqual(len(nte.collect(dt.datetime(2026,12,22,14,0,tzinfo=nte.JST))),4)
            self.assertEqual(nte.collect(dt.datetime(2026,12,23,7,0,tzinfo=nte.JST)),[])

if __name__=='__main__':unittest.main()
