"""Timezone presentation and final publication gate regressions (offline)."""
import json
from html.parser import HTMLParser
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import calendar_update_audit_v56 as quality

TIMEZONE_ASSERTIONS = r'''
const check=(value,message)=>{if(!value)throw Error(message)};
const base={id:'test',game:'endfield',name:'確認済み',kind:'イベント',start:'2026-11-05',end:null,start_time:'12:00'};
for(const [zone,clock] of [['UTC+8','13:00 JST'],['アジアサーバー時間（UTC+8）','13:00 JST'],['UTC','21:00 JST'],['JST','12:00 JST'],['Asia/Tokyo','12:00 JST'],['UTC+9','12:00 JST']]){
  const e={...base,time_zone:zone};const original=JSON.stringify(e);
  const view=calendarEvent(e);
  check(eventTime(view,'start')===clock,zone);
  check(calendarEvent(view)===view,'idempotent view');
  check(JSON.stringify(e)===original,'source mutation');
}
for(const zone of [undefined,'','サーバー時間','server (unverified)','America/Unknown']){
  const e={...base,time_zone:zone};check(eventTime(e,'start')==='12:00（タイムゾーン未確認）','unknown zone');
  check(calendarEvent(e).start===e.start,'unknown date');
}
const late={...base,start_time:'23:30',time_zone:'UTC+8'};
const lateView=calendarEvent(late);
check(lateView.start==='2026-11-06'&&lateView.end===null,'UTC8 next date');
check(eventTime(lateView,'start')==='00:30 JST','next date clock');
check(eventTime(calendarEvent(lateView),'start')==='00:30 JST','double conversion');
check(detailText({...lateView,displayStart:lateView.start,displayEnd:lateView.start}).includes('開始：2026-11-06 00:30 JST'),'detail next date');
start=lateView.start;
check(displayItems([lateView])[0].segments[0].displayEnd===lateView.start,'start marker date');
const prior=calendarEvent({...base,start_time:'00:30',time_zone:'UTC+10'});
check(prior.start==='2026-11-04'&&eventTime(prior,'start')==='23:30 JST','previous date');
const period=calendarEvent({...late,end:'2026-11-06',end_time:'23:59'});
check(period.start==='2026-11-06'&&period.end==='2026-11-07','both date boundaries');
for(const [stamp,day,clock] of [['2026-11-05T23:30:00+08:00','2026-11-06','00:30 JST'],['2026-11-05T18:30:00.123Z','2026-11-06','03:30 JST'],['2026-11-05T12:00:00+09:00','2026-11-05','12:00 JST']]){
  const e={...base,start_time:stamp,time_zone:'UTC+8'};
  check(calendarEvent(e).start===day&&eventTime(calendarEvent(e),'start')===clock,'explicit ISO offset');
}
const naive={...base,start_time:'2026-11-05T23:30:00'};
check(eventTime(naive,'start').includes('タイムゾーン未確認'),'naive timestamp');
check(eventTime({...base,start_time:undefined,start_label:'アップデート後'},'start')==='アップデート後','official label');
for(const game of ['genshin','wuwa','hsr','zzz','nte','arknights','endfield']){
  for(const kind of ['イベント','ガチャ']){
    const e={...base,game,kind,end:'2026-11-10',time_zone:'Asia/Tokyo'};
    const v=calendarEvent(e);start=v.start;
    check(v.start===e.start&&v.end===e.end,'existing dates');
    check(displayItems([v])[0].segments[0].displayEnd===e.end,'existing period');
  }
}
'''


