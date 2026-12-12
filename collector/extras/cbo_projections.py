"""米議会予算局（CBO）の公式見通し: 10年経済見通し（GDP・金利・インフレ・失業率・企業利益…）、
10年財政見通し、長期(30年)の財政・経済見通し。各データセットの「最新版」だけを取得。

出典: CBO公式のオープンデータ https://github.com/US-CBO/cbo-data （CSV、縦持ち date,variable,value）
ライセンス: 米政府著作物（パブリックドメイン）。
date: 2026q1→2026-01-01、FY2026/CY2026→2026-01-01（FYは10月始まりの会計年度なので注意）
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "cbo_projections"
TREE = "https://api.github.com/repos/US-CBO/cbo-data/git/trees/main?recursive=1"
RAW = "https://raw.githubusercontent.com/US-CBO/cbo-data/main/"
# ディレクトリ → (ファイル名の接頭辞, テーマ, 日本語)
DATASETS = {
    "data/economic/economic_projections": [("quarterly", "予測値・見通し", "CBO経済見通し(四半期)"),
                                           ("calendar", "予測値・見通し", "CBO経済見通し(暦年)")],
    "data/budget/ten_year_budget": [("annual_fy", "金・マクロ", "CBO 10年財政見通し(会計年度)")],
    "data/budget/long_term_budget": [("annual_fy", "金・マクロ", "CBO 長期財政見通し(会計年度)")],
    "data/economic/long_term_economic": [("rates", "予測値・見通し", "CBO 長期経済見通し(率)"),
                                         ("levels", "予測値・見通し", "CBO 長期経済見通し(水準)")],
}


def _date(s: pd.Series) -> pd.Series:
    s = s.astype(str).str.strip()
    q = s.str.extract(r"^(\d{4})q([1-4])$")
    out = pd.Series(pd.NA, index=s.index, dtype="object")
    m = q[0].notna()
    out[m] = q[0][m] + "-" + ((q[1][m].astype(int) - 1) * 3 + 1).astype(str).str.zfill(2) + "-01"
    y = s.str.extract(r"^(?:FY|CY)?(\d{4})$")[0]
    out[~m & y.notna()] = y[~m & y.notna()] + "-01-01"
    return out


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    paths = [t["path"] for t in get(TREE).json()["tree"] if t["path"].endswith(".csv")]
    frames, meta = [], []
    for folder, specs in DATASETS.items():
        for prefix, theme, ja in specs:
            cands = sorted(p for p in paths if p.startswith(folder + "/")
                           and re.fullmatch(rf"{re.escape(prefix)}_\d{{4}}-\d{{2}}\.csv", p.rsplit("/", 1)[1]))
            if not cands:
                print(f"   !! {folder}/{prefix}: ファイルなし")
                continue
            p = cands[-1]  # 最新の公表版
            vintage = p.rsplit("_", 1)[1][:-4]
            c = get(RAW + p).content
            save(raw_dir, p.replace("/", "__"), c)
            d = pd.read_csv(io.BytesIO(c))
            if folder.endswith("ten_year_budget"):
                d = d[~d["variable"].astype(str).str.startswith("chg_")]  # 前回見通しからの変更要因は除く
            short = folder.rsplit("/", 1)[1]
            d["indicator"] = "cbo_" + short + "_" + prefix + "_" + d["variable"].astype(str)
            frames.append(pd.DataFrame({"indicator": d["indicator"], "date": _date(d["date"]),
                                        "value": pd.to_numeric(d["value"], errors="coerce")}))
            for ind, var in d[["indicator", "variable"]].drop_duplicates().itertuples(index=False):
                meta.append({"indicator": ind, "theme": theme, "name": f"{ja} {var}（{vintage}公表）"})
            print(f"   {p}: {len(d):,} 行")
    obs = pd.concat(frames, ignore_index=True).dropna(subset=["date"])
    obs["source"], obs["country_code"], obs["country_name"] = SOURCE, "USA", "United States"
    m = pd.DataFrame(meta).drop_duplicates("indicator")
    m["source"], m["url"], m["license"] = SOURCE, "https://www.cbo.gov/data/budget-economic-data", "米政府著作物（パブリックドメイン）"
    return obs, m
