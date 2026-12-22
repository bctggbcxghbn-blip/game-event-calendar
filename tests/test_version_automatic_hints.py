import datetime as dt
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from tools import discover_hsr_version as hsr, reconcile_calendar_versions as sync
from tools.preview_calendar_versions import GAMES, JST

NOW = dt.datetime(2026,12,22,16,tzinfo=JST)
BASE = dict(version=None, status='unverified', version_kind='numeric', region='JP')
WUWA = dict(version='4.0', region='JP', official_url='https://wutheringwaves.kurogames.com/jp/main/news/detail/5928',
            launch_evidence_url='https://wutheringwaves.kurogames.com/jp/main/news/detail/6028',
            evidence_kind='wuwa_maintenance_and_launch_announcement', effective_from=None,
            scheduled_maintenance_start='2026-12-22T05:00:00+09:00', scheduled_maintenance_end='2026-12-22T12:00:00+09:00')
GENSHIN = dict(version='7.3', region='JP', official_url='https://genshin.hoyoverse.com/ja/news/detail/168359',
               evidence_kind='official_release_article_and_maintenance_date', release_date='2026-12-16', effective_from=None)
NTE = dict(version='1.5',region='JP', official_url='https://nte.perfectworld.com/jp/article/news/gamenews/20261109/264951.html',
           evidence_kind='jp_patch_notes_after_maintenance', announced_release_date='2026-11-11',effective_from=None,
           scheduled_maintenance_start='2026-11-11T07:00:00+09:00',scheduled_maintenance_end='2026-11-11T12:00:00+09:00')


def report(game, version, now=NOW, pending=False):
    return dict(game=game, status='undetermined' if pending else 'current_estimate', read_only=True, changed=False, errors=[],
                checked_at=now.isoformat(), candidate=None if pending else version, next=version if pending else None)


def saved():
    return {**{g:dict(BASE) for g in GAMES},'arknights':dict(BASE),'endfield':dict(version='1.7')}


def entry(version, day, released=False):
    day=dt.date.fromisoformat(day)
    when=dt.datetime.combine(day,dt.time(8),JST)
    stamp=when if released else when-dt.timedelta(days=2)
    name='テスト版'+version
    title=f'Ver.{version}「{name}」アップデートについて' if released else f'Ver.{version}アップデートメンテナンスのお知らせ'
    body=f'<p>Ver.{version}「{name}」へようこそ！</p>' if released else f'<p>{day:%Y/%m/%d} 07:00 (JST)にバージョンアップに伴うメンテナンスを実施いたします。</p>'
    return {'post':dict(game_id=6,uid=hsr.hsr.UID,lang='ja-jp',subject=title,
                        post_id=version.replace('.','')+str(int(released)),created_at=int(stamp.timestamp()),content=body),
            'user':dict(uid=hsr.hsr.UID,nickname='崩壊：スターレイル公式',certification=dict(type=1,desc='HonkaiSR Official'))}


def getter(*entries):
    def fetch(endpoint, **params):
        if endpoint=='getNewsList': return {'list':list(entries)}
        return {'post':next(e for e in entries if e['post']['post_id']==params['post_id'])}
    return fetch


