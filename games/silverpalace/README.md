# 白銀の城（Silver Palace）

- 公式日本語ニュース一覧: https://silverpalace.elementagames.com/ja-jp/news
- フロントエンドが利用する公開GET API: `/server/index.php/home/news_list?lang=ja-jp&page=1&size=10`、`/server/index.php/home/news_detail?id=...`。
- 現在・予定のイベント、期間限定演目・モノローグの★5/★4ピックアップ、配布、メンテナンスを公式本文の明示期間から抽出。日時を再利用する場合は同一ロードマップ上の明示開始日だけを使用し、時刻を補わない。
- 2026-12-14の初回開始時刻の根拠: [公式FAQ #245](https://silverpalace.elementagames.com/ja-jp/newsDetail?id=245) および [運営元の正式リリース発表](https://prtimes.com/main/html/rd/p/000000010.000187774.html)。サーバー時間に地域差がある場合は、JSTまたはUTC+8の明記なしに変換しない。
- [公式イベントカレンダー #209](https://silverpalace.elementagames.com/ja-jp/newsDetail?id=209) の日本語画像2枚はハッシュ固定で目視照合済み。日付の明示された開始マーカーのみ。日付未発表の終了を推測しない。新画像は自動で推測せず保留。
- [★5選択チケット配布 #377](https://silverpalace.elementagames.com/ja-jp/newsDetail?id=377)、[小旅行ガイド #413](https://silverpalace.elementagames.com/ja-jp/newsDetail?id=413)、[Ver.1.0現行不具合 #449](https://silverpalace.elementagames.com/ja-jp/newsDetail?id=449)。
- バージョンは日本語の「確認済みの不具合」告知のタイトル・掲載日と、現在ゲーム内で発生している旨の本文が一致した場合のみ。予告を現在版に昇格させない。
- `python -B games/silverpalace/import_official.py` は読み取り専用。定期更新は `calendar_source_health run silverpalace ... --apply` を使用。送信元不調・矛盾は旧データ保持、他ゲームの更新を止めない。
