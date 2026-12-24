import copy
import datetime as dt
import json
import unittest

from tools import discover_wuwa_launch as launch
from tools import reconcile_calendar_versions as sync
from tools.preview_calendar_versions import GAMES

NOW=dt.datetime(2026,12,25,2,tzinfo=launch.JST)
BASE={g:dict(version=None,status='unverified',version_kind='numeric',region='JP') for g in GAMES}


def fixture():
    row=dict(version='4.0',release_name='夕映えの郷、消えぬ傷跡',region='JP',
             official_url='https://wutheringwaves.kurogames.com/jp/main/news/detail/5928',
             launch_evidence_url='https://wutheringwaves.kurogames.com/jp/main/news/detail/6028',
             announced_release_date='2026-12-22',effective_from=None,
             evidence_kind='wuwa_maintenance_and_launch_announcement',
             scheduled_maintenance_start='2026-12-22T05:00:00+09:00',
             scheduled_maintenance_end='2026-12-22T12:00:00+09:00')
    outcome=dict(game='wuwa',status='current_estimate',candidate=row,next=None,read_only=True,changed=False,
                 checked_at=NOW.isoformat(),errors=[])
    vid,title,wording=launch.REVIEWED[(row['version'],row['release_name'],row['announced_release_date'])]
    url=launch.WATCH+vid
    meta={'videoDetails':dict(videoId=vid,title=title,channelId=launch.CHANNEL,shortDescription=wording),
          'microformat':{'playerMicroformatRenderer':dict(canonicalUrl=url,externalVideoId=vid,
                          ownerChannelName='Wuthering Waves',publishDate='2026-12-21T20:00:02-08:00',
                          isUnlisted=False)}}
    return outcome,url,meta


def as_page(meta):
    return '<script>var ytInitialPlayerResponse = '+json.dumps(meta,ensure_ascii=False)+';</script>'


class WuWaPublisherLaunch(unittest.TestCase):
    def test_reviewed_video_confirms_without_playable_clock(self):
        outcome,url,meta=fixture()
        actual=launch.corroborate(outcome,NOW,{url:as_page(meta)}.__getitem__)
        self.assertEqual(actual['status'],'current')
        proposed,report=sync.reconcile(BASE,{'wuwa':actual},NOW)
        self.assertEqual(proposed['wuwa']['release_name'],outcome['candidate']['release_name'])
        self.assertEqual(proposed['wuwa']['status'],'official')
        self.assertEqual(proposed['wuwa']['effective_from'],NOW.isoformat())
        self.assertEqual(proposed['wuwa']['publisher_published_at'],'2026-12-22T13:00:02+09:00')
        self.assertIsNone(proposed['wuwa']['playable_from'])
        self.assertEqual(proposed['wuwa']['evidence_urls'][-1],url)

    def test_wrong_identity_future_and_preview_wording_refused(self):
        outcome,url,meta=fixture()
        for key,value in [('channelId','UCwrong'),('videoId','abcdefghijk'),
                          ('title','Wuthering Waves Version 3.8 Opening Cinematics'),
                          ('shortDescription','New chapter is coming soon!')]:
            bad=copy.deepcopy(meta);bad['videoDetails'][key]=value
            self.assertEqual(launch.corroborate(outcome,NOW,{url:as_page(bad)}.__getitem__),outcome)
        for key,value in [('canonicalUrl','https://example.com'),('isUnlisted',True),
                          ('publishDate','2026-12-21T18:00:00-08:00')]:
            bad=copy.deepcopy(meta);bad['microformat']['playerMicroformatRenderer'][key]=value
            self.assertEqual(launch.corroborate(outcome,NOW,{url:as_page(bad)}.__getitem__),outcome)
        self.assertEqual(launch.corroborate(outcome,dt.datetime(2026,12,22,11,tzinfo=launch.JST),
                                          {url:as_page(meta)}.__getitem__),outcome)
        self.assertEqual(launch.corroborate(outcome,dt.datetime(2026,12,22,12,30,tzinfo=launch.JST),
                                          {url:as_page(meta)}.__getitem__),outcome)

    def test_generic_future_version_requires_exact_title_and_body(self):
        outcome,_,_=fixture()
        outcome['candidate']['version']='4.1'
        outcome['candidate']['release_name']='新しい版本'
        vid='abcdefghijk'
        title='Wuthering Waves Version 4.1 is now live!'
        url=launch.WATCH+vid
        ns=launch.NAMESPACES
        atom=f"""<feed xmlns="{ns['a']}" xmlns:yt="{ns['yt']}" xmlns:media="{ns['m']}">
        <author><name>Wuthering Waves</name><uri>{launch.CHANNEL_URL}</uri></author>
        <entry><id>yt:video:{vid}</id><yt:videoId>{vid}</yt:videoId><yt:channelId>{launch.CHANNEL}</yt:channelId>
        <author><uri>{launch.CHANNEL_URL}</uri></author><link rel="alternate" href="{url}"/>
        <published>2026-12-22T04:00:02Z</published><updated>2026-12-22T04:00:02Z</updated>
        <title>{title}</title><media:group><media:title>{title}</media:title>
        <media:description>{title}</media:description></media:group></entry></feed>"""
        result=launch.corroborate(outcome,NOW,{launch.FEED:atom}.__getitem__)
        self.assertEqual(result['status'],'current')
        for bad in [atom.replace('is now live!','arrives soon!'), atom.replace(launch.CHANNEL, 'UCwrong'),
                    atom.replace('2026-12-22T04:00:02Z','2026-12-23T04:00:02Z')]:
            self.assertEqual(launch.corroborate(outcome,NOW,{launch.FEED:bad}.__getitem__),outcome)

    def test_invalid_proof_or_newer_hint_not_promoted(self):
        outcome,url,meta=fixture()
        result=launch.corroborate(outcome,NOW,{url:as_page(meta)}.__getitem__)
        for changes in [dict(source_url=launch.WATCH+'abcdefghijk'),
                        dict(source_url='https://www.youtube.com.evil/watch?v=pFtrVt8lUbs'),
                        dict(playable_from=NOW.isoformat()),
                        dict(availability_confirmed_at='2026-12-22T12:00:00+09:00')]:
            bad=dict(result,candidate=dict(result['candidate'],**changes))
            self.assertEqual(sync.reconcile(BASE,{'wuwa':bad},NOW)[0],BASE)
        old=copy.deepcopy(BASE);old['wuwa']['discovered_version']={'version':'4.1'}
        self.assertEqual(sync.reconcile(old,{'wuwa':result},NOW)[0],old)

    def test_failed_source_does_not_replace_estimate(self):
        outcome,url,meta=fixture()
        def unavailable(_): raise OSError('offline')
        result=launch.corroborate(outcome,NOW,unavailable)
        self.assertEqual(result['candidate'],outcome['candidate'])
        self.assertEqual(result['status'],'current_estimate')