class VersionHintsTests(unittest.TestCase):
    def test_current_and_same_day_pending_do_not_replace_confirmed_fields(self):
        outcomes={'genshin': report('genshin',GENSHIN), 'wuwa':report('wuwa',WUWA,pending=True), 'nte':report('nte',NTE)}
        base=saved()
        proposed, info=sync.reconcile(base,outcomes,NOW)
        for game, version, label in [('genshin','7.3','（推定）'),('wuwa','4.0','（開始確認待ち）'),('nte','1.5','（推定）')]:
            self.assertEqual(proposed[game]['version'],None)
            self.assertEqual(proposed[game]['discovered_version']['version'],version)
            self.assertEqual(info['games'][game]['display_if_applied'],'Ver.'+version+label)
        self.assertEqual(proposed['endfield'],base['endfield'])
        self.assertEqual(proposed['arknights'],base['arknights'])
        self.assertEqual(sync.reconcile(proposed,outcomes,NOW)[0],proposed)

    def test_malformed_future_conflicting_or_stale_results_never_publish(self):
        base=saved()
        bad=[
            report('wuwa',dict(WUWA,launch_evidence_url=None),pending=True),
            report('wuwa',dict(WUWA,scheduled_maintenance_start='2026-12-23T05:00:00+09:00'),pending=True),
            report('wuwa',WUWA), # release day is not current estimate
            dict(report('genshin',GENSHIN),errors=['conflict']),
            report('genshin',dict(GENSHIN,official_url='https://fake.example/ja/news/detail/1')),
            report('genshin',dict(GENSHIN,evidence_kind=None)),
            report('genshin',dict(GENSHIN,release_date='2026-12-23')),
            report('genshin',GENSHIN,NOW-dt.timedelta(hours=1)),
        ]
        for outcome in bad:
            with self.subTest(outcome=outcome):
                self.assertEqual(sync.reconcile(base,{outcome['game']:outcome},NOW)[0],base)

    def test_no_regression_or_override_and_hold_last_hint(self):
        base=saved()
        base['genshin'].update(manual_override=True)
        self.assertEqual(sync.reconcile(base,{'genshin':report('genshin',GENSHIN)},NOW)[0],base)
        base=saved()
        base['genshin']['discovered_version']=dict(version='7.4')
        self.assertEqual(sync.reconcile(base,{'genshin':report('genshin',GENSHIN)},NOW)[0],base)
        self.assertEqual(sync.reconcile(base,{},NOW)[0],base)

    def test_hsr_verified_publisher_and_next_version_transition(self):
        rows=[entry('4.7','2026-11-11'),entry('4.7','2026-11-11',True),
              entry('4.8','2026-12-23'),entry('4.8','2026-12-23',True)]
        result=hsr.discover(NOW,getter(*rows))
        self.assertEqual(result['candidate']['version'],'4.7')
        self.assertEqual(result['next']['version'],'4.8')
        self.assertEqual(sync.discovered_version('hsr',result,NOW)['version'],'4.7')
        tomorrow=NOW+dt.timedelta(days=1)
        result=hsr.discover(tomorrow,getter(*rows))
        self.assertIsNone(result['candidate'])
        self.assertEqual(sync.discovered_version('hsr',result,tomorrow)['status'],'availability_unconfirmed')
        later=tomorrow+dt.timedelta(days=1)
        result=hsr.discover(later,getter(*rows))
        self.assertEqual(sync.discovered_version('hsr',result,later)['version'],'4.8')

    def test_hsr_fails_closed_without_verified_welcome_or_exact_maintenance(self):
        old=entry('4.7','2026-11-11')
        release=entry('4.7','2026-11-11',True)
        release['post']['content']='<p>Ver.4.8は今後配信予定です。</p>'
        self.assertTrue(hsr.discover(NOW,getter(old,release))['errors'])
        release['user']['certification']['type']=0
        self.assertIsNone(hsr.discover(NOW,getter(old,release))['candidate'])

    @unittest.skipUnless(shutil.which('node'),'Node unavailable')
    def test_browser_label_distinguishes_estimate_pending_stale_and_confirmed(self):
        html=Path('index.html').read_text()
        js=html[html.index('function validVersion(row)'):html.index('if(document.createElement')]
        proposed,_=sync.reconcile(saved(),{'genshin':report('genshin',GENSHIN),'wuwa':report('wuwa',WUWA,pending=True)},NOW)
        rows=[proposed['genshin'],proposed['wuwa'],dict(BASE,discovered_version=dict(proposed['genshin']['discovered_version'],checked_at='2026-12-18T12:00:00+09:00')),
              dict(BASE,discovered_version=dict(proposed['genshin']['discovered_version'],announced_release_date='2026-12-23'))]
        js+="\nDate.now=()=>Date.parse('2026-12-22T16:00:00+09:00'); console.log(JSON.stringify(JSON.parse(process.argv[1]).map(versionLabel)));"
        result=subprocess.run(['node','-e',js,json.dumps(rows)],capture_output=True,text=True,check=True)
        self.assertEqual(json.loads(result.stdout),['Ver.7.3（推定）','Ver.4.0（開始確認待ち）','Ver.7.3（前回取得・更新停止中）','Ver.未確認'])

class NtePreloadTests(unittest.TestCase):
    def test_preload_replaces_only_pending_metadata_and_never_current(self):
        from tools import discover_nte_version as n
        from test_nte_version_dry_run import listing, article, PAST,T15
        url='https://nte.perfectworld.com/jp/article/news/gamebroad/20261221/265727.html'
        title='Ver.1.6 PC版事前ダウンロード開始'
        pages={n.NEWS:listing((PAST,T15)),PAST:article(T15,'Ver.1.5「架空の旧版」','2026年11月11日'),
               n.BROADCAST:listing((url,title)),
               url:f'<html lang="ja"><h1 class="articleTitle">{title}</h1><div class="articleContent">Ver.1.6「緋き願いの終曲」のPC版事前ダウンロードを開始されました。<br>アップデートメンテナンス日時:2026年12月23日 07:00 - 12:00 (JST)</div></html>'}
        before=n.discover(now=NOW,get=pages.__getitem__,get_broadcast=pages.__getitem__)
        self.assertEqual(before['candidate']['version'],'1.5')
        self.assertEqual(before['next']['version'],'1.6')
        self.assertEqual(sync.discovered_version('nte',before,NOW)['version'],'1.5')
        for now in (NOW+dt.timedelta(days=1),NOW+dt.timedelta(days=2)):
            result=n.discover(now=now,get=pages.__getitem__,get_broadcast=pages.__getitem__)
            self.assertIsNone(result['candidate'])
            self.assertEqual(sync.discovered_version('nte',result,now)['status'],'availability_unconfirmed')
