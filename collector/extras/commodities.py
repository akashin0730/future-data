"""世界銀行 Pink Sheet の月次コモディティ価格（1960年〜）。金・銀・プラチナ・銅・原油・天然ガス・小麦など全品目。

ページ: https://www.worldbank.org/en/research/commodity-markets （CMO-Historical-Data-Monthly.xlsx へのリンクを探す）
ライセンス: CC BY 4.0（世界銀行）。必要: openpyxl
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "commodities"
PAGE = "https://www.worldbank.org/en/research/commodity-markets"
FALLBACK = ["https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/related/CMO-Historical-Data-Monthly.xlsx",
            "https://thedocs.worldbank.org/en/doc/18675f1d1639c7a34d463f59263ba0a2-0050012025/related/CMO-Historical-Data-Monthly.xlsx",
            "https://thedocs.worldbank.org/en/doc/5d903e848db1d1b83e0ec8f744e55570-0350012021/related/CMO-Historical-Data-Monthly.xlsx"]
JA = {"Gold": "金", "Silver": "銀", "Platinum": "プラチナ", "Copper": "銅", "Crude oil, average": "原油(平均)",
      "Crude oil, Brent": "原油(ブレント)", "Crude oil, WTI": "原油(WTI)", "Natural gas, US": "天然ガス(米)",
      "Natural gas, Europe": "天然ガス(欧州)", "Liquefied natural gas, Japan": "LNG(日本)", "Coal, Australian": "石炭(豪州)",
      "Wheat, US HRW": "小麦", "Maize": "トウモロコシ", "Soybeans": "大豆", "Rice, Thai 5%": "コメ(タイ)",
      "Aluminum": "アルミ", "Iron ore, cfr spot": "鉄鉱石", "Nickel": "ニッケル", "Lithium": "リチウム",
      "Coffee, Arabica": "コーヒー", "Sugar, world": "砂糖", "Cocoa": "カカオ"}


def _slug(s: str) -> str:
    return "wb_" + re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    urls = []
    try:
        html = get(PAGE, headers={"User-Agent": "Mozilla/5.0"}).text
        urls += re.findall(r'https://[^"\']+CMO-Historical-Data-Monthly\.xlsx', html)
    except Exception as e:  # noqa: BLE001
        print(f"   ページ取得失敗、既知URLを試します: {e}")
    content = None
    for u in urls + FALLBACK:
        try:
            content = get(u, retries=1).content
            break
        except Exception:  # noqa: BLE001
            continue
    if content is None:
        raise RuntimeError("CMO-Historical-Data-Monthly.xlsx が見つかりません")
    save(raw_dir, "CMO-Historical-Data-Monthly.xlsx", content)
    raw = pd.read_excel(io.BytesIO(content), sheet_name="Monthly Prices", header=None)
    hdr = next(i for i in range(15) if raw.iloc[i].astype(str).str.contains("Crude oil").any())
    names = raw.iloc[hdr].astype(str).str.strip()
    units = raw.iloc[hdr + 1].astype(str).str.strip()
    body = raw.iloc[hdr + 2:]
    dates = pd.to_datetime(body.iloc[:, 0].astype(str).str.replace("M", "-") + "-01", errors="coerce")
    frames, meta = [], []
    for j in range(1, raw.shape[1]):
        n = names.iloc[j]
        if not n or n == "nan":
            continue
        ind = _slug(n)
        frames.append(pd.DataFrame({"indicator": ind, "date": dates.dt.strftime("%Y-%m-%d"),
                                    "value": pd.to_numeric(body.iloc[:, j], errors="coerce")}))
        meta.append({"indicator": ind, "theme": "金・コモディティ",
                     "name": f"{JA.get(n, n)} 価格 {units.iloc[j]}（月次）"})
    obs = pd.concat(frames, ignore_index=True).dropna(subset=["date"])
    obs["source"], obs["country_code"], obs["country_name"] = SOURCE, "WLD", "World"
    m = pd.DataFrame(meta)
    m["source"], m["url"], m["license"] = SOURCE, PAGE, "CC BY 4.0（世界銀行 Pink Sheet）"
    return obs, m