STATUS_ASSERTIONS = r"""
const assert=require('node:assert/strict');
const at=(value)=>Date.parse(value+'+09:00');
const banner=(extra={})=>({id:'banner',game:'zzz',name:'ガチャ',kind:'ガチャ',start:'2027-01-01',end:'2027-01-12',start_time:'13:00',end_time:'15:59',time_zone:'JST',...extra});
const exact=banner();
for(const row of [exact,calendarEvent(exact)]){
  assert.equal(eventStatus(row,at('2027-01-01T12:59:59')),'upcoming');
  assert.equal(eventStatus(row,at('2027-01-01T13:00:00')),'active');
  assert.equal(eventStatus(row,at('2027-01-12T15:59:59')),'active');
  assert.equal(eventStatus(row,at('2027-01-12T16:00:00')),'ended');
}
const ark=['アフリッサ','ケルン','ペドロ'].map(name=>banner({id:name,name,game:'arknights',start:'2026-12-17',end:'2026-12-31',start_time:'16:00',end_time:'03:59'}));
assert.deepEqual(calendarStats(ark,at('2026-12-31T22:52:00')),{active:0,upcoming:0,ended:3});
const offset=banner({start:'2026-12-31',start_time:'23:30',end:'2027-01-01',end_time:'23:59',time_zone:'UTC+8'});
for(const row of [offset,calendarEvent(offset)]){
  assert.equal(eventStatus(row,at('2027-01-01T00:29:59')),'upcoming');
  assert.equal(eventStatus(row,at('2027-01-01T00:30:00')),'active');
  assert.equal(eventStatus(row,at('2027-01-02T00:59:59')),'active');
  assert.equal(eventStatus(row,at('2027-01-02T01:00:00')),'ended');
}
const stamped=banner({start_time:'2027-01-01T04:00:00Z',end_time:'2027-01-12T06:59:12.250Z',time_zone:undefined});
assert.equal(eventStatus(stamped,at('2027-01-01T12:59:59')),'upcoming');
assert.equal(eventStatus(stamped,at('2027-01-12T15:59:12.250')),'active');
assert.equal(eventStatus(stamped,at('2027-01-12T15:59:12.251')),'ended');
const unknown=banner({time_zone:undefined});
const dateOnly=banner({start_time:undefined,end_time:undefined});
for(const row of [unknown,dateOnly,banner({start_time:undefined,end_time:undefined,start_label:'アップデート後'})]){
  assert.equal(eventStatus(row,at('2027-01-01T00:00:00')),'active');
  assert.equal(eventStatus(row,at('2027-01-12T23:59:59')),'active');
  assert.equal(eventStatus(row,at('2027-01-13T00:00:00')),'ended');
}
const marker=banner({end:null,end_time:undefined});
assert.equal(eventStatus(marker,at('2027-01-01T12:59:59')),'upcoming');
assert.equal(eventStatus(marker,at('2027-01-01T13:00:00')),'unconfirmed');
const pending=banner({start_confirmation_pending:true});
assert.equal(eventStatus(pending,at('2027-01-02T13:00:00')),'upcoming');
assert.equal(eventStatus(pending,at('2027-01-12T16:00:00')),'ended');
assert.equal(eventStatus({...marker,start_confirmation_pending:true},at('2027-01-01T14:00:00')),'upcoming');
assert.equal(JSON.stringify(exact),JSON.stringify(banner()),'no source mutation');
"""

UI_BOOTSTRAP = r"""
const assert=require('node:assert/strict');
const els=new Map(),storage=new Map();
global.document={getElementById(id){
  if(!els.has(id))els.set(id,{innerHTML:'',textContent:'',style:{setProperty(){}},classList:{toggle(){}},
    setAttribute(){},insertAdjacentHTML(){},showModal(){this.open=true},close(){this.open=false}});
  return els.get(id);
}};
global.localStorage={getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)};
global.setTimeout=()=>1;global.clearTimeout=()=>{};
"""

