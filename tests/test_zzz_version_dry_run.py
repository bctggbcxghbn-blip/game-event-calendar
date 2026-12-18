from datetime import datetime
from html import escape
import json
import unittest

from tools.discover_zzz_version import (
    APP_ID, CLAN_ID, CLAN_STEAM_ID, JST, LIST_URL, run_dry,
)

ID = '667252863011917055'
NEXT = '667252863011917056'
NOW = datetime(2026, 12, 17, 20, 47, tzinfo=JST)


def entry(gid=ID, version='3.4', start='2026/12/02 07:00',
          end='2027/01/13 07:00', suffix='アップデート詳細', event_type=14):
    headline = f'Ver.{version}「テスト用」{suffix}'
    body = (
        f'【アップデート開始日時】\n{start}（JST）\n'
        f'Ver.{version}は{end}（JST）をもって終了となります。\n'
        'イベント期間：2026/12/23 11:00（JST）～2027/02/24 06:59（JST）'
    )
    return {
        'gid': gid, 'event_type': event_type, 'appid': APP_ID, 'clan_steamid': CLAN_STEAM_ID,
        'event_name': headline, 'published': 1, 'hidden': 0, 'unlisted': 0,
        'announcement_body': {'headline': headline, 'body': body, 'clanid': CLAN_ID,
                              'language': 10, 'event_gid': gid, 'hidden': 0},
    }


def blob(attribute, data):
    return '<div ' + attribute + '="' + escape(json.dumps(data), quote=True) + '"></div>'


def listing(*entries, forward=True):
    return blob('data-initialevents', {
        'forwardComplete': forward,
        'documents': [{'unique_id': e['gid'], 'appid': APP_ID, 'clanid': int(CLAN_ID),
                       'event_type': e['event_type']} for e in entries],
        'events': entries,
    })


class TestZZZVersionDryRun(unittest.TestCase):
    def dry_run(self, rows, detail=None, now=NOW):
        if detail is None:
            detail = blob('data-partnereventstore', [entry()])
        self.urls = []

        def get_page(url):
            self.urls.append(url)
            return rows if url == LIST_URL else detail

        out = run_dry(now=now, get_page=get_page)
        self.assertTrue(out['read_only'])
        self.assertFalse(out['changed'])
        return out

    def test_current_version_ignores_future_and_general_event_dates(self):
        preview = entry(gid=NEXT, version='3.5', suffix='予告番組', event_type=11)
        future = entry(gid='667252863011917057', version='3.5', start='2027/01/13 07:00',
                       end='2027/02/24 07:00')
        out = self.dry_run(listing(preview, future, entry()))
        self.assertEqual(out['status'], 'current_estimate')
        candidate = out['candidate']
        self.assertEqual(candidate['version'], '3.4')
        self.assertEqual(candidate['release_date'], '2026-12-02')
        self.assertEqual(candidate['maintenance_start'], '2026-12-02T07:00:00+09:00')
        self.assertIsNone(candidate['playable_from'])
        self.assertEqual(candidate['expires_at'], '2027-01-13T07:00:00+09:00')
        self.assertEqual(self.urls, [LIST_URL, candidate['source_url']])
        self.assertTrue(candidate['source_url'].endswith(f'/{ID}?l=japanese'))

    def test_publisher_news_type_28_can_be_real_release(self):
        e = entry(event_type=28)
        self.assertEqual(self.dry_run(listing(e), blob('data-partnereventstore', [e]))['status'],
                         'current_estimate')

    def test_maintenance_day_or_exact_expiry_fails_closed(self):
        for now in (datetime(2026, 12, 2, 20, 0, tzinfo=JST),
                    datetime(2027, 1, 13, 7, 0, tzinfo=JST)):
            self.assertIsNone(self.dry_run(listing(entry()), now=now)['candidate'])
            self.assertEqual(self.urls, [LIST_URL])

    def test_wrong_app_wrong_publisher_wrong_language(self):
        for field, value in (('appid', 89999), ('clan_steamid', '0')):
            e = dict(entry(), **{field: value})
            self.assertIsNone(self.dry_run(listing(e))['candidate'])
        for field, value in (('language', 0), ('clanid', '1234')):
            e = entry()
            e['announcement_body'][field] = value
            self.assertIsNone(self.dry_run(listing(e))['candidate'])

    def test_japanese_preview_only_is_not_current(self):
        e = entry(suffix='事前ダウンロード開始＆アップデートのお知らせ')
        self.assertIsNone(self.dry_run(listing(e))['candidate'])
        self.assertEqual(self.urls, [LIST_URL])

    def test_two_active_versions_fail_closed(self):
        both = listing(entry(), entry(gid=NEXT, version='3.5'))
        self.assertIsNone(self.dry_run(both)['candidate'])

    def test_detail_mismatch_fails_closed(self):
        mismatch = blob('data-partnereventstore', [entry(end='2027/01/14 07:00')])
        self.assertIsNone(self.dry_run(listing(entry()), mismatch)['candidate'])

    def test_incomplete_listing_or_js_shell_fails_closed(self):
        for text in (listing(entry(), forward=False), '<div id="app"></div>'):
            self.assertIsNone(self.dry_run(text)['candidate'])

    def test_conflicting_dates_fails_closed(self):
        e = entry()
        e['announcement_body']['body'] += '\nVer.3.4は2027/01/14 07:00（JST）をもって終了'
        self.assertIsNone(self.dry_run(listing(e))['candidate'])


if __name__ == '__main__':
    unittest.main()
