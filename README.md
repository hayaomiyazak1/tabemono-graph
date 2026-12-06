# たべものグラフ / TABEMONO GRAPH

食材の値段を、株価のように。公的統計を用いた、ログイン不要の食材価格比較サイト。GitHub Pages の公開ディレクトリは `site/`。Python 3.12、静的 HTML/CSS/JS、SVG、JSON で構成し、API キー不要。

## データ

| 出典 | 実装 | 頻度・公表時刻（JST） | 形式・収録範囲 |
|---|---|---|---|
| [農林水産省・食品価格動向調査（野菜）](https://www.maff.go.jp/j/zyukyu/anpo/kouri/k_yasai/h22index.html) | 全国、税込・特売除外の小売、現行10品目、過去のみ2品目 | 原則火曜、時刻未公表、前週分 | Excel、2017年11月以降（季節・休止による欠測あり）。[利用条件](https://www.maff.go.jp/j/use/link.html) |
| [総務省統計局・小売物価統計調査](https://www.stat.go.jp/data/kouri/doukou/1.htm)／[e-Stat](https://www.e-stat.go.jp/) | 東京区部と札幌・仙台・千葉・横浜・名古屋・大阪・広島・福岡。野菜・果物・肉・卵・魚介など。月次のみ。銘柄改正は別系列。全国推計ではない | 東京区部は原則当月26日の週の金曜、主要都市は翌月19日の週の金曜、通常8:30。生鮮の旬別値を月次と混ぜない | e-Stat 公開 Excel（APIキー不要）。東京2020年11月以降、他8都市は初回時点で2025年11月以降。これ以前の原統計は [長期時系列](https://www.stat.go.jp/data/kouri/doukou/3.html) を参照。[利用条件](https://www.e-stat.go.jp/terms-of-use) |
| [東京都中央卸売市場・日報](https://www.shijou-nippo.metro.tokyo.lg.jp/Information.html)／[過去のオープンデータ](https://catalog.data.metro.tokyo.lg.jp/dataset/t000013d2000000034) | 大田の青果・豊洲の水産。品種・販売方法を固定し、産地・荷姿ごとに掲載された中値を円/kg換算した中央値。小売や数量加重平均ではない | 取引日15:30〜17:30頃。休市・非公表は欠測 | 日報 CSV と年度別 CSV（後者は CC BY）。2021年4月以降。2026年7月〜11月下旬の年度アーカイブ未収録分は空白 |
| [農林水産省・食品価格動向調査（食肉・鶏卵）](https://www.maff.go.jp/j/zyukyu/anpo/kouri/k_gyuniku/index.html) | 全国小売・部位別。初版では未収録。e-Stat の都市別系列で代替 | 月次、次回日時は出典ページを参照 | 公表 PDF。書式変化に安全に対応できる取り込みが確認されるまで自動集計に使わない |
| [農林水産省・青果物卸売市場調査（旬別）](https://www.maff.go.jp/j/tokei/syohi/shunbetu/index.html) | 主要卸売市場計。日別と混ぜず、上旬・中旬・下旬の税込取引総額÷重量 | 旬別、公表時刻未記載 | 公開CSV、[利用条件](https://www.maff.go.jp/j/use/link.html) |
| [農林水産省・青果物卸売市場調査（日別）](https://www.seisen.maff.go.jp/seisen/bs04b040md001/BS04B040UC020SC998-Evt001.do) | 主要卸売市場計・東京都・大阪市。青果の取引総価額÷取引総重量。東京都市場日報とは別系列 | 原則翌開市日15:00 | ZIP内のCSV。[利用条件](https://www.maff.go.jp/j/use/link.html) |

出典はいずれも各公的機関の統計・日報をもとに、たべものグラフが加工。品目名・規格が一致しても出典、地域、観測期間の異なる系列は連結しない。提供されない品目・期間は補間しない。

### 比較指標
前回比は同系列の直前観測。前年・平年は月次なら同月、旬別なら同旬、週次なら前年同日の前後3日以内の最寄り観測、日次なら前年同日の前後7日（取引日3日以上）の単純平均。平年比は公式値を優先し、それ以外は直近5年すべての同時期値がある場合に各年を等重みに平均。農水省の公式平年比から求めた比較価格は逆算の概算。カテゴリー表示は価格指数ではなく、値上がり・下がり等の系列数。最高・最安は収録範囲のみ。

## 更新スケジュール（JST、Actions の実行遅延あり）

- 東京都の日報：毎日18:17、再確認21:47。農水省の青果旬別：毎日17:27にCSVを確認。休市日は値を作らない。
- 農水省の週次小売：火・水17:37。
- e-Stat の月次小売：金09:23、金・土14:53。同じ公開ファイルは再ダウンロードしない。
- Actions タブの「価格データ更新・公開」から手動実行可。出典または `publish-only` を選べる。年度 CSV 等の遡り取得は `backfill`。
- 東京都の日報は、初回公開時の GitHub ホスト環境からの接続試験でタイムアウトを確認。接続できるまでは直近の正規データを保持し、日別の青果は農水省の初回取得済みデータも提供。農水省の日別サイトは GitHub ホストから 403 で、定期取得対象に含めない。自動更新できる卸売系列として農水省の旬別CSVを使用し、日別データと混同しない。
- 取得先単位に検証・重複排除し、失敗した出典の収録データはそのまま残す。健康な出典でデータ変更があれば保存・公開。公開中の版のハッシュと一致すれば再公開しない。公開失敗時は次回も未反映版を再試行。取得・保存・公開は同じ実行内で段階を分離し、競合回避のため直列化。
- Pages 設定の公開ソースは **GitHub Actions**。公開前に Settings → Pages → Build and deployment → Source を設定。既定ブランチは `main`。初回は手動実行でも可。
- Actions の定期実行は GitHub 側で遅延・スキップされることがあります。公共リポジトリは一定期間活動がないとスケジュールが自動停止するので、その際は Actions から有効化。

## ローカル実行

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests
python scripts/update.py --source retail vegetables wholesale
python -m http.server --directory site 8000
```
