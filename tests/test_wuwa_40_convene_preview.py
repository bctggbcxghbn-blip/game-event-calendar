"""Test the actual calendar JavaScript for the WuWa 4.0 preview."""
from pathlib import Path
import shutil
import subprocess
import unittest

HTML = (Path(__file__).resolve().parents[1] / 'index.html').read_text(encoding='utf8')
SCRIPT = HTML.split('<script>', 1)[1].split('let detailItems=', 1)[0]
BOOT = r'''
const assert=require('node:assert/strict');
const el={};
global.document={getElementById:id=>el[id]??(el[id]={})};
global.localStorage={getItem:()=>null};
global.setTimeout=()=>123;
global.clearTimeout=()=>{};
const before=Date.parse('2027-01-13T14:59:00Z');
const startDay=Date.parse('2027-01-13T15:00:00Z');
'''

@unittest.skipUnless(shutil.which('node'),'browser JS tests require Node')
class WuwaConvenePreviewTests(unittest.TestCase):
    def run_js(self, assertions):
        result=subprocess.run(['node','-e',BOOT+SCRIPT+assertions],capture_output=True,
                              encoding='utf8',timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_reference_start_and_no_fabricated_end_or_clock(self):
        self.run_js(r'''
const preview=wuwaConvenePreview([],before);
assert.deepEqual(preview.names,['ルシェル','清宵','ダーニャ']);
const markup=wuwaConveneMarkup(preview);
assert.match(markup,/開催予定<\/strong>｜1\/14開始予定・終了未定/);
assert.match(markup,/https:\/\/game8\.jp\/meicho\/610590/);
assert.doesNotMatch(markup,/2\/3|04:59|開催中/);
const next=wuwaConveneMarkup(wuwaConvenePreview([],startDay));
assert.match(next,/開催確認待ち/);
assert.doesNotMatch(next,/開催中/);
assert.equal(wuwaConvenePreview([],Date.parse('2027-02-03T05:00:00+09:00')).waiting,true);
assert.equal(wuwaConvenePreview([],Date.parse('2027-03-01T00:00:00+09:00')),null);
''')

    def test_only_timed_published_official_records_remove_the_same_pickup(self):
        self.run_js(r'''
const row={game:'wuwa',kind:'集音',name:'砂と涙のオーバード',
  start:'2027-01-14',end:'2027-02-01',start_time:'11:00',end_time:'12:59',
  time_zone:'Asia/Tokyo',official_url:'https://wutheringwaves.kurogames.com/jp/main/news/detail/6000'};
assert.deepEqual(wuwaConvenePreview([row],before).names,['清宵','ダーニャ']);
for(const change of [
  {end:null},{end_time:null},{time_zone:null},{start:'2027-02-05',end:'2027-02-25'},
  {start:'2026-12-22'},{official_url:'https://game8.jp/meicho/610590'},{name:'ルーシー'}
])assert.equal(wuwaConvenePreview([{...row,...change}],before).names.length,3);
''')

    def test_visibility_follows_game_and_gacha_filters(self):
        self.run_js(r'''
Date.now=()=>before;
renderWuwaConvenePreview();
assert.equal(el.wuwaConvenePreview.hidden,false);
assert.match(el.wuwaConveneContent.innerHTML,/終了未定/);
enabledGames.delete('wuwa');
renderWuwaConvenePreview();
assert.equal(el.wuwaConvenePreview.hidden,true);
enabledGames.add('wuwa'); enabledTypes.delete('gacha');
renderWuwaConvenePreview();
assert.match(el.wuwaConveneContent.innerHTML,/衣装・アクセサリー/);
assert.doesNotMatch(el.wuwaConveneContent.innerHTML,/前半ガチャ|後半ガチャ|コラボ復刻/);
enabledTypes.delete('event');
renderWuwaConvenePreview();
assert.equal(el.wuwaConveneContent.innerHTML,'');
assert.equal(el.wuwaConvenePreview.hidden,true);
''')


    def test_categories_use_short_labels_and_keep_dates_separate(self):
        self.run_js(r'''
const groups=wuwaVersionPreviewMarkup(before,[],new Set(['gacha','event']));
for(const text of ['夕映えの郷、消えぬ傷跡','12/22（公式発表）','前半ガチャ','アンナ・エイメス・モーニエ',
                   '後半ガチャ','1/14開始予定・終了未定','コラボ復刻','ルーシー・レベッカ',
                   '衣装・アクセサリー','シルバーソーン（アクセサリー）','すやすやにゃん（アクセサリー）',
                   '緋き欲望（テーマペイント）','公式アップデート情報'])assert.ok(groups.includes(text),text);
assert.doesNotMatch(groups,/2\/3|04:59|開催中/);
const gachaOnly=wuwaVersionPreviewMarkup(before,[],new Set(['gacha']));
assert.doesNotMatch(gachaOnly,/シルバーソーン/);
const end=Date.parse('2027-03-01T00:00:00+09:00');
assert.equal(wuwaVersionPreviewMarkup(end,[],new Set(['gacha','event'])),'');
''')
