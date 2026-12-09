"""個別株の日次 調整後終値（全期間）: S&P500の全構成銘柄 ＋ 日本の主要株・AI関連の海外株。

出典: Yahoo Finance（引用のみ・再配布不可）。調整後終値＝分割・配当込みで、長期の騰落率比較に使える。
行数が多い（数百万行）ので、SQLiteが大きくなります。所要10〜20分。
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from ._common import get, save, yahoo_daily

SOURCE = "stock_prices"
CONSTITUENTS = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
EXTRA = {  # S&P500外の注目銘柄
    "7203.T": ("トヨタ", "JPN"), "6758.T": ("ソニーG", "JPN"), "9984.T": ("ソフトバンクG", "JPN"),
    "8035.T": ("東京エレクトロン", "JPN"), "6857.T": ("アドバンテスト", "JPN"), "6861.T": ("キーエンス", "JPN"),
    "8306.T": ("三菱UFJ", "JPN"), "9983.T": ("ファーストリテイリング", "JPN"), "6501.T": ("日立", "JPN"),
    "4063.T": ("信越化学", "JPN"), "6920.T": ("レーザーテック", "JPN"), "285A.T": ("キオクシア", "JPN"),
    "7974.T": ("任天堂", "JPN"), "8058.T": ("三菱商事", "JPN"), "9432.T": ("NTT", "JPN"),
    "TSM": ("TSMC", "TWN"), "ASML": ("ASML", "NLD"), "ARM": ("Arm", "GBR"), "BABA": ("アリババ", "CHN"),
    "005930.KS": ("サムスン電子", "KOR"), "000660.KS": ("SKハイニックス", "KOR"), "CRWV": ("CoreWeave", "USA"),
    "SMCI": ("Super Micro", "USA"), "VRT": ("Vertiv", "USA"), "NBIS": ("Nebius", "NLD"),
}


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    c = get(CONSTITUENTS).content
    save(raw_dir, "constituents.csv", c)
    cons = pd.read_csv(io.BytesIO(c))
    targets = {r["Symbol"]: (r["Security"], "USA", r["GICS Sector"]) for _, r in cons.iterrows()}
    targets.update({t: (n, cc, "注目銘柄") for t, (n, cc) in EXTRA.items()})
    frames, meta, errs = [], [], []
    for t, (name, cc, sector) in targets.items():
        try:
            d = yahoo_daily(t.replace(".", "-") if cc == "USA" else t)
            if d.empty:
                raise ValueError("空")
        except Exception as e:  # noqa: BLE001
            errs.append(t)
            print(f"   !! {t}: {e}")
            continue
        ind = "stk_" + t.lower().replace(".", "_").replace("-", "_")
        val = d["adjclose"].fillna(d["close"]) if "adjclose" in d else d["close"]
        frames.append(pd.DataFrame({"indicator": ind, "country_code": cc, "country_name": name,
                                    "date": d.index.strftime("%Y-%m-%d"), "value": val.values}))
        meta.append({"indicator": ind, "theme": f"個別株:{sector}", "name": f"{name}({t}) 調整後終値(日次)"})
    print(f"   取得 {len(frames)} 銘柄 / 失敗 {len(errs)}: {errs[:30]}")
    obs = pd.concat(frames, ignore_index=True)
    obs["source"] = SOURCE
    m = pd.DataFrame(meta)
    m["source"], m["url"], m["license"] = SOURCE, "https://finance.yahoo.com/", "Yahoo Finance（引用のみ・再配布不可）"
    return obs, m
