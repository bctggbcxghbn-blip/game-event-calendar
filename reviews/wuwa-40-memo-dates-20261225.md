# WuWa Ver.4.0 memo date review (2026-12-25 JST)

Primary publisher sources, not a Wiki clock estimate:

* [Official Japanese release article #6028](https://wutheringwaves.kurogames.com/jp/main/news/detail/6028): the CMS article identity is 6028, title `Ver.4.0「夕映えの郷、消えぬ傷跡」が、12月22日に配信開始！`. Its embedded [event memo JPEG](https://hw-media-cdn-mingchao.kurogame.com/object/1797609600000/2nyrlfmz53qxl8t6ue-1797670704591.jpg) is 3500×1969 pixels, 4,866,553 bytes, SHA-256 `eb06e7a7a57fa8a3fc3b81f2dcf393fdc9bb302ec2a29ebf4cf683f18fce895f`; downloaded and visually reviewed. The chart spans 2026-12-22 to 2027-02-01, with individual bars and their dates. The Matrix bar's own printed ending is **2月2日**, not the 2/1 version-chart axis.
* [Japanese content overview #6064](https://wutheringwaves.kurogames.com/jp/main/news/detail/6064): explicitly distinguishes Matrix's third season across Ver.4.0–Ver.4.4. It also identifies the new five-star Resonator アンナ and the new five-star weapon ナイトメア・デザイアー.

| Exact reviewed memo entry | Start date | End date | Clock evidence |
|---|---|---|---|
| 終焉マトリクス「心に光を、悪夢に終焉を」 (this named cycle, not all of Season 3) | 2026-12-29 | 2027-02-02 | none |
| アンナ, banner 夜に溺れるクリムソン | 2026-12-22 | 2027-01-14 | none |
| ナイトメア・デザイアー | 2026-12-22 | 2027-01-14 | none |

#6034 has only the four rerun character/weapon notices for エイメス and モーニエ and their weapons. It is **not** direct evidence of Anna/Nightmare Desire clocks; no maintenance clock is borrowed for either. The memo does not supply an hour/minute or an explicit time-zone convention. We keep date-only display and no inferred time-zone offset; the Matrix date correction neither describes the whole season nor guesses its reward-claim deadline.

The independent reconciliation step runs after imported events and official gacha acquisition; its offline transcription is bound to these exact event IDs, source statuses, titles, and periods. It preserves other rows, does not synthesize absent entries, and holds competing sources, unexpected dates, or clocks so a later more precise publisher notice is not downgraded. The historical feed alias of the Matrix is preserved as `reference_original_name` rather than the frontend's translation-lookup `original_name` (the previous alias dictionary names the whole season). The official phase name is therefore displayed instead. The review is a version-specific correction, never extrapolated to future cycles or banners.

## 2026-12-26 JST: individual publisher posts establish two end times

The earlier date-only review above was accurate about the event memo and #6034. The two newly verified exact individual publisher posts now supply a clock independently:

| Event | Publisher post | Explicit end |
|---|---|---|
| アンナ (夜に溺れるクリムソン) | [official Japanese account, 2026-12-21](https://x.com/WW_JP_Official/status/2134846324835066085) | 2027-01-14 10:59 JST |
| ナイトメア・デザイアー | [official Japanese account, 2026-12-21](https://x.com/WW_JP_Official/status/2134847576595959854) | 2027-01-14 10:59 JST |

Both were retrieved successfully through X's own public oEmbed service at `https://publish.twitter.com/oembed?url=https://twitter.com/WW_JP_Official/status/<id>` (redirect to the equivalent `publish.x.com` endpoint). Each JSON response identified the canonical post URL, `author_url=https://x.com/WW_JP_Official`, author name 鳴潮 (Wuthering Waves) 公式, and Japanese embedded post text with the corresponding item and explicit period from the Ver.4.0 update to 2027年1月14日10:59（日本標準時）. Raw response SHA-256 at review: Anna `3ecf73af05140e3004ad5a2bd1d6aec1be6bdc5beca48df47bcb4b78053ac8f8`; weapon `8dbcc8867d802c79a0523cdca2a24a12e6478a8463cce796ec5f71a672f91b9e`. These are review-time provenance, not a requirement for live oEmbed availability.

The reconciliation enriches only the two exact wiki-derived IDs when the existing source/date/type/phase match the reviewed records, including the previously promoted memo rows; it leaves start time absent, retains memo date/name evidence, adds per-banner `time_source_url`, and holds ambiguity, conflicts, and later clock evidence. Matrix remains date-only. No new runtime request to X, no guessed clock, no duplicate record, no extrapolation to future banners.
