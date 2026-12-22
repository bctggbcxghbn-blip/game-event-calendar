import datetime as dt
import unittest

from tools.gacha_wuwa import (COLLAB_IMAGE, COLLAB_TITLE, JST, collect,
                              parse_banner, parse_collab)
from tools.discover_wuwa_version import normal


TITLE = normal('『鳴潮』Ver.4.0 共鳴者・武器集音（イベント）第一期')
MAINT = '『鳴潮』Ver.4.0 メンテナンスのお知らせ'
LAUNCH = 'Ver.4.0「夕映えの郷、消えぬ傷跡」が、12月22日に配信開始！'
NOW = dt.datetime(2026, 12, 22, 14, tzinfo=JST)
START = {'4.0': dt.date(2026, 12, 22)}


def article(aid, title, body):
    return {'articleId': aid, 'articleTitle': title, 'articleContent': body}


def banner(typ, name, period):
    return (f'<p>{typ}集音（イベント）「集音名」</p>'
            f'<p>イベント期間中、星5{typ}「{name}」、星4{typ}「除外」</p>'
            f'<p>✦開催期間✦</p><p>{period}</p>')


AFTER = 'Ver4.0のアップデート後 ~ 2027年1月14日10:59（日本標準時）'
COLLAB_BODY = f'<p><img src="{COLLAB_IMAGE}"></p>'


class WuWaGachaTest(unittest.TestCase):
    def test_sections_and_individual_clocks(self):
        body = banner('共鳴者', 'エイメス', AFTER) + banner(
            '武器', '武器名', '2027年1月14日11:00 ~ 2027年2月1日04:59（日本標準時）')
        rows = parse_banner(article(6034, TITLE, body), 6034, TITLE, START)
        self.assertEqual([r['name'] for r in rows], ['エイメス', '武器名'])
        self.assertEqual(rows[0]['start'], '2026-12-22')
        self.assertNotIn('start_time', rows[0])
        self.assertEqual(rows[0]['end_time'], '10:59')
        self.assertEqual(rows[1]['start_time'], '11:00')
        self.assertEqual(rows[1]['end_time'], '04:59')

    def test_unverified_or_conflicting_period_not_published(self):
        x = article(6034, TITLE, banner('共鳴者', 'エイメス', AFTER))
        self.assertEqual(parse_banner(x, 6034, TITLE, {}), [])
        x['articleContent'] += '<p>✦開催期間✦</p><p>' + AFTER.replace('10:59','12:59') + '</p>'
        self.assertEqual(parse_banner(x, 6034, TITLE, START), [])

    def test_collab_image_identity(self):
        a = article(5882, COLLAB_TITLE, COLLAB_BODY)
        rows = parse_collab(a, 5882, COLLAB_TITLE, START)
        self.assertEqual({r['name'] for r in rows}, {
            'ルーシー','レベッカ','スペクトラル・トリガー','スカル・ポッパー'})
        self.assertTrue(all(r['end']=='2027-02-01' and r['end_time']=='12:59'
                            and 'start_time' not in r for r in rows))
        a['articleContent'] = COLLAB_BODY.replace(COLLAB_IMAGE, 'https://example.org/new.jpg')
        self.assertEqual(parse_collab(a, 5882, COLLAB_TITLE, START), [])

    def test_collect_dynamic_and_deduplicated(self):
        feed = [dict(articleId=aid, articleTitle=title, startTime='2026-12-20 12:00:00')
                for aid, title in [(6034, TITLE), (5928, MAINT), (6028, LAUNCH), (5882,COLLAB_TITLE)]]
        data = {'MainMenu.json': {'article': feed+feed},
                'article/5928.json': article(5928, MAINT, '<p>メンテナンス日時：2026年12月22日04:00 ~ 2026年12月22日11:00（UTC+8）</p>'),
                'article/6034.json': article(6034, TITLE, banner('共鳴者', 'エイメス', AFTER)),
                'article/5882.json': article(5882, COLLAB_TITLE, COLLAB_BODY)}
        rows = collect(NOW, fetch=data.__getitem__)
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(r['start']=='2026-12-22' and 'start_time' not in r for r in rows))
        data['MainMenu.json']['article'] = [r for r in feed if r['articleId'] != 6028]
        self.assertEqual(collect(NOW, fetch=data.__getitem__), [])


if __name__ == '__main__':
    unittest.main()
