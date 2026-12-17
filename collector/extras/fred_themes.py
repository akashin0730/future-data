"""4つの初期テーマ（リセッション・金・S&P500・AIバブル）向けの FRED 系列。

既存の collect.py の fred（GDP・CPI・失業率・T10Y2Y・USREC など）に無いものだけを足しています。
取得できなかった系列は飛ばして続行します（manifestにエラー一覧）。
FREDの利用: 多くは公的機関データで自由。ICE・Moody's・S&P・ミシガン大など第三者の著作権系列は
「出典明記で引用（グラフ表示）」に留める（name 末尾に ※ を付けています）。
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from ._common import fred_csv, save

SOURCE = "fred_themes"
URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
LIC = "FRED（セントルイス連銀）経由。原典は各系列ページ参照。※は第三者著作権のため引用のみ"
SERIES = {
    # --- リセッション
    "T10Y3M": ("リセッション", "米10年-3ヶ月金利差(日次、1982〜)"),
    "GS10": ("リセッション", "米10年国債利回り(月次、1953〜。1960年からの金利差計算用)"),
    "TB3MS": ("リセッション", "米3ヶ月TB利回り(月次、1934〜。1960年からの金利差計算用)"),
    "SAHMREALTIME": ("リセッション", "サーム・ルール指標(リアルタイム)"),
    "RECPROUSM156N": ("リセッション", "景気後退確率(Chauvet-Piger、平滑化)"),
    "NFCI": ("リセッション", "シカゴ連銀 金融環境指数(週次)"),
    "ICSA": ("リセッション", "新規失業保険申請件数(週次)"),
    "CCSA": ("リセッション", "継続失業保険申請件数(週次)"),
    "PAYEMS": ("リセッション", "非農業部門雇用者数"),
    "TEMPHELPS": ("リセッション", "人材派遣雇用者数(先行指標)"),
    "INDPRO": ("リセッション", "鉱工業生産指数"),
    "PERMIT": ("リセッション", "住宅着工許可件数"),
    "CFNAIMA3": ("リセッション", "シカゴ連銀全米活動指数(3ヶ月平均)"),
    "BAA10Y": ("リセッション", "Baa社債-10年国債スプレッド ※Moody's"),
    "BAMLH0A0HYM2": ("リセッション", "米ハイイールド債スプレッド ※ICE（直近数年のみ）"),
    "UMCSENT": ("リセッション", "ミシガン大消費者信頼感 ※"),
    "DRCCLACBS": ("リセッション", "クレジットカード延滞率"),
    # --- 金
    "DFII10": ("金・マクロ", "米10年実質金利(TIPS)"),
    "T10YIE": ("金・マクロ", "米10年期待インフレ率(BEI)"),
    "DTWEXBGS": ("金・マクロ", "ドル指数(広義、名目)"),
    "M2SL": ("金・マクロ", "米M2マネーサプライ"),
    "WALCL": ("金・マクロ", "FRB総資産(週次)"),
    "GFDEGDQ188S": ("金・マクロ", "米連邦債務 GDP比(%)"),
    "FYFSGDA188S": ("金・マクロ", "米財政収支 GDP比(%)"),
    # --- S&P500
    "SP500": ("株式・バリュエーション", "S&P500(日次、直近10年) ※S&P"),
    "NASDAQCOM": ("株式・バリュエーション", "NASDAQ総合(日次) ※"),
    "VIXCLS": ("株式・バリュエーション", "VIX恐怖指数 ※Cboe"),
    "NCBEILQ027S": ("株式・バリュエーション", "非金融法人株式時価総額(バフェット指標の分子、百万ドル)"),
    "GDP": ("株式・バリュエーション", "米名目GDP(十億ドル、バフェット指標の分母)"),
    "CP": ("株式・バリュエーション", "米企業利益(税引後)"),
    "BOGZ1FL663067003Q": ("株式・バリュエーション", "証券会社の顧客向け信用(マージン)残高"),
    # --- AIバブル
    "A679RC1Q027SBEA": ("AI・テック投資", "民間投資: 情報処理機器(名目)"),
    "B985RC1Q027SBEA": ("AI・テック投資", "民間投資: ソフトウェア(名目)"),
    "IPG3344S": ("AI・テック投資", "半導体・電子部品 生産指数"),
    "CAPUTLG3344S": ("AI・テック投資", "半導体・電子部品 設備稼働率"),
    "PCU334413334413": ("AI・テック投資", "半導体 生産者物価指数"),
    # --- 信用・バブル
    "STLFSI4": ("信用・バブル", "セントルイス連銀 金融ストレス指数(週次)"),
    "ANFCI": ("信用・バブル", "シカゴ連銀 調整後金融環境指数(週次)"),
    "NFCILEVERAGE": ("信用・バブル", "シカゴ連銀 レバレッジ・サブ指数(週次)"),
    "DRTSCILM": ("信用・バブル", "銀行の企業向け融資基準 厳格化超(大中企業、SLOOS)"),
    "DRTSCLCC": ("信用・バブル", "銀行のクレジットカード融資基準 厳格化超(SLOOS)"),
    "BUSLOANS": ("信用・バブル", "銀行の商工業向け融資残高"),
    "TOTALSL": ("信用・バブル", "消費者信用残高"),
    "TDSP": ("信用・バブル", "家計の債務返済比率(可処分所得比)"),
    "HDTGPDUSQ163N": ("信用・バブル", "家計債務 GDP比(%)"),
    "BCNSDODNS": ("信用・バブル", "非金融企業の債務残高"),
    "QUSPAM770A": ("信用・バブル", "米民間非金融部門への与信 GDP比(BIS)"),
    "DRSFRMACBS": ("信用・バブル", "住宅ローン延滞率"),
    "DRCLACBS": ("信用・バブル", "消費者ローン延滞率"),
    "DRBLACBS": ("信用・バブル", "企業向け融資延滞率"),
    "CSUSHPINSA": ("信用・バブル", "ケース・シラー全米住宅価格指数 ※S&P"),
    "MORTGAGE30US": ("信用・バブル", "30年固定住宅ローン金利(週次)"),
    "BAMLC0A0CM": ("信用・バブル", "米投資適格社債スプレッド ※ICE（直近数年のみ）"),
    "AAA10Y": ("信用・バブル", "Aaa社債-10年国債スプレッド ※Moody's"),
    # --- プライベートクレジット関連（銀行→ノンバンク向け融資、低格付けほど先に動くスプレッド）
    "LNFACBW027SBOG": ("信用・バブル", "銀行のノンバンク金融機関向け融資残高(週次、H.8。プライベートクレジット等への貸し出しを含む)"),
    "BAMLH0A3HYC": ("信用・バブル", "米CCC格以下ハイイールド債スプレッド ※ICE（直近数年のみ）"),
    "BAMLH0A1HYBB": ("信用・バブル", "米BB格ハイイールド債スプレッド ※ICE（直近数年のみ）"),
    "BOGZ1FL073164003Q": ("信用・バブル", "全上場株式の時価総額(Z.1、バフェット指標の分子・全体版)"),
    "BOGZ1FL153064486Q": ("信用・バブル", "家計の株式保有額(Z.1)"),
    # --- FOMC経済見通し(SEP)の中央値＝予測のベース値
    "FEDTARMD": ("予測値・見通し", "FOMC見通し: 政策金利 中央値(ドットチャート)"),
    "GDPC1MD": ("予測値・見通し", "FOMC見通し: 実質GDP成長率 中央値"),
    "UNRATEMD": ("予測値・見通し", "FOMC見通し: 失業率 中央値"),
    "PCECTPIMD": ("予測値・見通し", "FOMC見通し: PCEインフレ率 中央値"),
    "FEDTARMDLR": ("予測値・見通し", "FOMC見通し: 長期の政策金利 中央値"),
    "EXPINF1YR": ("予測値・見通し", "クリーブランド連銀 1年期待インフレ率"),
    "EXPINF10YR": ("予測値・見通し", "クリーブランド連銀 10年期待インフレ率"),
    "THREEFYTP10": ("予測値・見通し", "10年国債のタームプレミアム(Kim-Wright)"),
    # --- 金・マクロ追加
    "GVZCLS": ("金・マクロ", "金ボラティリティ指数 ※Cboe"),
    "DGS2": ("金・マクロ", "米2年国債利回り"),
    "DGS30": ("金・マクロ", "米30年国債利回り"),
    "CPILFESL": ("金・マクロ", "米コアCPI"),
    "PCEPILFE": ("金・マクロ", "米コアPCE物価"),
    "TREAST": ("金・マクロ", "FRBの米国債保有(週次)"),
    "WTREGEN": ("金・マクロ", "財務省一般口座残高(週次)"),
    "RRPONTSYD": ("金・マクロ", "FRBリバースレポ残高(日次)"),
    "A091RC1Q027SBEA": ("金・マクロ", "連邦政府の利払い費(年率)"),
    # --- AI・電力
    "IPG2211S": ("AI・テック投資", "電力生産指数(データセンター需要)"),
    "PCU221122221122": ("AI・テック投資", "電力 生産者物価指数"),
    "CES5051800001": ("AI・テック投資", "データ処理・ホスティング業の雇用者数"),
    "USINFO": ("AI・テック投資", "情報産業の雇用者数"),
    "ITNETUSERP2USA": ("AI・テック投資", "インターネット利用者比率"),
}


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    frames, meta, errors = [], [], []
    for sid, (theme, ja) in SERIES.items():
        try:
            c = fred_csv(sid)
            save(raw_dir, f"{sid}.csv", c)
            raw = pd.read_csv(io.BytesIO(c))
            frames.append(pd.DataFrame({"indicator": sid, "country_code": "USA", "country_name": "United States",
                                        "date": raw.iloc[:, 0], "value": pd.to_numeric(raw[sid], errors="coerce")}))
            meta.append({"indicator": sid, "theme": theme, "name": ja,
                         "url": f"https://fred.stlouisfed.org/series/{sid}", "license": LIC})
            print(f"   fred {sid}: {frames[-1]['value'].notna().sum()} 件")
        except Exception as e:  # noqa: BLE001
            errors.append(sid)
            print(f"   !! fred {sid}: {e}")
    if errors:
        print(f"   取得失敗: {errors}")
    obs = pd.concat(frames, ignore_index=True)
    obs["source"] = SOURCE
    m = pd.DataFrame(meta)
    m["source"] = SOURCE
    return obs, m
