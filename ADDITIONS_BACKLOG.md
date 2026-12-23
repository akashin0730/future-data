# データソース追加バックログ（毎日1〜2件ずつ）

（済）優先テスト: T2 fred_themes → T4 nyfed_recession → T4b fed_ebp（リセッションのプロビット推計で1960年から使う）。

2026-12-09 方針変更: まず4テーマ（次のリセッション、金価格、S&P500、AIバブル）に必要なデータを急ぎで揃える。
それ以外（下の一般リスト）は急がない。毎日の自動作業は「テーマ優先」の未完了を先に、その後一般リストを上から1〜2件選び、
`collector/extras/<name>.py` を作り、PCで試験取得し、DATA_CATALOG.md に追記して、状態を更新します。

状態: ⬜ 未着手 / 🔧 作成済み・未テスト / ✅ 取得成功（GitHub Actions） / ⚠️ 手動作業が必要 / ❌ 見送り（理由を書く）

ライセンス確認の基準: YouTube収益化＝商用利用。CC BY / 出典明記で可 → 採用。
非商用(NC)・再配布禁止・規約で自動取得禁止 → 見送り、または「数値を引用して動画で言及」に留める旨をカタログに書く。

## テーマ優先（急ぎ）

| # | name | テーマ | 内容 | ソース | 状態 | メモ |
|---|---|---|---|---|---|---|
| T1 | market_history | S&P500・金 | S&P500株価・EPS・配当・CAPE(1871〜)、金価格月次(1833〜) | Shiller / datahub.io（GitHub） | ✅ | クラウドで取得テスト済み（1.7万行・9指標）。PC未テスト |
| T2 | fred_themes | 全テーマ | 金利差・サーム・景気後退確率・失業保険・実質金利・ドル指数・バフェット指標・マージン・情報機器投資・半導体生産など35系列 | FRED | ✅ | PC未テスト（クラウドからFRED不可） |
| T3 | sec_ai_capex | AIバブル | MSFT/GOOGL/AMZN/META/ORCL/NVDA/AVGO/AMD/AAPL の四半期capex・売上・純利益 | SEC EDGAR | ✅ | PC未テスト。User-Agentに連絡先が要る可能性（SEC_USER_AGENT） |
| T4 | nyfed_recession | リセッション | NY連銀 12ヶ月後の景気後退確率 | NY連銀 Prob_Rec.xlsx | ✅ | PC未テスト。要openpyxl |
| T4b | fed_ebp | リセッション | 超過社債プレミアム(EBP)・GZスプレッド・EBPモデルの景気後退確率（月次1973〜） | FRB ebp_csv.csv | ✅ | リセッションのスレッドからの依頼。PC未テスト |
| T4c | alfred_first | リセッション | 雇用者数・失業率・鉱工業生産・失業保険申請の初回発表値、雇用者数の発表時点の伸び | ALFRED（FRED API） | ✅ | リセッションの独自モデルの過去検証用（2026-12-23） |
| T5 | spf_forecasts | リセッション・S&P | 専門家予測調査（景気後退確率=Anxious Index、GDP・インフレ・金利予測） | フィラデルフィア連銀 SPF | ✅ | 公開・出典明記 |
| T6 | fed_sep | リセッション・金 | FOMC経済見通し（ドットチャート、成長・失業・金利の中央値） | FRB SEP（FRED経由） | ✅ | fred_themes に統合 |
| T7 | cbo_projections | 金・マクロ | CBOの10年経済・財政見通し、長期(30年)見通し 600系列 | CBO公式 GitHub(US-CBO/cbo-data) | ✅ | パブリックドメイン。1.6万行 |
| T8 | gold_reserves | 金 | 各国の公的金準備の価値(USD)と外貨準備に占める金の比率 | 世界銀行WDI（総準備−金除く準備） | ✅ | CC BY 4.0。1.9万行。トン数ではなく時価。ETFは gold_etf |
| T9 | finra_margin | S&P500 | 信用取引残高（月次） | FINRA | ✅ | ページからxlsxリンクを探す |
| T10 | ai_funding | AIバブル | AI向け民間投資・新規AI企業数・AI特許 | Stanford AI Index（OWID経由） | ✅ | owid_more に統合 |
| T11 | commodities | 金 | 月次コモディティ価格（全品目、1960〜） | World Bank Pink Sheet | ✅ | CC BY 4.0 |
| T12 | ai_sp500_weight | AIバブル | AI銘柄・マグ7・AI半導体のS&P500比率、各社時価総額（月次2010〜、近似） | Yahoo株価×SEC株式数 | ✅ | 生存者バイアスあり。株価は引用のみ |
| T13 | market_prices | 全テーマ | 世界の株価指数・金銀原油ほか先物・ETF・為替・金利・BTC 約60系列（日次、全期間） | Yahoo Finance | ✅ | 引用のみ・再配布不可 |
| T14 | stock_prices | S&P・AI | S&P500全銘柄＋日本主要株・海外AI株の調整後終値（日次、全期間） | Yahoo Finance | ✅ | 数百万行 |
| T15 | bis_credit | 信用・バブル | 国別 与信GDP比ギャップ・与信残高・債務返済比率・住宅価格 | BIS | ✅ | 出典明記で再利用可 |
| T16 | sec_ai_capex拡張 | AIバブル | 20社に拡大、営業CF・capex÷営業CF・未開始リース・長期債務・減価償却・R&D | SEC | ✅ | |
| T17 | fred_themes拡張 | 全テーマ | 信用・バブル、FOMC見通し、期待インフレ、電力など計79系列 | FRED | ✅ | |
| T18 | sec_bdc | リセッション・信用 | 上場・非上場BDCのNAV・借入・評価損・解約請求と応じた割合 | SEC EDGAR | ✅ | 12-13 プライベートクレジット解約問題の裏取りから。GCREDの読み取り値は未確認 |
| T19 | bdc_discount | リセッション・信用 | 上場BDCの株価÷NAV（月次） | Yahoo×SEC | ✅ | 引用のみ（RESTRICTED_SOURCES） |

