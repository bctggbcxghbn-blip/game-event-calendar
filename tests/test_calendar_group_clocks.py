"""Runtime regression for grouped gacha clocks (offline JS)."""
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from tools import reconcile_wuwa_40_memo as memo

ROOT = Path(__file__).resolve().parents[1]
BOOT = """const assert=require('node:assert/strict');
global.document={getElementById:()=>({})};global.localStorage={getItem:()=>null};
global.setTimeout=()=>1;global.clearTimeout=()=>{};
"""

ASSERTIONS = r"""
start='2026-12-15'; days=31;
const base={game:'wuwa',kind:'共鳴者集音（イベント）',start:'2026-12-22',end:'2027-01-14'};
const row=(name,extra={})=>({...base,id:name,name,...extra});
function segment(rows){
  const views=rows.map(calendarEvent);
  const segments=displayItems(views).flatMap(lane=>lane.segments);
  assert.equal(segments.length,1);
  assert.equal(segments[0].groupItems.length,rows.length);
  return segments[0];
}
const known=row('公式キャラ',{start_time:'12:00',end_time:'10:59',time_zone:'JST'});
const unknown=row('時刻未確認キャラ');
for(const rows of [[known,unknown],[unknown,known]]){
  const item=segment(rows), text=detailText(item);
  assert.equal(eventTime(item,'start'),'対象別（時刻未確認あり）');
  assert.equal(eventTime(item,'end'),'対象別（時刻未確認あり）');
  assert.match(text,/開始：2026-12-22 対象別（時刻未確認あり）/);
  assert.match(text,/終了：2027-01-14 対象別（時刻未確認あり）/);
  assert.match(text,/公式キャラ：12:00 JST/);
  assert.match(text,/公式キャラ：10:59 JST/);
  assert.match(text,/時刻未確認キャラ：時刻未確認/);
  assert.doesNotMatch(text,/時刻未確認キャラ：(?:12:00|10:59) JST/);
}
const different=row('別時計',{start_time:'12:00',end_time:'15:59',time_zone:'JST'});
const grouped=segment([known,different]), mixed=detailText(grouped);
assert.match(mixed,/開始：2026-12-22 12:00 JST/);
assert.match(mixed,/終了：2027-01-14 対象別（時刻が異なる）/);
assert.match(mixed,/終了時刻（対象別）：公式キャラ：10:59 JST \/ 別時計：15:59 JST/);
assert.doesNotMatch(mixed,/開始時刻（対象別）/);
const same=row('同じ時刻',{start_time:'11:00',end_time:'09:59',time_zone:'UTC+8'});
const uniform=detailText(segment([known,same]));
assert.match(uniform,/開始：2026-12-22 12:00 JST/);
assert.match(uniform,/終了：2027-01-14 10:59 JST/);
assert.doesNotMatch(uniform,/対象別/);
const dateOnly=detailText(segment([unknown,row('日付のみ')]));
assert.match(dateOnly,/開始：2026-12-22 時刻未確認/);
assert.match(dateOnly,/終了：2027-01-14 時刻未確認/);
assert.doesNotMatch(dateOnly,/対象別/);
const label=row('ラベル',{start_label:'アップデート後'});
assert.match(detailText(segment([label,unknown])),/ラベル：アップデート後/);
assert.match(detailText(segment([label,row('同ラベル',{start_label:'アップデート後'})])),/開始：2026-12-22 アップデート後/);
const unverifiedZone=row('地域未確認',{start_time:'12:00',end_time:'10:59'});
assert.match(detailText(segment([known,unverifiedZone])),/地域未確認：10:59（タイムゾーン未確認）/);
const marker=row('終了未定',{end:null,end_note:'次回メンテ前'});
const oneDay=row('日付のみ単日',{end:base.start});
const segments=displayItems([oneDay,marker].map(calendarEvent)).flatMap(lane=>lane.segments);
assert.equal(segments.length,2);
assert.match(detailText(segments.find(s=>s.id==='終了未定')),/終了：未定（開始日のみ表示）/);
assert.match(detailText(segments.find(s=>s.id==='日付のみ単日')),/終了：2026-12-22 時刻未確認/);
// Input data are still untouched after creating UI views and grouped details.
assert.equal(known.start_time,'12:00');
assert.equal(unknown.end_time,undefined);
assert.equal(known.groupItems,undefined);
"""

MEMO_ASSERTIONS = r"""
start='2026-12-15';days=31;
const rows=JSON.parse(process.argv[1]);
const segments=displayItems(rows.map(calendarEvent)).flatMap(lane=>lane.segments);
assert.equal(segments.length,1);
const item=segments[0], text=detailText(item);
assert.match(text,/開始：2026-12-22 時刻未確認/);
assert.match(text,/終了：2027-01-14 対象別（時刻未確認あり）/);
assert.match(text,/とこしえの明星：10:59 JST/);
assert.match(text,/アンナ：時刻未確認/);
assert.match(text,/ナイトメア・デザイアー：時刻未確認/);
assert.doesNotMatch(text,/(?:アンナ|ナイトメア・デザイアー)：10:59 JST/);
assert.doesNotMatch(text,/終了：2027-01-14 10:59 JST/);
"""


@unittest.skipUnless(shutil.which('node'), 'Node required for the browser runtime tests')
class CalendarGroupClockTests(unittest.TestCase):
    def run_js(self, script, payload=None):
        html = (ROOT / 'index.html').read_text(encoding='utf8')
        browser = html.split('<script>', 1)[1].split('let detailItems=', 1)[0]
        command = ['node', '-e', BOOT + browser + script]
        if payload is not None:
            command.append(json.dumps(payload, ensure_ascii=False))
        result = subprocess.run(command, cwd=ROOT, capture_output=True, encoding='utf8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_group_clock_summary_and_individual_mixed_clocks(self):
        self.run_js(ASSERTIONS)

    def test_reviewed_wuwa_memo_date_only_banners_remain_clockless_in_group(self):
        # Reconstruct the real memo-backed rows independently of live JSON, so
        # this regression keeps working when the current banners expire.
        old_rows = [
            dict(id=event_id, game='wuwa', name=name, kind='gacha',
                 start=memo.BANNER_START, end=memo.BANNER_END, gacha_type=kind,
                 phase='4.0前', source_status=memo.WIKI_STATUS,
                 source_url=memo.WIKI, time_zone='unverified_date_only')
            for event_id, name, kind, _ in memo.BANNERS
        ]
        official = dict(id='wuwa-official-6034-sample', game='wuwa', name='とこしえの明星',
                        kind='武器集音（イベント）', start=memo.BANNER_START, end=memo.BANNER_END,
                        official_url='https://wutheringwaves.kurogames.com/jp/main/news/detail/6034',
                        source_status='公式日本語告知・開始時刻未確定',
                        end_time='10:59', time_zone='JST')
        rows, log = memo.reconcile([official, *old_rows])
        self.assertEqual(len(log), 2)
        self.run_js(MEMO_ASSERTIONS, rows)


if __name__ == '__main__':
    unittest.main()
