import datetime as dt
import copy
import json
import unittest
from xml.sax.saxutils import escape

from tools import discover_publisher_launch as launch
from tools import reconcile_calendar_versions as sync
from tools.preview_calendar_versions import GAMES

NOW = dt.datetime(2026, 12, 23, 20, tzinfo=launch.JST)
DAY = '2026-12-23'
BASE = {g: dict(version=None, status='unverified', version_kind='numeric', region='JP') for g in GAMES}


def sample(game, version=None, name=None):
    cid, author, title = launch.PUBLISHERS[game]
    version = version or {'hsr':'4.8','nte':'1.6','genshin':'7.3'}[game]
    name = name or {'hsr':'フィルムから来た旅人','nte':'緋き願いの終曲','genshin':'彼女が愛する世界'}[game]
    url = 'https://prtimes.com/main/html/rd/p/000000001.' + cid.zfill(9) + '.html'
    published = DAY + 'T13:00:02+09:00'
    row = dict(version=version, release_name=name, region='JP', announced_release_date=DAY,
               effective_from=None, evidence_kind=launch.KINDS[game],
               scheduled_maintenance_start=DAY+'T07:00:00+09:00')
    if game == 'genshin':
        row.update(official_url='https://genshin.hoyoverse.com/ja/news/detail/168359')
        body = f'HoYoverseは、{title}において、本日2026年12月23日(水)にVer.{version}「{name}」をリリースしました。'
    elif game == 'hsr':
        row.update(official_url='https://www.hoyolab.com/article/47911800?lang=ja-jp',
                   maintenance_evidence_url='https://www.hoyolab.com/article/47893861?lang=ja-jp')
        body = f'HoYoverseは、{title}において、2026年12月23日（水）より、Ver.{version}「{name}」へアップデートしたことをお知らせいたします。'
    else:
        row.update(official_url='https://nte.perfectworld.com/jp/article/news/gamenews/20261221/265737.html',
                   scheduled_maintenance_end=DAY+'T12:00:00+09:00')
        body = f'Hotta Studioは、{title}（以下、『NTE』）の最新アップデートVer.{version}「{name}」が本日2026年12月23日(水)より配信開始することをお知らせいたします。'
    headline = title + '正式配信'
    meta = dict(**{'@type':'NewsArticle'}, headline=headline, mainEntityOfPage={'@id':url},
                datePublished='2026-12-23 13:00:02', author={'name':author}, publisher={'name':'PR TIMES'})
    rss = f'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="{launch.RSS}" xmlns:dc="{launch.DC}"><item><title>{escape(headline)}</title><link>{url}</link><description>{escape(body)}</description><dc:corp>{author}</dc:corp><dc:date>{published}</dc:date></item></rdf:RDF>'
    html = f'<html lang="ja"><script type="application/ld+json">{json.dumps([meta],ensure_ascii=False)}</script><div id="press-release-body"><p>{escape(body)}</p></div></html>'
    pages = {f'https://prtimes.com/companyrdf.php?company_id={cid}':rss, url:html}
    outcome = dict(game=game, status='unverified', checked_at=NOW.isoformat(), read_only=True,
                   changed=False, errors=[], next=dict(row,status='availability_unconfirmed'), candidate=None)
    return outcome, pages, url


