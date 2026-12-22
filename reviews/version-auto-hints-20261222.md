# 日本語公式バージョン自動取得・表示改善（2026-12-22 JST）

既存の scheduled update は tools.reconcile_calendar_versions --apply を実行していたが、ZZZ の肯定的な配信証拠以外は保存しなかった。原神・鳴潮・スターレイル・NTE の確認できる番号を discovered_version という独立メタデータに保存する。従来の公式確定レコード・手動優先・Endfield の固有名/参考番号・通常アークナイツのバージョン対象外は維持。推定は公式確定や実際のプレイ可能日時とは呼ばない。未来の予定は現在版に設定しない。開始日当日は開始確認待ち、公式告知が翌日以降の候補を裏付ける場合のみ推定。取得失敗時は最後の情報を保持し、3日超は前回取得・更新停止中と表示。数値の後退・非公式源・相互矛盾は拒否。各作品の取り込みは独立。

## 読み取り専用実データ検証（2026-12-22 15時台 JST）
- 原神 Ver.7.3 推定: https://genshin.hoyoverse.com/ja/news/detail/168359
- 鳴潮 Ver.4.0 開始確認待ち: https://wutheringwaves.kurogames.com/jp/main/news/detail/5928 と https://wutheringwaves.kurogames.com/jp/main/news/detail/6028
- スターレイル Ver.4.7 推定: https://www.hoyolab.com/article/47394097?lang=ja-jp と https://www.hoyolab.com/article/47375930?lang=ja-jp ; 次回 Ver.4.8 12/23 公式メンテナンス https://www.hoyolab.com/article/47893861?lang=ja-jp 。公式認証投稿、タイトル・本文・日付を相互確認。リリース歓迎記事はメンテナンス中に公開される場合があるため当日は配信済みと断定しない。
- ZZZ Ver.3.4 既存公式確認を維持。
- NTE Ver.1.5 推定: https://nte.perfectworld.com/jp/article/news/gamenews/20261109/264951.html ; 次回 Ver.1.6 12/23 12:00ごろ（予測） https://nte.perfectworld.com/jp/article/news/gamebroad/20261221/265727.html 。事前ダウンロード告知は開始予定のみ、正式アップデート告知がない場合は開始確認待ちを維持。

本番と同じ入口の --dry-run は JSON のみを出力。events.json、versions_ja.json、labels_ja.json、update_status.json は無変更。index.html はバージョン表示のみに変更。オフライン479件、鳴潮12件、スターレイル6件、品質監査成功。
