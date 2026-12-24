import datetime as dt
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import gacha_nte, nte_official_events as ev, nte_publisher_gacha as pub
from tools.update_gacha_official import reconcile, validate

URL='https://nte.perfectworld.com/jp/article/news/gamenews/20261221/265737.html'
TITLE='Ver.1.6「緋き願いの終曲」アップデートのお知らせ'
START=dt.datetime(2026,12,25,tzinfo=pub.JST)
ARTICLE='『NTE: Neverness to Everness』Ver.1.6「緋き願いの終曲」配信開始、新Sランクキャラ「ニーシャ」、「エリ」が登場!'
JP_BODY='''● メンテナンス時間：2026年12月23日 07:00～12:00 (JST)
● 新限定Sランクキャラ「ニーシャ」 開放期間：12月23日アップデート後～1月13日06:59 (JST) あわせて開催される「気まぐれギフトイベント」では、報酬を受け取れます。
● 限定Sランクキャラ「イロヒ」復刻 開放期間：12月23日アップデート後～1月13日06:59 (JST)
● 新限定Sランク弧盤「e8=Q#」 開放期間：12月23日アップデート後～1月13日06:59 (JST)
● ニーシャの新コスチューム「白ゆきポンポン」がショップに入荷 割引期間：12月23日アップデート後～2月3日06:59 (JST)
● 新本編ストーリー「鏡の国のカーニバル」 開放時間：Ver.1.6アップデート後
5. 新ブラインドボックス「キャンプ周遊記」登場 イベント期間：12月23日アップデート後～2月3日06:59 (JST)
6. 新イベント
● ログインイベント「7Daysボーナス」 イベント期間：12月23日アップデート後～2月3日06:59 (JST)
● 期間限定イベント「異象盤上戦」 イベント期間：12月23日アップデート後～2月3日06:59 (JST)
● 期間限定イベント「零の相棒」 イベント期間：12月31日06:00～2月3日06:59 (JST)
● 期間限定イベント「スタミナブースト」 イベント期間：12月28日05:00～1月11日04:59 (サーバー時間)
● Ver.1.6「ハンター褒章」詳細 開催期間：12月23日アップデート後～2月2日24:59 (JST)
● Webチャージイベント「ポップトイ特別提供」 イベント期間：12月23日アップデート後～2月3日06:59 (JST)
'''
PRESS_BODY='''<h2>■「ニーシャ」が前半登場</h2>
<p>各ボード・プロジェクト開催期間：2026年12月23日アップデート配信後～2027年1月13日06:59まで</p>
<h2>■人形師「エリ」(CV:声優)が後半に登場</h2><p>Ver.1.6後半限定ボード「人形についての逆説」が開催。</p>
<p>各ボード・プロジェクト開催期間：2027年1月13日アップデート配信後～2027年2月3日06:59まで</p>
<p>前半・イロヒ（異能系統：霊）</p>
<p>復刻ボード・弧盤研究プロジェクト開催期間：2026年12月23日アップデート配信後～2027年1月13日06:59まで</p>
<p>後半・残虹（異能系統：呪）</p>
<p>復刻ボード・弧盤研究プロジェクト開催期間：2027年1月13日アップデート配信後～2027年2月3日06:59まで</p>'''
def jp(body=JP_BODY,lang='ja'):
    return f'<html lang="{lang}"><h1 class="articleTitle">{TITLE}</h1><div class="articleContent">{body}</div></html>'
def publisher(body=PRESS_BODY,image=True):
    pic=f'<img src="{pub.REVIEWED_IMAGE}?size=full">' if image else ''
    return f'<html lang="ja"><h1 id="press-release-title">{ARTICLE}</h1><div id="press-release-body">{body}{pic}</div></html>'

