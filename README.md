# 未来予測データ収集基盤

`collector/collect.py` を実行すると、人口・経済・政治の公開データをまとめて取得し、
すべて同じ形（source, indicator, country_code, country_name, date, value）にそろえて保存します。

## GitHub Actions で自動取得（PC不要）

`.github/workflows/collect.yml` が **毎週月曜 6:00（日本時間）** に全データを取得します。
すぐ動かしたいときは GitHub の「Actions」→「collect-data」→「Run workflow」。

- 取得したデータ: Releases の **data-latest**（`future_data.sqlite.gz` / `observations.csv.gz` / `tidy.zip` など）。毎回上書き
- 成功・失敗の一覧: 各実行ページの Summary と、リポジトリの `status/` フォルダ
- APIキーはリポジトリに書かず、Settings → Secrets and variables → Actions に登録
  - `ESTAT_APP_ID`（e-Stat）、`SEC_USER_AGENT`（SEC用。例: `future-data you@example.com`）
- Yahoo株価・予測市場のデータは再配布不可のため、リポジトリを公開する場合も Release は非公開のまま扱うこと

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
- e-Stat: https://www.e-stat.go.jp/api/ でアプリケーションIDを取得し、環境変数 `ESTAT_APP_ID` に設定、統計表IDを `estat.stats_data_ids` に追加

## 定期更新の目安

IMF WEO は4月・10月、国連WPP は2年ごと（偶数年7月）、V-Dem は3月頃、FRED は日次。
月1回程度の再実行で十分です。

データソースの詳細とライセンスは `DATA_CATALOG.md` を参照してください。
