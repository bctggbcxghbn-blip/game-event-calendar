# Reviewed event gaps, 2026-12-22

Audit of main 56b3c8f: 274 rows (Genshin 48, WuWa 71, HSR 40, ZZZ 60,
NTE 30, Endfield 18, Arknights 7). This is the pre-#60–63 production
dataset; it is not evidence those changes failed. Gacha and localization
already handled there are outside this patch.

## Concrete supplement

[Endfield official update article 0740](https://endfield.gryphline.com/ja-jp/news/0740),
sections 新イベント and イベントおよびコンテンツの更新, gives an
Asia UTC+8 interval, converted to JST by adding one hour. Named release
date 11/25 corroborated by [official development communication 7011](https://endfield.gryphline.com/ja-jp/news/7011).
The release-dependent starts have no clock; maintenance-end estimate is not
used. Curated rows:

- 気ままな探索 stamp rally: Nov 25 release to Dec 23 12:59 JST; guide
  キノコ！胞子！きんかく！ to Dec 23 13:00 JST.
- 理性補給 Asia cycles Dec 9–16 and Dec 31–Jan 7, both 05:00 JST boundaries.
- 記念碑が示すもの・暴虐: Dec 2 13:00–Dec 23 05:00 JST, high difficulty.
- 方興！アリーナ！, 戦争残響・警戒シーズン, ラッキーキャロット,
  ただいま着任であります！: Dec 16 13:00 JST, end before next
  maintenance (not published as an exact date; null marker).
- 仕分けの達人: Dec 23 13:00 JST, conditional end marker.
  No permanent content falsely presented as timed.
- [Arknights official announcement 5365](https://arknights.jp/news/5365):
  only the timed 実践者名簿 (ビーグル) within permanent 堕落者の黒流樹海,
  Dec 23 21:30–Feb 1 03:59 JST, not the permanent mode itself.

We preserve an existing overlapping title/alias or established ID, even if
the existing row differs in timing. Unknown ends do not count as active
dated events. Only our own supplement is retired when a later independent row has the
identical official source, title and start, without losing date/time precision.
Other rows are preserved. If future official updates
supply exact deadlines the importer/reviewer should reconcile those separately.

The existing high-difficulty rows with distinctive names for Genshin
(Spiral Abyss/Imaginarium Theater), WuWa (Endstate Matrix), NTE (極限昇段戦,
バトル・バンケット・強襲) and Arknights (危機契約) should appear in the
challenge filter, not regular events. Change only kind, retain source/period,
including unconfirmed or estimated dates. HSR and ZZZ already have challenge
classification; HSR and WuWa timing corrections in #55 are left intact.

## Held / further coverage

Current HSR and NTE formal full 4.8/1.6 event lists may arrive after the
12/23 maintenance; do not infer dates from preview or maintenance.
Arknights official list announces 密林の腫瘍 and collaboration, but full
detail lookup timed out in this audit; keep dates uncommitted until verified.
ZZZ predicted cycle markers remain explicitly predicted. Genshin and WuWa
new challenge start/end clocks without exact publisher evidence are untouched.
The module's stdout includes all seven games' dated-event, challenge and
open-ended counts as a review aid (not proof of exhaustive coverage).
Preview is read-only. The workflow invokes apply only during normal updates.
