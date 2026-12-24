import unittest
from unittest import mock
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from games.wuwa import wuwa_wiki_auto_runner_v43 as v43
from games.wuwa.wuwa_wiki_runner_v46 import safe_rate_limit_abort
from games.wuwa.wuwa_wiki_auto_runner_v44 import parse_log

class TestV46(unittest.TestCase):
    def setUp(self):
        self.report = {'status':'failed','exit_code':4,'rate_limits':3,'errors':['STOP_VERSION_ERROR Ver3.7 RuntimeError(HTTP_429) NO_WRITES']}
        self.log = 'RATE_LIMIT HTTP_429\nSTOP_VERSION_ERROR Ver3.7 HTTP_429 NO_WRITES\n'
    def test_safe_429(self):
        self.assertTrue(safe_rate_limit_abort(4,self.report,self.log))
    def test_other_errors_fail(self):
        self.assertFalse(safe_rate_limit_abort(2,self.report,self.log))
        self.assertFalse(safe_rate_limit_abort(4,self.report,'STOP_VERSION_ERROR HTTP_429'))
        self.assertFalse(safe_rate_limit_abort(4,None,self.log))
    def test_success_not_classified(self):
        self.assertFalse(safe_rate_limit_abort(0,self.report,self.log))

    def test_real_v43_rate_limit_log(self):
        for stage in ('VERSION', 'INDEX', 'NEXT_PROBE'):
            with self.subTest(stage=stage):
                log = ('RATE_LIMIT HTTP_429 page=Ver3.8 attempt=1\n'
                       f"STOP {stage}_ERROR Ver3.8 RuntimeError('HTTP_429: abort; stale cache never used for apply') NO_WRITES\n")
                self.assertTrue(safe_rate_limit_abort(4, parse_log(log, 4), log))

    def test_real_non_rate_limit_failure_not_skipped(self):
        log = 'STOP VERSION_ERROR Ver3.8 RuntimeError(HTTP_500) NO_WRITES\n'
        self.assertFalse(safe_rate_limit_abort(4, parse_log(log, 4), log))

    def test_429_does_not_retry(self):
        with TemporaryDirectory() as tmp, mock.patch.object(v43.urllib.request, 'urlopen',
                side_effect=HTTPError('https://wikiwiki.jp/w-w/', 429, 'Too Many Requests',
                                      {'Retry-After':'3600'},None)) as fetch, \
                mock.patch.object(v43.time,'sleep') as sleep:
            with self.assertRaisesRegex(RuntimeError,'HTTP_429'):
                v43.fetch('',Path(tmp),6,retries=2,pause=3)
            self.assertEqual(fetch.call_count,1)
            sleep.assert_not_called()

if __name__ == '__main__': unittest.main()
