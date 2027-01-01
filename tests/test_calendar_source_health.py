import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import update_events
from tools import calendar_source_health as health

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT/'index.html').read_text(encoding='utf-8').split('<script>',1)[1].split('let detailItems=',1)[0]


def event(game, name):
    return {'id':game+'-event', 'game':game, 'kind':'event',
            'name':name, 'start':'2026-12-18', 'end':'2026-12-20'}


class CalendarSourceHealthTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.state=self.root/'job.json'
        self.old=[event('genshin','旧原神'), event('wuwa','旧鳴潮')]
        self.write('events.json', self.old)
        for name in health.FILES[1:]:
            self.write(name, {'wuwa':{'previous': True}})
        health.init(self.root, self.state)

    def write(self, name, data):
        (self.root/name).write_text(json.dumps(data), encoding='utf-8')

    def read(self, name):
        return json.loads((self.root/name).read_bytes())

    def test_failed_game_rolls_back_and_other_game_runs(self):
        self.write('events.json',[event('genshin','旧原神'),event('wuwa','鳴潮途中')])
        snapshot=(self.root/'events.json').read_bytes()
        proc=[sys.executable,'-c',"from pathlib import Path;Path('events.json').write_text('broken');raise SystemExit(7)"]
        self.assertFalse(health.run_source(self.root,self.state,'wuwa',proc))
        self.assertEqual((self.root/'events.json').read_bytes(),snapshot)
        marker=[sys.executable,'-c',"from pathlib import Path;Path('should-not-run').touch()"]
        self.assertFalse(health.run_source(self.root,self.state,'wuwa',marker))
        self.assertFalse((self.root/'should-not-run').exists())
        newer=[event('genshin','新原神'),event('wuwa','鳴潮途中')]
        ok=[sys.executable,'-c',f"from pathlib import Path;Path('events.json').write_text({json.dumps(newer)!r},encoding='utf-8')"]
        self.assertTrue(health.run_source(self.root,self.state,'genshin',ok))
        self.write('versions_ja.json',{'wuwa':{'tentative': True},'genshin':{'version':'7.3'}})
        health.freeze_failed_games(self.root,self.state)
        self.assertEqual(self.read('events.json'),[newer[0],self.old[1]])
        self.assertEqual(self.read('versions_ja.json'),{'wuwa':{'previous':True},'genshin':{'version':'7.3'}})
        self.assertEqual(self.read('update_status.json'),{'schema':1,'stopped_games':['wuwa']})
        old_mtime=(self.root/'update_status.json').stat().st_mtime_ns
        health.freeze_failed_games(self.root,self.state)
        self.assertEqual((self.root/'update_status.json').stat().st_mtime_ns,old_mtime)
        health.init(self.root,self.state)
        health.freeze_failed_games(self.root,self.state)
        self.assertEqual(self.read('update_status.json')['stopped_games'],[])

    def test_gacha_hold_does_not_rollback_other_events(self):
        newer=[event('genshin','新原神'),event('wuwa','新鳴潮')]
        self.write('events.json',newer)
        self.write('official-gacha-report.json',{'games':{'genshin':{'status':'held'},
                                                         'wuwa':{'status':'ready'}}})
        health.freeze_failed_games(self.root,self.state)
        self.assertEqual(self.read('events.json'),newer)
        self.assertEqual(self.read('update_status.json'),
                         {'schema':1,'stopped_games':[],'gacha_stopped_games':['genshin']})
        self.write('official-gacha-report.json',{'games':{'genshin':{'status':'ready'}}})
        health.freeze_failed_games(self.root,self.state)
        self.assertEqual(self.read('update_status.json'),{'schema':1,'stopped_games':[]})

    def test_arknights_wiki_hold_is_separate_and_recovers(self):
        newer=[*self.old,event('arknights','公式ガチャ')]
        self.write('events.json',newer)
        self.write('official-gacha-report.json',{'games':{'arknights':{'status':'ready','wiki_status':'held'}}})
        health.freeze_failed_games(self.root,self.state)
        self.assertEqual(self.read('events.json'),newer)
        self.assertEqual(self.read('update_status.json'),{'schema':1,'stopped_games':[],'wiki_stopped_games':['arknights']})
        self.write('official-gacha-report.json',{'games':{'arknights':{'status':'held','wiki_status':'ready'}}})
        health.freeze_failed_games(self.root,self.state)
        self.assertEqual(self.read('update_status.json'),{'schema':1,'stopped_games':[],'gacha_stopped_games':['arknights']})
        self.write('official-gacha-report.json',{'games':{'arknights':{'status':'ready','wiki_status':'ready'}}})
        health.freeze_failed_games(self.root,self.state)
        self.assertEqual(self.read('update_status.json'),{'schema':1,'stopped_games':[]})

    def test_wuwa_wiki_verified_defer_retains_official_updates_and_recovers(self):
        # Exercise real V46 and the production wrapper with an offline V44
        # subprocess that emits the verified, no-write rate-limit report.
        runner=self.root/health.WUWA_WIKI_RUNNER
        runner.parent.mkdir(parents=True)
        shutil.copy2(ROOT/health.WUWA_WIKI_RUNNER,runner)
        child=runner.with_name('wuwa_wiki_auto_runner_v44.py')
        child.write_text(
            "import json; from pathlib import Path; "
            "p=Path('.reports/wuwa-v44/report.json'); p.parent.mkdir(parents=True); "
            "p.write_text(json.dumps({'status':'failed','exit_code':3,'rate_limits':1,"
            "'errors':['STOP INDEX_ERROR HTTP_429 NO_WRITES']})); "
            "print('RATE_LIMIT HTTP_429 page=index attempt=1'); "
            "print('STOP INDEX_ERROR HTTP_429 NO_WRITES'); raise SystemExit(3)",
            encoding='utf8')
        newer=[self.old[0],self.old[1],dict(event('wuwa','公式新規'),id='new')]
        self.write('events.json',newer)
        self.write('versions_ja.json',{'wuwa':{'version':'4.0'}})
        self.assertTrue(health.run_source(self.root,self.state,'wuwa',[sys.executable,str(runner)]))
        self.assertEqual(health.load_state(self.state)['failed'],{})
        self.assertTrue(health.run_source(self.root,self.state,'wuwa',[sys.executable,'-c',
                         "from pathlib import Path;Path('later-source-ran').touch()"]))
        self.assertTrue((self.root/'later-source-ran').is_file())
        health.freeze_failed_games(self.root,self.state)
        self.assertEqual(self.read('events.json'),newer)
        self.assertEqual(self.read('versions_ja.json'),{'wuwa':{'version':'4.0'}})
        self.assertEqual(self.read('update_status.json'),
                         {'schema':1,'stopped_games':[],'wiki_stopped_games':['wuwa']})
        health.init(self.root,self.state)
        child.write_text("raise SystemExit(0)",encoding='utf8')
        self.assertTrue(health.run_source(self.root,self.state,'wuwa',[sys.executable,str(runner)]))
        health.freeze_failed_games(self.root,self.state)
        self.assertEqual(self.read('update_status.json'),{'schema':1,'stopped_games':[]})

    def test_wuwa_defer_with_writes_or_wrong_source_fails_closed(self):
        runner=self.root/health.WUWA_WIKI_RUNNER
        runner.parent.mkdir(parents=True)
        runner.write_text("from pathlib import Path;Path('versions_ja.json').write_text('{}');raise SystemExit(75)")
        self.assertFalse(health.run_source(self.root,self.state,'wuwa',[sys.executable,str(runner)]))
        self.assertEqual(self.read('versions_ja.json'),{'wuwa':{'previous':True}})
        health.freeze_failed_games(self.root,self.state)
        self.assertEqual(self.read('update_status.json'),{'schema':1,'stopped_games':['wuwa']})
        health.init(self.root,self.state)
        self.assertFalse(health.run_source(self.root,self.state,'wuwa',[sys.executable,'-c','raise SystemExit(75)']))

    def test_feed_failure_is_local_and_other_feed_runs(self):
        self.write('sources.json',{'feeds':[{'game':'wuwa','url':'https://example.test/w'},
                                          {'game':'genshin','url':'https://example.test/g'}]})
        row=event('genshin','フィード更新')
        row['url']='https://example.test/article'
        with mock.patch.dict(os.environ,{'CALENDAR_SOURCE_HEALTH':'1','RUNNER_TEMP':str(self.root)}), \
             mock.patch.object(health,'state_path',return_value=self.state), \
             mock.patch.object(update_events,'ROOT',self.root), \
             mock.patch.object(update_events,'download',side_effect=[OSError('test failure'),json.dumps([row])]):
            update_events.main()
        self.assertEqual(set(health.load_state(self.state)['failed']),{'wuwa'})
        self.assertIn('フィード更新',[x['name'] for x in self.read('events.json')])

    def test_timeout_restores_bytes_and_missing_script_is_not_hidden(self):
        baseline=(self.root/'events.json').read_bytes()
        cmd=[sys.executable,'-c',"from pathlib import Path;import time;Path('events.json').write_text('partial');time.sleep(30)"]
        self.assertFalse(health.run_source(self.root,self.state,'hsr',cmd,timeout=.25))
        self.assertEqual((self.root/'events.json').read_bytes(),baseline)
        with self.assertRaises(FileNotFoundError):
            health.run_source(self.root,self.state,'zzz',['/no/such/program'])

    @unittest.skipUnless(shutil.which('node'),'requires Node')
    def test_actual_display_resolves_global_partial_and_unknown(self):
        boot="""const assert=require('node:assert/strict');const els={};
global.document={getElementById:id=>els[id]??(els[id]={})};
global.localStorage={getItem:()=>null};
"""
        checks="""
const now=Date.parse('2026-12-19T10:00:00+09:00');
const ok={head_branch:'main',status:'completed',conclusion:'success',created_at:'2026-12-19T00:01:00Z'};
const failed={...ok,conclusion:'failure'};
const partial={schema:1,stopped_games:['wuwa','__proto__']};
assert.match(calendarHealthText(ok,partial,now),/更新停止中：鳴潮/);
assert.match(calendarHealthText(failed,partial,now),/^更新停止中｜定期更新/);
assert.match(calendarHealthText(null,null,now),/確認できません/);
assert.equal(calendarHealthText(ok,{schema:1,stopped_games:[]},now),'');
assert.match(calendarHealthText(ok,{schema:1,stopped_games:[],gacha_stopped_games:['genshin']},now),/ガチャ情報の更新停止中：原神/);
assert.match(calendarHealthText(ok,{schema:1,stopped_games:[],wiki_stopped_games:['wuwa','__proto__']},now),/^Wiki情報の更新停止中：鳴潮.*公式情報/);
assert.match(calendarHealthText(ok,{schema:1,stopped_games:['genshin'],wiki_stopped_games:['wuwa']},now),/更新停止中：原神.*Wiki情報の更新停止中：鳴潮/);
assert.doesNotMatch(calendarHealthText(ok,{schema:1,stopped_games:['wuwa'],wiki_stopped_games:['wuwa']},now),/Wiki情報/);
const mark={game:'endfield',kind:'新キャラガチャ',id:'official-gacha-endfield-abc',name:'ロッシ',start:'2026-12-16',end:null,open_end_checked_on:'2026-12-22',source_status:'公式開始日確認済み・終了日未定',end_note:'次回メンテ前',official_url:'https://endfield.gryphline.com/ja-jp/news/123'};
assert.match(openEndGachaMarkup([mark],'2026-12-22',new Set(['endfield']),new Set(['gacha']),new Set()),/ロッシ/);
assert.equal(openEndGachaMarkup([mark],'2026-12-25',new Set(['endfield']),new Set(['gacha']),new Set()),'');
assert.equal(openEndGachaMarkup([mark],'2026-12-22',new Set(['endfield']),new Set(['gacha']),new Set([mark.id])),'');

assert.match(calendarHealthText(ok,null,now+37*3600000),/更新遅延中/);
(async()=>{
  Date.now=()=>now;
  global.fetch=async(url)=>({ok:true,json:async()=>url===UPDATE_RUNS_URL?{workflow_runs:[ok]}:partial});
  await loadCalendarHealth();
  assert.match(els.calendarUpdateText.textContent,/鳴潮/);
  assert.equal(els.calendarUpdateStatus.hidden,false);
  global.fetch=async(url)=>({ok:true,json:async()=>url===UPDATE_RUNS_URL?{workflow_runs:[ok]}:{schema:1,stopped_games:[]}});
  await loadCalendarHealth();
  assert.equal(els.calendarUpdateStatus.hidden,true);
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
        result=subprocess.run(['node','-'],input=boot+SCRIPT+checks,encoding='utf8',
                              capture_output=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)