HIDE_AND_STATS_ASSERTIONS = r"""
start='2026-12-28';days=31;
let now=Date.parse('2026-12-31T22:52:00+09:00');
Date.now=()=>now;
const base={game:'zzz',kind:'ガチャ',start:'2026-12-02',end:'2027-01-12',end_time:'15:59',time_zone:'JST'};
const names=['サンブリンガー','ロビン','夢幻の黒炎','流麗なる星々の歌'];
events=names.map((name,index)=>calendarEvent({...base,id:'gacha-'+index,name}));
events.push(calendarEvent({id:'ordinary',game:'zzz',name:'個別イベント',kind:'イベント',start:'2026-12-31',end:'2026-12-31',start_time:'00:00',end_time:'03:59',time_zone:'JST'}));
const panels=['hsrWarpPreview','wuwaConvenePreview','nteBannerPreview','openEndGacha','hsrVersionEndEvents'];
for(const id of panels)$(id).open=false;
render();
assert.ok(panels.every(id=>$(id).open===false));
$('wuwaConvenePreview').open=true;
render();
assert.equal($('wuwaConvenePreview').open,true);
assert.ok(panels.filter(id=>id!=='wuwaConvenePreview').every(id=>$(id).open===false));
assert.match($('stats').innerHTML,/<strong>4<\/strong>開催中/);
assert.match($('stats').innerHTML,/<strong>1<\/strong>終了/);
const click=id=>$('tracks').onclick({target:{closest:()=>({dataset:{id}})}});
const [key,item]=[...detailItems].find(([,row])=>row.groupItems?.length===4);
assert.equal(item.groupItems.length,4);
click(key);
assert.equal($('hideCurrentEvent').textContent,'このガチャグループを非表示');
$('hideCurrentEvent').onclick();
assert.deepEqual([...hiddenEvents],names.map((_,index)=>'gacha-'+index));
assert.deepEqual(JSON.parse(localStorage.getItem('timelinePrefs')).hiddenEvents,[...hiddenEvents]);
assert.ok(![...detailItems.values()].some(row=>type(row)==='gacha'));
assert.ok([...detailItems.values()].some(row=>row.id==='ordinary'));
assert.equal($('dlg').open,false);
showEvent('gacha-1');
assert.deepEqual([...detailItems.values()].filter(row=>type(row)==='gacha').flatMap(row=>row.groupItems.map(x=>x.id)),['gacha-1']);
showAllHidden();
assert.equal([...detailItems.values()].find(row=>row.groupItems?.length===4).groupItems.length,4);
const ordinaryKey=[...detailItems].find(([,row])=>row.id==='ordinary')[0];
click(ordinaryKey);$('hideCurrentEvent').onclick();
assert.deepEqual([...hiddenEvents],['ordinary']);
assert.equal([...detailItems.values()].find(row=>row.groupItems?.length===4).groupItems.length,4);
now=Date.parse('2027-01-12T15:59:59+09:00');refreshStats();
assert.match($('stats').innerHTML,/<strong>4<\/strong>開催中/);
now=Date.parse('2027-01-12T16:00:00+09:00');refreshStats();
assert.match($('stats').innerHTML,/<strong>0<\/strong>開催中/);
assert.match($('stats').innerHTML,/<strong>4<\/strong>終了/);
"""


