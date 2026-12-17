# 未来予測データ収集基盤

`collector/collect.py` を実行すると、人口・経済・政治の公開データをまとめて取得し、
すべて同じ形（source, indicator, country_code, country_name, date, value）にそろえて保存します。

## GitHub Actions で自動取得（PC不要）

`.github/workflows/collect.yml` が **毎週月曜 6:00（日本時間）** に全データを取得します。
すぐ動かしたいときは GitHub の「Actions」→「collect-data」→「Run workflow」。

- 取得したデータ: Releases の **data-latest**（`future_data.sqlite.gz` / `observations.csv.gz` / `tidy.zip` など）。毎回上書き
- 公開サイト: https://akashin0730.github.io/future-data/ （主要グラフ・指標一覧・ダウンロード。取得のたびに更新。`collector/build_site.py` と `site_template/`）
  - 金ページの掘り下げ（過去の大調整・買い時のサイン・長期の上値）は `collector/gold_deep.py` が公開データから計算。金融機関の予想など報道ベースの数字は `collector/notes/gold_outlook.json` を手で更新する
- 成功・失敗の一覧: 各実行ページの Summary と、リポジトリの `status/` フォルダ
- APIキーはリポジトリに書かず、Settings → Secrets and variables → Actions に登録
  - `FRED_API_KEY`（FRED。GitHubからはFREDのCSVが応答しないため必須。https://fred.stlouisfed.org/docs/api/api_key.html で無料取得）
  - `ESTAT_APP_ID`（e-Stat）、`SEC_USER_AGENT`（SEC用。例: `future-data you@example.com`）
- 公開リポジトリのため、再配布できないデータは Actions では取得・公開しない（`collector/public_filter.py`）
  - 除外: Yahoo株価（market_prices / stock_prices / ai_sp500_weight）、予測市場（prediction_markets）、金ETF保有量（gold_etf）、上場BDCの株価÷NAV（bdc_discount）、FRED の ※付き系列（Moody's・ICE・S&P・Cboe・ミシガン大など）
  - これらは PC で `run_extras_windows.bat` を実行したときだけ手元に取得し、動画では出典を明記して引用する

## 実行方法（Windows）

1. Python 3.10以上を入れる（https://www.python.org/ ）
2. `collector/run_windows.bat` をダブルクリック
   （コマンドなら `python collector/collect.py`。一部だけなら `--only imf un_wpp`）

所要時間は回線次第で5〜15分ほど。国連WPPのファイルが一番大きい（数十MB）です。

## 出力（`data/` フォルダ）

| ファイル | 中身 |
|---|---|
| `observations.csv` | 全データを1つにまとめたもの（Excelでも開ける UTF-8 BOM付き） |
| `future_data.sqlite` | 同じ内容のSQLite。`observations` と `indicators` テーブル |
| `indicators.csv` | 指標の一覧（テーマ・日本語名・出典URL） |
| `tidy/<ソース>.csv` | ソース別の整形済みデータ |
| `raw/<ソース>/` | 取得したままの元ファイル（検証・再現用） |
| `manifest.json` | 取得日時と、ソースごとの成功・失敗・件数 |

## 指標の追加・変更

`collector/sources.json` を編集するだけです。
- 世界銀行: 指標コードを `worldbank.indicators` に追加（コードは data.worldbank.org の指標ページURL末尾）
- IMF: `imf_weo.indicators` に追加（一覧: https://www.imf.org/external/datamapper/api/v1/indicators ）
- FRED: シリーズIDを `fred.series` に追加
- OWID: チャートURLの `/grapher/` の後ろを `owid_grapher.charts` に追加
- e-Stat: `ESTAT_APP_ID` を登録済みなら自動で取得。統計表を足すときは `collector/estat_probe.py`（GitHub では「estat-probe」ワークフロー）で統計表IDと分類項目を調べ、`estat.stats_data_ids` に追加。`filters` で項目名を指定して絞り込める。都道府県の地域コードは `JP-01`〜`JP-47`、全国は `JPN`

## 定期更新の目安

IMF WEO は4月・10月、国連WPP は2年ごと（偶数年7月）、V-Dem は3月頃、FRED は日次。
月1回程度の再実行で十分です。

データソースの詳細とライセンスは `DATA_CATALOG.md` を参照してください。

## e-Stat のクレジット

このサービスは、政府統計総合窓口(e-Stat)のAPI機能を使用していますが、サービスの内容は国によって保証されたものではありません。

## Claude と壁打ちしてスライドを作る

- `ontology/` … 指標・概念・つながりの地図（[説明](ontology/README.md)）
- `deck/` と `decks/` … 実データのグラフ入りの動画用スライド（.pptx）を作る仕組み（[説明](deck/README.md)）