## 一般リスト（急がない）

| # | name | 内容 | 候補ソース | 状態 | メモ |
|---|---|---|---|---|---|
| 1 | ipcc_ssp | SSP1〜5の国別 人口・GDP（2100年まで） | Wittgenstein Centre v3（GitHubミラー） | ✅ | クラウドで取得テスト済み（23.7万行・35指標）。PC未テスト。要 pip install pyreadr。GDPシナリオはIIASA登録が必要で未対応 |
| 2 | prediction_markets | 選挙・地政学・経済の予測市場確率 | Polymarket Gamma API | ✅ | 模擬データでテスト済み、PC未テスト。再配布許諾なし→引用のみ。毎日回すほど推移が溜まる。Manifold/Kalshiは後で検討 |
| 3 | un_urbanization | 都市化率予測（2050年まで） | 国連 World Urbanization Prospects | ✅ | owid_more でまとめて対応（OWID/世銀経由） |
| 4 | unhcr_refugees | 難民・避難民（出身国・受入国） | UNHCR Refugee Data Finder API | ✅ | owid_more でまとめて対応（OWID/世銀経由） |
| 5 | wid_inequality | 上位1%・10%所得/資産シェア | World Inequality Database | ✅ | owid_more でまとめて対応（OWID/世銀経由） |
| 6 | fao_food | 食料生産・食料価格指数 | FAOSTAT / FAO Food Price Index | ✅ | FAO食料価格指数（月次1990〜、品目別）。CC BY 4.0。約3千行 |
| 7 | world_happiness | 幸福度スコア | World Happiness Report | ✅ | owid_more でまとめて対応（OWID/世銀経由） |
| 8 | wipo_patents | 特許出願数 | WIPO IP Statistics | ✅ | owid_more でまとめて対応（OWID/世銀経由） |
| 9 | unesco_uis | R&D支出・研究者数・就学率 | UNESCO UIS API | ✅ | owid_more でまとめて対応（OWID/世銀経由） |
| 10 | barro_lee_education | 教育年数（将来予測付き） | Barro-Lee / Wittgenstein Centre | ✅ | ipcc_ssp（Wittgenstein Centre）の平均教育年数で代替（SSP別に2100年まで）。Barro-Leeは2015年で更新停止のため見送り |
| 11 | wri_aqueduct | 国別水ストレス（2030/2050/2080シナリオ） | WRI Aqueduct 4.0 | ✅ | WRI Aqueduct 4.0（datahub.io整形版）。現状3リスク＋水ストレス将来予測(2030/50/80×3シナリオ)。CC BY 4.0。1.1万行 |
| 12 | energy_transition | 再エネ容量・EV販売 | IRENA / IEA Global EV Outlook | ✅ | owid_more でまとめて対応（OWID/世銀経由） |
| 13 | ai_tech | AI投資・論文数 | Stanford AI Index / OECD.AI | ✅ | owid_more でまとめて対応（OWID/世銀経由） |
| 14 | commodities | 商品価格（月次） | World Bank Pink Sheet | ✅ | commodities でまとめて対応（OWID/世銀経由） |
| 15 | google_trends | 検索関心度 | Google Trends | ❌ | 公式APIなし。非公式ライブラリ(pytrends)での自動取得はGoogleの規約に抵触しうるため見送り。動画で使うときは trends.google.com で手動確認し画面を出典付きで引用 |
| 16 | jp_births_monthly | 出生数の月次速報 | 厚労省 人口動態統計速報 / e-Stat | ⚠️ | e-Statの検索で月次速報の表が見つからず（年次の出生は estat 0003411595 で取得済み）。厚労省サイトのExcelからの取得を検討 |
| 17 | jp_land_price | 地価公示 | 国交省 不動産情報ライブラリAPI | ⚠️ | 国交省 不動産情報ライブラリAPIのキー（無料、要申請）が必要。ユーザーの申請待ち |
| 18 | jp_vacant_houses | 空き家率 | 住宅・土地統計調査（e-Stat） | ✅ | e-Stat 0004021660（R5住調）。12/21の週次取得で7系列・約500行（全国・都道府県・21大都市×空き家の種類）取得を確認 |
| 19 | jp_municipal_projection | 消滅可能性自治体 | 人口戦略会議 2024 / 社人研 地域別推計 | ✅ | 社人研 令和5年推計（市区町村別2020〜2050）から総人口・高齢化率・20-39歳女性と2020年比増減率を算出（−50%以下が消滅可能性の基準）。5.5万行 |