class NTE16Coverage(unittest.TestCase):
    def test_dated_event_categories_and_clocks(self):
        rows={r['name']:r for r in ev.discover_events(jp(),TITLE,URL)}
        self.assertEqual(len(rows),9)
        self.assertEqual(rows['7Daysボーナス']['kind'],'ログイン')
        self.assertEqual(rows['7Daysボーナス']['end'],'2027-02-03')
        self.assertNotIn('start_time',rows['7Daysボーナス'])
        self.assertEqual(rows['零の相棒']['start_time'],'06:00')
        self.assertEqual(rows['Ver.1.6 ハンター褒章']['end'],'2027-02-03')
        self.assertEqual(rows['Ver.1.6 ハンター褒章']['end_time'],'00:59')
        self.assertNotIn('end_time',rows['スタミナブースト'])
        self.assertNotIn('time_zone',rows['スタミナブースト'])
        self.assertIn('JST未確認',rows['スタミナブースト']['end_label'])
        self.assertEqual(rows['気まぐれギフトイベント']['end'],'2027-01-13')
        self.assertNotIn('鏡の国のカーニバル',rows)
        self.assertNotIn('e8=Q#',rows)
        original=[{'id':'x','game':'hsr','name':'未変更','start':'2026-12-01','end':'2027-01-01'}]
        first=ev.merge_reviewed(original,list(rows.values()))
        self.assertEqual(first,ev.merge_reviewed(first,list(rows.values())))
        self.assertIn(original[0],first)
    def test_event_source_and_period_conflict(self):
        for html in [jp(lang='en'),jp(JP_BODY.replace('2026年12月23日 07:00','2026年12月24日 07:00')),
                     jp(JP_BODY.replace('2月2日24:59','2月2日25:59'))]:
            with self.assertRaises(ValueError):
                ev.discover_events(html,TITLE,URL)
    def test_publisher_reviewed_image_and_no_start_clock(self):
        rows=pub.parse(publisher(),ARTICLE,pub.REVIEWED_ARTICLE,TITLE,gacha_nte.parse(jp(),TITLE,URL),START)
        self.assertEqual([r['name'] for r in rows],['エリ','残虹'])
        self.assertEqual(validate('nte',rows),rows)
        for row in rows:
            self.assertEqual((row['start'],row['end'],row['end_time']),('2027-01-13','2027-02-03','06:59'))
            self.assertNotIn('start_time',row)
            self.assertIs(row['start_confirmation_pending'],True)
        unverified=pub.parse(publisher(image=False),ARTICLE,pub.REVIEWED_ARTICLE,TITLE,gacha_nte.parse(jp(),TITLE,URL),START)
        self.assertNotIn('end_time',unverified[0])
        with self.assertRaises(ValueError):
            validate('nte',[dict(rows[0],official_url='https://prtimes.com/main/html/rd/p/000000039.000146167.html')])
    def test_publisher_fail_closed_for_wrong_period_and_no_downgrade(self):
        front=gacha_nte.parse(jp(),TITLE,URL)
        with self.assertRaises(ValueError):
            pub.parse(publisher(PRESS_BODY.replace('2027年2月3日06:59','2027年2月4日06:59',1)),ARTICLE,pub.REVIEWED_ARTICLE,TITLE,front,START)
        rows=pub.parse(publisher(),ARTICLE,pub.REVIEWED_ARTICLE,TITLE,front,START)
        self.assertEqual(pub.parse(publisher(),ARTICLE,pub.REVIEWED_ARTICLE,TITLE,front,dt.datetime(2027,2,3,7,0,tzinfo=pub.JST)),[])
        direct=dict(rows[0],official_url=URL,source_status='公式日本語告知・JST確認済み',start_time='12:00',end='2027-02-02')
        direct.pop('start_confirmation_pending')
        self.assertEqual(reconcile([rows[0]],[direct]),[direct])
        self.assertEqual(reconcile([direct],[rows[0]]),[direct])
    def test_rss_publisher_identity(self):
        xml=f'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="{pub.RSS_NS[1:-1]}" xmlns:dc="{pub.DC[1:-1]}"><item><title>{ARTICLE}</title><link>{pub.REVIEWED_ARTICLE}</link><dc:corp>{pub.COMPANY}</dc:corp><dc:date>2026-12-23T12:00:02+09:00</dc:date></item></rdf:RDF>'
        self.assertEqual(pub.matching_articles(xml,TITLE,'2026-12-23',START),[(ARTICLE,pub.REVIEWED_ARTICLE)])
        with self.assertRaises(ValueError):pub.matching_articles(xml.replace(pub.COMPANY,'Unverified company'),TITLE,'2026-12-23',START)

if __name__=='__main__':unittest.main()