COUNTDOWN_ASSERTIONS = r"""
start='2027-01-01';days=31;
let now=Date.parse('2027-01-12T15:59:59+09:00');
Date.now=()=>now;
const row=(extra={})=>calendarEvent({id:'alice',game:'zzz',name:'アリス',kind:'ガチャ',start:'2027-01-01',end:'2027-01-12',start_time:'13:00',end_time:'15:59',time_zone:'JST',...extra});
const alice=row(), weapon=row({id:'weapon',name:'音動機',kind:'武器・装備ガチャ'});
events=[alice,weapon];
render();
assert.match($('tracks').innerHTML,/<em class="countdown-badge">あと0日<\/em>/);
const [[id,group]]=detailItems;
assert.equal(group.groupItems.length,2);
assert.equal(countdownLabel(group,now),'あと0日');
const countdown={textContent:'あと0日',hidden:false}, attrs={};
const bar={dataset:{id,baseLabel:'ゼンゼロ｜アリス / 音動機｜ガチャ'},querySelector:()=>countdown,setAttribute:(key,value)=>attrs[key]=value};
$('tracks').querySelectorAll=()=>[bar];
$('hsrWarpPreview').open=true;document.activeElement=bar;
const oldMarkup=$('tracks').innerHTML;
now=Date.parse('2027-01-12T16:00:00+09:00');refreshStats();
assert.equal(countdown.hidden,true);assert.equal(countdown.textContent,'');
assert.equal(attrs['aria-label'],bar.dataset.baseLabel);
assert.equal($('tracks').innerHTML,oldMarkup,'timer does not rebuild lanes');
assert.equal(document.activeElement,bar);
assert.equal($('hsrWarpPreview').open,true);
assert.match($('stats').innerHTML,/<strong>2<\/strong>終了/);
const dateOnly=row({id:'unknown-clock',end_time:undefined});
assert.equal(countdownLabel({...alice,groupItems:[alice,dateOnly]},now),'あと0日');
assert.equal(countdownLabel({...alice,groupItems:[alice,dateOnly]},Date.parse('2027-01-13T00:00:00+09:00')),'');
const clipped=row({kind:'チャレンジ',end:'2027-01-19'});
assert.equal(countdownLabel({...clipped,displayEnd:'2027-01-12'},now),'あと7日');
assert.equal(countdownLabel(row({end:null}),now),'');
now=Date.parse('2027-01-11T16:00:00+09:00');refreshStats();
assert.equal(countdown.hidden,false);assert.equal(countdown.textContent,'あと1日');
assert.match(attrs['aria-label'],/あと1日$/);
"""

ZZZ_OVERVIEW_ASSERTIONS = r"""
const overview={id:'zzz-official-47989076-ガチャ',game:'zzz',kind:'ガチャ',name:'V3.4 Limited-Time Channels (Phase II)',start:'2027-01-01',end:'2027-01-21',official_url:'https://www.hoyolab.com/article/47989076'};
const row=(name,kind,end,id)=>({id,game:'zzz',name,kind,start:'2027-01-01',end,start_time:'13:00',end_time:'15:59',time_zone:'JST',official_url:'https://zenless.hoyoverse.com/ja-jp/news/168538',source_status:'公式日本語告知・JST確認済み'});
const rows=[row('アリス','ガチャ（新規・復刻未確認）','2027-01-12','alice'),row('十面百錬の星','武器・装備ガチャ','2027-01-12','alice-weapon'),row('カフカ','ガチャ（新規・復刻未確認）','2027-01-21','kafka'),row('蜘蛛の遺せる楽章','武器・装備ガチャ','2027-01-21','kafka-weapon')];
assert.equal(coveredZzzPhaseOverview(overview,rows),true);
for(let i=0;i<rows.length;i++){
  assert.equal(coveredZzzPhaseOverview(overview,rows.filter((_,j)=>i!==j)),false);
  for(const change of [{end_time:undefined},{time_zone:'UTC+8'},{start_confirmation_pending:true},{official_url:'https://example.com/'}]){
    const different=rows.map((r,j)=>i===j?{...r,...change}:r);
    assert.equal(coveredZzzPhaseOverview(overview,different),false);
  }
}
for(const change of [{id:'other'},{official_url:'https://www.hoyolab.com/article/99999999'},{end_time:'15:59'},{end:'2027-01-20'}]){
  assert.equal(coveredZzzPhaseOverview({...overview,...change},rows),false);
}
// Run the actual entry point with mocked network, including legacy saved source.
global.fetch=async url=>({ok:true,json:async()=>url.startsWith('./events.json')?[overview,...rows]:{}});
localStorage.setItem('sevenGameEvents',JSON.stringify([overview]));
(async()=>{
  await load();
  assert.equal(events.length,4);assert.ok(!events.some(r=>r.id===overview.id));
  assert.equal(publishedEventRows.length,5);
  start='2027-01-01';days=31;render();
  const groups=[...detailItems.values()].filter(r=>r.game==='zzz'&&type(r)==='gacha');
  assert.equal(groups.length,2);
  assert.equal(groups.find(r=>r.name.includes('カフカ')).groupItems.length,2);
  assert.equal(eventTime(groups.find(r=>r.name.includes('カフカ')),'end'),'15:59 JST');
  assert.equal(calendarStats(events,Date.parse('2027-01-21T16:00:00+09:00')).active,0);
  global.fetch=async url=>({ok:true,json:async()=>url.startsWith('./events.json')?[overview,...rows.slice(0,3)]:{}});
  await load();assert.ok(events.some(r=>r.id===overview.id));
})().catch(e=>{console.error(e);process.exitCode=1});
"""