## 作業ログ
- 2026-12-09: バックログ作成。collector/collect_extras.py と extras/ の仕組みを用意（collect.py 本体は触らない）。
- 2026-12-09: ipcc_ssp, prediction_markets を作成（PCオフラインのためPC未テスト）。DATA_CATALOG.md（共有側）に「追加ソース」節を追記。PC版カタログへの追記はPC接続時に。
- 2026-12-09（夕）: ユーザーの方針変更を受けてテーマ優先リストを作成。T1〜T4を作成（T1はクラウドでテスト済み）。
- 2026-12-09: fed_ebp を作成（リセッションのスレッドの依頼）。PC未テスト。
- 2026-12-10（深夜）: ユーザー「取れるだけ取って」「金・銀・原油・株価を取れるだけ」を受けて一気に追加: ai_sp500_weight, market_prices, stock_prices, commodities, bis_credit, spf_forecasts, finra_margin, owid_more。sec_ai_capex・fred_themes・market_history(原油日次)を拡張。PCは依然オフラインで未テスト。
- 2026-12-11: 取得は GitHub Actions（future-data-private の collect-full）で動くようになり、全モジュールの取得を確認。gold_etf はSPDRのCSVがPDFになったためSSGAのNAV履歴に切替（純資産・発行口数・NAV、1.7万行）。OWIDの404チャート6件とFRED無効系列1件を除外。ai_sp500_weightはSTZのみ失敗（499/500社）。
- 2026-12-12: cbo_projections（1.6万行・600系列）と gold_reserves（1.9万行）を追加、Actionsで取得確認。
- 2026-12-13: fao_food を追加（2,956行）。barro_lee は ipcc_ssp で代替済みとして完了扱い。
- 2026-12-14: wri_aqueduct を追加（11,312行）。google_trends は規約上見送り。
- 2026-12-15: e-Stat表をActions経由で調査。空き家(0004021660)をestatに追加。出生月次は表が見つからず⚠️、地価はAPIキー待ち⚠️。
- 2026-12-16: jp_municipal_projection を追加（54,628行）。⬜はなくなった。残りは⚠️2件（出生月次、地価=APIキー待ち）と🔧1件（空き家=週次フル取得で確認）。毎日の予定タスクは終了し、12/21に空き家の確認だけ行う。
- 2026-12-21: 空き家（estat 0004021660）を週次取得で確認し✅。予定タスクは終了。
- 2026-12-23: alfred_first を追加（リセッションのスレッド。Actionsの試し実行で取得確認、9,266行）。
