"""Run the website's Star Rail forecast display logic with deterministic times."""
from pathlib import Path
import shutil
import subprocess
import unittest


HTML = (Path(__file__).resolve().parents[1] / 'index.html').read_text(encoding='utf-8')
SCRIPT = HTML.split('<script>', 1)[1].split('let detailItems=', 1)[0]
FIXTURE = r'''
const before = Date.parse('2026-12-22T23:00:00+09:00');
const releaseClock = Date.parse('2026-12-23T12:00:00+09:00');
const official = {
  id:'hsr-maintenance-official-321', game:'hsr', kind:'メンテナンス',
  name:'Ver.4.8 アップデートメンテナンス（終了予定）',
  start:'2026-12-23', end:'2026-12-23', start_time:'07:00', end_time:'12:00',
  time_zone:'Asia/Tokyo', official_url:'https://www.hoyolab.com/article/321',
};
const banner = {
  game:'hsr', kind:'新キャラ', name:'エレン', start:'2026-12-23', end:'2027-01-13',
  start_time:'13:00', time_zone:'Asia/Tokyo', official_url:'https://www.hoyolab.com/article/800',
  source_status:'HoYoLAB公式認証投稿・Asiaサーバー時刻をJST換算',
};
'''


@unittest.skipUnless(shutil.which('node'), 'browser JS tests require Node')
class WarpCalendarTests(unittest.TestCase):
    def run_js(self, assertions):
        bootstrap = r'''
const assert = require('node:assert/strict');
const el = {};
global.document = {getElementById: id=>el[id]??(el[id]={})};
global.localStorage = {getItem:()=>null};
global.setTimeout = ()=>123;
global.clearTimeout = ()=>{};
'''
        result = subprocess.run(['node', '-e', bootstrap + SCRIPT + FIXTURE + assertions],
                                capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_phase_labels_no_invented_date_or_clock(self):
        self.run_js(r'''
const groups = hsrWarpPreview([],before);
assert.deepEqual(groups.map(g=>g.warps.length),[4,2,2]);
assert.deepEqual(groups.map(g=>g.timing),['時刻未定','開始日時未定','開始日時未定']);
assert.ok(groups.every(g=>g.state==='開催予定'&&!g.forecast));
const html=hsrWarpPreviewMarkup(groups);
assert.match(html,/開催予定<\/strong>｜12\/23 アプデ後・時刻未定/);
assert.match(html,/Ver\.4\.8の公式発表/);
''')

    def test_forecast_only_after_update_group_and_never_running(self):
        self.run_js(r'''
const data = [official,{...official}];
const pristine=JSON.stringify(data);
let groups=hsrWarpPreview(data,releaseClock-1);
assert.deepEqual(groups.map(g=>g.timing),['12:00ごろ（予測・日本時間）','開始日時未定','開始日時未定']);
assert.match(hsrWarpPreviewMarkup(groups),/予測の根拠/);
groups=hsrWarpPreview(data,releaseClock);
assert.equal(groups[0].state,'開催確認待ち');
assert.equal(groups[0].forecast,null);
assert.equal(groups[2].state,'開催予定');
assert.doesNotMatch(hsrWarpPreviewMarkup(groups),/開催中|12:00/);
assert.equal(JSON.stringify(data),pristine);
assert.equal(hsrWarpPreview([],Date.parse('2026-12-24T00:00:00+09:00'))[0].state,'開催確認待ち');
''')

    def test_invalid_and_conflicting_maintenance_do_not_generate_forecast(self):
        self.run_js(r'''
for(const change of [
  {start:'2026-12-22'}, {end:'2026-12-24'}, {start_time:'12:30'},
  {end_time:'12:00\n'}, {end_time:['12:00']}, {end_time:'24:00'},
  {time_zone:'UTC'}, {id:'wiki-123'}, {official_url:'https://invalid.example/article/321'},
  {name:'Ver.4.7 アップデートメンテナンス（終了予定）'},
])assert.equal(hsrWarpPreview([{...official,...change}],before)[0].timing,'時刻未定');
const conflict={...official,official_url:'https://www.hoyolab.com/article/322',
  id:'hsr-maintenance-official-322',end_time:'13:00'};
assert.equal(hsrWarpPreview([official,conflict],before)[0].timing,'時刻未定');
''')

    def test_only_official_timed_pickups_replace_matching_preview_rows(self):
        self.run_js(r'''
assert.equal(hsrWarpPreview([banner],before)[0].warps.length,3);
for(const change of [
  {game:'zzz'}, {start:'2026-10-01'}, {start_time:null,start_label:'アップデート後'},
  {start_time:null,start_label:'13:00 JST'}, {time_zone:null},{official_url:null},
  {source_status:'日本語Wiki・ガチャ日付と記載時刻確認済み'},
])assert.equal(hsrWarpPreview([{...banner,...change}],before)[0].warps.length,4);
''')

    def test_official_pending_period_enriches_preview_without_claiming_launch(self):
        self.run_js(r'''
const row={...banner,name:'ロビン・夏空の歌',start_time:undefined,start_confirmation_pending:true,
  end:'2027-01-13',end_time:'12:59',source_status:'HoYoLAB公式認証投稿・Asiaサーバー時刻をJST換算'};
const weapon={...row,name:'立ち上がり高らかな歌を'};
let groups=hsrWarpPreview([row,weapon],before);
assert.match(groups[1].label,/2026-12-23開始予定/);
assert.match(hsrWarpPreviewMarkup(groups),/終了 2027-01-13 12:59 JST/);
assert.equal(groups[1].state,'開催予定');
assert.equal(hsrWarpPreview([row,weapon],releaseClock)[1].state,'開催予定'); // no maintenance evidence
assert.equal(hsrWarpPreview([row,weapon,official],releaseClock)[1].state,'開催確認待ち');
const launched={...row,start_confirmation_pending:false,start_release_verified:true,
  start_evidence_url:'https://www.hoyolab.com/article/801?lang=ja-jp'};
assert.equal(hsrWarpPreview([launched],releaseClock)[1].warps.length,1);
''')

    def test_nte_preview_never_invents_individual_period(self):
        self.run_js(r'''
const games=new Set(['nte']), types=new Set(['gacha']);
const markup=nteBannerPreviewMarkup([],'2026-12-22',games,types);
assert.match(markup,/ニーシャ/);assert.match(markup,/エリ/);
assert.match(markup,/個別ガチャの開始・終了日時は未確認/);
assert.doesNotMatch(markup,/開催中/);
const row={game:'nte',name:'ニーシャ',kind:'新キャラ',start:'2026-12-23',end:'2027-01-13',official_url:'https://nte.perfectworld.com/jp/article/news/gamenews/20261223/265999.html'};
assert.doesNotMatch(nteBannerPreviewMarkup([row],'2026-12-23',games,types),/ニーシャ/);
assert.equal(nteBannerPreviewMarkup([],'2026-12-22',new Set(),types),'');
assert.equal(nteBannerPreviewMarkup([],'2027-02-15',games,types),'');
''')

    def test_filters_and_stale_preview(self):
        self.run_js(r'''
Date.now=()=>before;
renderHsrWarpPreview();
assert.equal(el.hsrWarpPreview.hidden,false);
assert.match(el.hsrWarpContent.innerHTML,/エレン/);
enabledGames.delete('hsr');
renderHsrWarpPreview();
assert.equal(el.hsrWarpPreview.hidden,true);
enabledGames.add('hsr');
enabledTypes.delete('gacha');
renderHsrWarpPreview();
assert.equal(el.hsrWarpContent.innerHTML,'');
assert.equal(hsrWarpPreview([],Date.parse('2027-03-01T00:00:00+09:00')).length,0);
assert.equal(hsrWarpPreview([],Date.parse('2026-12-10T23:59:00+09:00')).length,0);
''')
