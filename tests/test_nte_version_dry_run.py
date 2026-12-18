import datetime as dt
from unittest import TestCase
from unittest.mock import patch

from tools.discover_nte_version import JST, NEWS, discover, main

PAST = 'https://nte.perfectworld.com/jp/article/news/gamenews/20261109/123.html'
FUTURE = 'https://nte.perfectworld.com/jp/article/news/gamenews/20261221/124.html'
BAD = 'https://nte.perfectworld.com/jp/article/news/gamenews/20261201/125.html'
T15 = 'Ver.1.5「架空の旧版」アップデートのお知らせ'
T16 = 'Ver.1.6「架空の次版」アップデートのお知らせ'


def listing(*rows):
    return ''.join(f'<a href="{url}"><h2 class="title">{title}</h2></a>'
                   for url, title in rows)


def article(title, mark, date, *, language='ja'):
    return f'''<html lang="{language}"><h1 class="articleTitle">{title}</h1>
      <p class="articleDate">2026.11.09</p>
      <div class="articleContent"><p>メンテナンス完了後、新{mark}
      をお楽しみいただけます。<br>メンテナンス時間: {date} 07:00 - 12:00 (JST)</p></div></html>'''.replace(mark + '\n      ', mark)


class DiscoverNteTests(TestCase):
    def setUp(self):
        self.now = dt.datetime(2026, 12, 17, 16, tzinfo=JST)
        self.pages = {
            NEWS: listing((PAST, T15), (FUTURE, T16), (BAD, 'Ver.1.7創作イベント'),
                          ('https://example.org/elsewhere.html', T16)),
            PAST: article(T15, 'Ver.1.5「架空の旧版」', '2026年11月11日'),
            FUTURE: article(T16, 'Ver.1.6「架空の次版」', '2026年12月23日'),
        }

    def run_discovery(self):
        return discover(now=self.now, get=self.pages.__getitem__)

    def test_current_and_preview_ignore_upload_date_and_promotional_title(self):
        report = self.run_discovery()
        self.assertEqual(report['status'], 'current_estimate')
        self.assertEqual(report['candidate']['version'], '1.5')
        self.assertEqual(report['candidate']['announced_release_date'], '2026-11-11')
        self.assertIsNone(report['candidate']['effective_from'])
        self.assertEqual(report['next']['version'], '1.6')
        self.assertEqual(report['next']['status'], 'preview')
        self.assertTrue(report['read_only'])
        self.assertFalse(report['changed'])
        self.assertEqual(report['errors'], [])

    def test_same_day_maintenance_does_not_prove_release(self):
        self.now = dt.datetime(2026, 12, 23, 16, tzinfo=JST)
        report = self.run_discovery()
        self.assertIsNone(report['candidate'])
        self.assertEqual(report['next']['version'], '1.6')

    def test_version_announcement_only_stays_preview(self):
        self.pages[NEWS] = listing((FUTURE, T16))
        self.assertEqual(self.run_discovery()['status'], 'preview')

    def test_wrong_version_in_article_refuses_current(self):
        self.pages[FUTURE] = article(T16, 'Ver.1.7「架空の次版」', '2026年12月23日')
        report = self.run_discovery()
        self.assertIsNone(report['candidate'])
        self.assertEqual(report['status'], 'unverified')
        self.assertTrue(report['errors'])

    def test_wrong_language_refuses_current(self):
        self.pages[PAST] = article(T15, 'Ver.1.5「架空の旧版」', '2026年11月11日', language='en')
        self.assertIsNone(self.run_discovery()['candidate'])

    def test_cli_has_no_write_mode(self):
        with patch('sys.stderr'):
            with self.assertRaises(SystemExit) as exc:
                main([])
        self.assertEqual(exc.exception.code, 2)
        with patch('tools.discover_nte_version.discover', return_value=self.run_discovery()), patch('sys.stdout'):
            self.assertEqual(main(['--dry-run']), 0)
