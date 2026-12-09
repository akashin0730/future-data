"""株価指数・金・銀・原油・為替・金利・暗号資産・主要ETFの日次価格（取れる限りの全期間）。

出典: Yahoo Finance（規約上、動画ではグラフ・数値の引用に留め、データ自体の再配布はしない）。
S&P500は1927年〜、NYダウ1992年〜(Yahoo)、日経平均1965年〜、金・銀・原油の先物は2000年〜。
それより古い長期データは market_history（金1833〜、S&P500 1871〜）と commodities（1960〜）を使う。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from ._common import yahoo_daily

SOURCE = "market_prices"
LIC = "Yahoo Finance（引用のみ・再配布不可）"
TICKERS = {
    # 株価指数
    "^GSPC": ("株価指数", "S&P500", "USA"), "^DJI": ("株価指数", "NYダウ", "USA"),
    "^IXIC": ("株価指数", "NASDAQ総合", "USA"), "^NDX": ("株価指数", "NASDAQ100", "USA"),
    "^RUT": ("株価指数", "ラッセル2000(小型株)", "USA"), "^SOX": ("株価指数", "フィラデルフィア半導体指数", "USA"),
    "^N225": ("株価指数", "日経平均", "JPN"), "1306.T": ("株価指数", "TOPIX連動ETF(1306)", "JPN"),
    "^FTSE": ("株価指数", "英FTSE100", "GBR"), "^GDAXI": ("株価指数", "独DAX", "DEU"),
    "^FCHI": ("株価指数", "仏CAC40", "FRA"), "^STOXX50E": ("株価指数", "ユーロ・ストックス50", "EMU"),
    "^HSI": ("株価指数", "香港ハンセン", "HKG"), "000001.SS": ("株価指数", "上海総合", "CHN"),
    "^BSESN": ("株価指数", "インドSENSEX", "IND"), "^KS11": ("株価指数", "韓国KOSPI", "KOR"),
    "^TWII": ("株価指数", "台湾加権", "TWN"), "^BVSP": ("株価指数", "ブラジルBovespa", "BRA"),
    "^AXJO": ("株価指数", "豪ASX200", "AUS"), "^GSPTSE": ("株価指数", "加TSX", "CAN"),
    "^VIX": ("株価指数", "VIX恐怖指数", "USA"),
    # 貴金属・エネルギー・商品（先物）
    "GC=F": ("金・コモディティ", "金先物", "WLD"), "SI=F": ("金・コモディティ", "銀先物", "WLD"),
    "PL=F": ("金・コモディティ", "プラチナ先物", "WLD"), "PA=F": ("金・コモディティ", "パラジウム先物", "WLD"),
    "HG=F": ("金・コモディティ", "銅先物", "WLD"), "CL=F": ("金・コモディティ", "WTI原油先物", "WLD"),
    "BZ=F": ("金・コモディティ", "ブレント原油先物", "WLD"), "NG=F": ("金・コモディティ", "天然ガス先物", "WLD"),
    "ZW=F": ("金・コモディティ", "小麦先物", "WLD"), "ZC=F": ("金・コモディティ", "トウモロコシ先物", "WLD"),
    "ZS=F": ("金・コモディティ", "大豆先物", "WLD"),
    # ETF（金・銀・債券・セクター）
    "GLD": ("ETF", "金ETF(GLD)", "USA"), "SLV": ("ETF", "銀ETF(SLV)", "USA"), "GDX": ("ETF", "金鉱株ETF(GDX)", "USA"),
    "USO": ("ETF", "原油ETF(USO)", "USA"), "SPY": ("ETF", "S&P500 ETF(SPY)", "USA"), "QQQ": ("ETF", "NASDAQ100 ETF(QQQ)", "USA"),
    "SMH": ("ETF", "半導体ETF(SMH)", "USA"), "TLT": ("ETF", "米長期国債ETF(TLT)", "USA"),
    "HYG": ("ETF", "ハイイールド債ETF(HYG)", "USA"), "LQD": ("ETF", "投資適格社債ETF(LQD)", "USA"),
    "XLK": ("ETF", "米テックセクターETF", "USA"), "XLF": ("ETF", "米金融セクターETF", "USA"),
    "XLE": ("ETF", "米エネルギーセクターETF", "USA"), "XLU": ("ETF", "米公益セクターETF(電力需要)", "USA"),
    "RSP": ("ETF", "S&P500均等加重ETF(集中度の比較用)", "USA"), "EEM": ("ETF", "新興国株ETF", "WLD"),
    # 為替・金利・暗号資産
    "DX-Y.NYB": ("為替", "ドル指数(DXY)", "USA"), "JPY=X": ("為替", "ドル円", "JPN"), "EURUSD=X": ("為替", "ユーロドル", "EMU"),
    "CNY=X": ("為替", "ドル人民元", "CHN"), "^TNX": ("金利", "米10年国債利回り", "USA"), "^IRX": ("金利", "米13週TB利回り", "USA"),
    "^TYX": ("金利", "米30年国債利回り", "USA"), "BTC-USD": ("暗号資産", "ビットコイン", "WLD"), "ETH-USD": ("暗号資産", "イーサリアム", "WLD"),
}


def _ind(t: str) -> str:
    return "px_" + t.replace("^", "").replace("=", "_").replace(".", "_").replace("-", "_").lower()


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    frames, meta, errs = [], [], []
    for t, (theme, ja, cc) in TICKERS.items():
        try:
            d = yahoo_daily(t)
            if d.empty:
                raise ValueError("空")
            d.to_csv(raw_dir / f"{_ind(t)}.csv")
        except Exception as e:  # noqa: BLE001
            errs.append(t)
            print(f"   !! {t}: {e}")
            continue
        ind = _ind(t)
        frames.append(pd.DataFrame({"indicator": ind, "country_code": cc, "country_name": ja,
                                    "date": d.index.strftime("%Y-%m-%d"), "value": d["close"].values}))
        meta.append({"indicator": ind, "theme": theme, "name": f"{ja} 終値(日次、Yahoo: {t})"})
        print(f"   {t}: {len(d)} 日 {d.index.min().date()}〜")
    if errs:
        print(f"   失敗: {errs}")
    obs = pd.concat(frames, ignore_index=True)
    obs["source"] = SOURCE
    m = pd.DataFrame(meta)
    m["source"], m["url"], m["license"] = SOURCE, "https://finance.yahoo.com/", LIC
    return obs, m
