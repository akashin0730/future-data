"""長期の株価・バリュエーション・金価格（月次、1800年代から）。

- S&P 500 の株価・配当・EPS・CPI・長期金利・CAPE(PE10)（Robert Shiller のデータ、datahub.io の整形版）
  https://github.com/datasets/s-and-p-500
- 金価格（月次、USD/オンス） https://github.com/datasets/gold-prices
- 原油 WTI・ブレント（日次） https://github.com/datasets/oil-prices（元は米EIA）
テーマ: S&P500の行方（割高度）、金価格
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "market_history"
GH = "https://raw.githubusercontent.com/datasets"
LIC_SP = "Robert Shiller『Irrational Exuberance』データ（datahub.io整形版 ODC-PDDL）。出典明記"
LIC_GOLD = "datahub.io gold-prices（ODC-PDDL）。出典明記"
SP_COLS = {
    "SP500": ("sp500_price", "S&P500 株価(月平均)"),
    "Dividend": ("sp500_dividend", "S&P500 配当(12ヶ月)"),
    "Earnings": ("sp500_eps", "S&P500 1株利益(12ヶ月)"),
    "Real Price": ("sp500_real_price", "S&P500 実質株価(最新CPI基準)"),
    "Real Earnings": ("sp500_real_eps", "S&P500 実質EPS"),
    "PE10": ("sp500_cape", "CAPE（シラーPER、PE10）"),
    "Long Interest Rate": ("us_long_rate_shiller", "米長期金利(10年, Shiller)"),
}


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    frames, meta = [], []
    sp = get(f"{GH}/s-and-p-500/main/data/data.csv").content
    save(raw_dir, "s-and-p-500.csv", sp)
    d = pd.read_csv(io.BytesIO(sp))
    for col, (ind, ja) in SP_COLS.items():
        frames.append(pd.DataFrame({"indicator": ind, "country_code": "USA", "country_name": "United States",
                                    "date": d["Date"], "value": pd.to_numeric(d[col], errors="coerce")}))
        meta.append({"indicator": ind, "theme": "株式・バリュエーション", "name": ja,
                     "url": "https://shillerdata.com/", "license": LIC_SP})
    # 益回り - 実質金利の簡易版（CAPE益回り - 長期金利）
    ecy = 100 / pd.to_numeric(d["PE10"], errors="coerce") - pd.to_numeric(d["Long Interest Rate"], errors="coerce")
    frames.append(pd.DataFrame({"indicator": "sp500_cape_yield_gap", "country_code": "USA",
                                "country_name": "United States", "date": d["Date"], "value": ecy}))
    meta.append({"indicator": "sp500_cape_yield_gap", "theme": "株式・バリュエーション",
                 "name": "CAPE益回り − 長期金利(%pt、低いほど株が割高)", "url": "https://shillerdata.com/",
                 "license": LIC_SP})

    g = get(f"{GH}/gold-prices/main/data/monthly.csv").content
    save(raw_dir, "gold-monthly.csv", g)
    gd = pd.read_csv(io.BytesIO(g))
    frames.append(pd.DataFrame({"indicator": "gold_usd_oz", "country_code": "WLD", "country_name": "World",
                                "date": gd["Date"].astype(str) + "-01", "value": gd["Price"]}))
    meta.append({"indicator": "gold_usd_oz", "theme": "金・コモディティ", "name": "金価格(USD/トロイオンス、月次)",
                 "url": "https://github.com/datasets/gold-prices", "license": LIC_GOLD})

    for f, ind, ja in (("wti-daily", "oil_wti_daily", "WTI原油 価格(USD/バレル、日次、1986〜)"),
                       ("brent-daily", "oil_brent_daily", "ブレント原油 価格(USD/バレル、日次、1987〜)")):
        o = get(f"{GH}/oil-prices/main/data/{f}.csv").content
        save(raw_dir, f"{f}.csv", o)
        od = pd.read_csv(io.BytesIO(o))
        frames.append(pd.DataFrame({"indicator": ind, "country_code": "WLD", "country_name": "World",
                                    "date": od["Date"], "value": pd.to_numeric(od["Price"], errors="coerce")}))
        meta.append({"indicator": ind, "theme": "金・コモディティ", "name": ja,
                     "url": "https://github.com/datasets/oil-prices", "license": "datahub.io（元データ米EIA、パブリックドメイン）"})

    obs = pd.concat(frames, ignore_index=True)
    obs["source"] = SOURCE
    m = pd.DataFrame(meta)
    m["source"] = SOURCE
    return obs, m