class PublisherLaunchTests(unittest.TestCase):
    def test_past_date_confirmation_and_future_next_is_not_lost(self):
        future = dict(version='8.0',status='scheduled',announced_release_date='2027-01-12')
        for game in ('genshin','hsr','nte'):
            outcome,pages,url=sample(game)
            outcome.update(candidate=dict(outcome['next'],status='current_estimate'),
                           next=future,status='current_estimate')
            now=NOW+dt.timedelta(days=2)
            verified=launch.corroborate(game,outcome,now,pages.__getitem__)
            self.assertEqual(verified['next'],future)
            self.assertEqual(verified['status'],'current')
            final, report=sync.reconcile(BASE,{game:verified},now)
            self.assertEqual(final[game]['status'],'official')
            self.assertEqual(final[game]['checked_at'],now.isoformat())
            self.assertIsNone(final[game]['playable_from'])

    def test_both_publishers_confirm_same_day_without_inventing_playable_time(self):
        for game in ('hsr','nte','genshin'):
            with self.subTest(game=game):
                outcome,pages,url=sample(game)
                confirmed=launch.corroborate(game,outcome,NOW,pages.__getitem__)
                self.assertEqual(confirmed['status'],'current')
                proposed, report = sync.reconcile(BASE,{game: confirmed},NOW)
                self.assertEqual(report['games'][game]['decision'],'eligible')
                self.assertEqual(proposed[game]['version'],outcome['next']['version'])
                self.assertIsNone(proposed[game]['playable_from'])
                self.assertEqual(proposed[game]['effective_from'],NOW.isoformat())
                self.assertEqual(proposed[game]['evidence_urls'][-1],url)
                self.assertEqual(sync.reconcile(proposed,{game:confirmed},NOW)[0],proposed)
                self.assertIsNone(outcome['candidate'])

    def test_truncated_rss_description_does_not_hide_verified_genshin_article(self):
        outcome,pages,url=sample('genshin')
        rss_url='https://prtimes.com/companyrdf.php?company_id=96124'
        pages[rss_url] = pages[rss_url].replace('Ver.7.3「彼女が愛する世界」をリリースしました。','Ver.7.3「彼女が愛する世界...')
        self.assertEqual(launch.corroborate('genshin',outcome,NOW,pages.__getitem__)['status'],'current')

    def test_future_release_and_publisher_timestamp_do_not_confirm(self):
        for game in ('hsr','nte','genshin'):
            outcome,pages,url=sample(game)
            for now in (NOW-dt.timedelta(days=1), NOW.replace(hour=11)):
                self.assertEqual(launch.corroborate(game,outcome,now,pages.__getitem__),outcome)

    def test_other_company_wrong_title_wrong_date_announcement_and_untrusted_url(self):
        for game in ('hsr','nte','genshin'):
            outcome,pages,url=sample(game)
            for bad in (
                pages[url].replace(launch.PUBLISHERS[game][1],'偽物'),
                pages[url].replace('2026年12月23日','2026年12月24日'),
                pages[url].replace('アップデートしたこと','アップデート予定であること').replace('配信開始すること','配信予定であること').replace('リリースしました','リリース予定です'),
                pages[url].replace('lang="ja"','lang="en"'),
                pages[url].replace(url,url.replace('prtimes.com','prtimes.com.evil')),
                pages[url].replace('13:00:02','13:00:03'),
            ):
                result=launch.corroborate(game,outcome,NOW,dict(pages,**{url:bad}).__getitem__)
                self.assertEqual(result['status'],'unverified')

    def test_invalid_or_wrong_publisher_proof_cannot_write(self):
        for game in ('hsr','nte','genshin'):
            outcome,pages,url=sample(game)
            verified=launch.corroborate(game,outcome,NOW,pages.__getitem__)
            for changes in (
                dict(source_url='https://prtimes.com.evil/main/html/rd/p/000000001.000096124.html'),
                dict(source_url='https://prtimes.com/main/html/rd/p/000000001.000012345.html'),
                dict(publisher_published_at='2026-12-24T13:00:02+09:00'),
                dict(availability_confirmed_at='2026-12-23T10:00:00+09:00'),
                dict(playable_from=NOW.isoformat()),
            ):
                bad=dict(verified,candidate=dict(verified['candidate'],**changes))
                self.assertEqual(sync.reconcile(BASE,{game:bad},NOW)[0],BASE)

    def test_previous_confirmed_manual_or_newer_hint_preserved(self):
        game='hsr'; outcome,pages,url=sample(game)
        verified=launch.corroborate(game,outcome,NOW,pages.__getitem__)
        for override in (dict(manual_override=True),dict(discovered_version={'version':'4.9'}),dict(version='4.9',status='official')):
            old=copy.deepcopy(BASE);old[game].update(override)
            self.assertEqual(sync.reconcile(old,{game:verified},NOW)[0],old)

    def test_source_failure_preserves_original_conservative_decision(self):
        for game in ('hsr','nte','genshin'):
            outcome,pages,url=sample(game)
            def offline(_): raise OSError('offline')
            result=launch.corroborate(game,outcome,NOW,offline)
            self.assertEqual(result['status'],outcome['status'])
            self.assertEqual(result['next'],outcome['next'])