class RuntimeTests(unittest.TestCase):
    def test_preview_panels_are_collapsed_by_default(self):
        class Panels(HTMLParser):
            def __init__(self):
                super().__init__()
                self.panels={}
            def handle_starttag(self,tag,attrs):
                attrs=dict(attrs)
                if tag=='details' and attrs.get('class')=='hsr-warp-preview':
                    self.panels[attrs['id']]=attrs
        parser=Panels()
        parser.feed((ROOT/'index.html').read_text(encoding='utf-8'))
        self.assertEqual(set(parser.panels),{'hsrWarpPreview','wuwaConvenePreview',
            'nteBannerPreview','openEndGacha','hsrVersionEndEvents'})
        for attrs in parser.panels.values():
            self.assertNotIn('open',attrs)
            self.assertIn('hidden',attrs)

    def test_display_conversion_is_applied_when_loading(self):
        html = (ROOT / 'index.html').read_text(encoding='utf-8')
        self.assertIn('.map(calendarEvent);render()', html)

    def test_timezone_display_javascript(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('Node unavailable; assertions can also run in a JS runtime')
        html = (ROOT / 'index.html').read_text(encoding='utf-8')
        script = html.split('<script>')[1].split('let detailItems=')[0]
        bootstrap = 'global.document={getElementById:()=>({})};global.localStorage={getItem:()=>null};\n'
        subprocess.run([node, '-e', bootstrap + script + TIMEZONE_ASSERTIONS], check=True, capture_output=True, text=True)

    def test_status_respects_confirmed_timezones_and_unknown_boundaries(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('Node required for browser status regression')
        html = (ROOT / 'index.html').read_text(encoding='utf-8')
        script = html.split('<script>')[1].split('let detailItems=')[0]
        bootstrap = 'global.document={getElementById:()=>({})};global.localStorage={getItem:()=>null};\n'
        result = subprocess.run([node, '-e', bootstrap + script + STATUS_ASSERTIONS],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_group_hide_click_and_live_status_refresh(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('Node required for browser visibility regression')
        html = (ROOT / 'index.html').read_text(encoding='utf-8')
        script = html.split('<script>', 1)[1].split('render();load();loadVersions();', 1)[0]
        result = subprocess.run([node, '-e', UI_BOOTSTRAP + script + HIDE_AND_STATS_ASSERTIONS],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('setInterval(refreshStats,60*1000)', html)

    def test_countdown_uses_real_end_and_refreshes_without_rerender(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('Node required for countdown regression')
        html = (ROOT / 'index.html').read_text(encoding='utf-8')
        script = html.split('<script>', 1)[1].split('render();load();loadVersions();', 1)[0]
        result = subprocess.run([node, '-e', UI_BOOTSTRAP + script + COUNTDOWN_ASSERTIONS],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_zzz_overview_suppressed_only_with_full_verified_detail_set(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('Node required for announcement regression')
        html = (ROOT / 'index.html').read_text(encoding='utf-8')
        script = html.split('<script>', 1)[1].split('render();load();loadVersions();', 1)[0]
        result = subprocess.run([node, '-e', UI_BOOTSTRAP + script + ZZZ_OVERVIEW_ASSERTIONS],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_workflow_final_gate_after_all_imports(self):
        workflow = (ROOT / '.github/workflows/update.yml').read_text(encoding='utf-8')
        gate = workflow.index('      - name: Audit calendar update quality V56 (read-only)')
        commit = workflow.index('      - name: Commit changes')
        for line in workflow[:commit].splitlines():
            if 'run: python ' in line and ('--apply' in line or any(script in line for script in (
                'update_events.py', 'import_v92.py', 'wiki_hsr_import.py', 'wiki_hsr_gacha.py',
                'hsr_official_asia_apply.py', 'hsr_official_import.py', 'hsr_maintenance_import.py'))):
                self.assertLess(workflow.index(line), gate, line)
        self.assertLess(gate, commit)
        self.assertLess(gate, workflow.index('      - name: Publish calendar Actions summary V58'))
        gate_block = workflow[gate:workflow.index('      - name:', gate + 10)]
        self.assertIn('calendar_update_audit_v56.py --strict', gate_block)
        self.assertNotIn('continue-on-error', gate_block)
        commit_block = workflow[commit:]
        self.assertNotIn('if: always()', commit_block)
        self.assertNotIn('continue-on-error', commit_block)

    def test_workflow_python_and_node_and_regressions(self):
        workflow = (ROOT / '.github/workflows/update.yml').read_text(encoding='utf-8')
        self.assertIn("python-version: '3.12'", workflow)
        self.assertIn("node-version: '22'", workflow)
        for name in ('test_endfield_unknown_end.py', 'test_calendar_runtime.py'):
            self.assertIn("-p '" + name + "'", workflow)
        self.assertLess(workflow.index('uses: actions/setup-node@'), workflow.index("-p 'test_endfield_unknown_end.py'"))

    def test_update_schedule_three_times_daily_and_serialized(self):
        workflow = (ROOT / '.github/workflows/update.yml').read_text(encoding='utf-8')
        schedule = workflow.split('  schedule:\n', 1)[1].split('  workflow_dispatch:', 1)[0]
        crons = [line.strip() for line in schedule.splitlines() if line.strip().startswith('- cron:')]
        self.assertEqual(crons, ["- cron: '17 0,4,10 * * *'"])
        self.assertIn('  workflow_dispatch:', workflow)
        self.assertIn('concurrency:\n  group: game-events-update\n  cancel-in-progress: false', workflow)

    def test_verification_workflow_cannot_publish(self):
        workflow = (ROOT / '.github/workflows/verify-calendar.yml').read_text(encoding='utf-8')
        self.assertIn("- 'codex/verify-calendar-*'", workflow)
        self.assertIn("if: github.event_name == 'pull_request' || github.event_name == 'workflow_dispatch' || startsWith(github.ref, 'refs/heads/codex/verify-calendar-')", workflow)
        self.assertIn('workflow_dispatch:', workflow)
        self.assertIn('contents: read', workflow)
        self.assertIn('tools/verify_calendar.py --baseline origin/main', workflow)
        self.assertIn("github.event_name == 'pull_request' && '--allow-index-change'", workflow)
        for forbidden in ('contents: write', 'git push', 'git commit', 'deploy-pages', '--apply', 'schedule:'):
            self.assertNotIn(forbidden, workflow)

    def test_final_gate_strict_rejects_bad_data_but_allows_markers(self):
        marker = dict(id='marker', game='endfield', name='確認済み', kind='イベント',
                      start='2026-11-05', end=None, source_status='公式開始日確認済み・終了日未定',
                      end_note='次回メンテナンス前', official_url='https://endfield.gryphline.com/ja-jp/news/1234')
        for invalid in (False, True):
            with self.subTest(invalid=invalid), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                event = dict(marker, end='2026-02-30') if invalid else marker
                path = root / 'events.json'
                path.write_text(json.dumps([event]), encoding='utf-8')
                before = path.read_bytes()
                with patch.object(quality, 'ROOT', root), patch.object(quality, 'REPORT_DIR', root / 'reports'), patch.object(quality, 'load_previous', return_value=None), patch.object(sys, 'argv', ['audit', '--strict']):
                    if invalid:
                        with self.assertRaises(SystemExit) as raised:
                            quality.main()
                        self.assertEqual(raised.exception.code, 1)
                    else:
                        quality.main()
                self.assertEqual(path.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
