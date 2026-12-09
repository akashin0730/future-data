"""FINRA 信用取引（マージン）残高の月次統計（1997年〜）。株式バブルの過熱度を見る代表指標。

ページ: https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics
（ページ内の .xlsx リンクを探して取得）。ライセンス: 公開データ（出典明記）。必要: openpyxl
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "finra_margin"
PAGE = "https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics"


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    html = get(PAGE, headers={"User-Agent": "Mozilla/5.0"}).text
    links = re.findall(r'href="([^"]+margin[^"]*\.xlsx)"', html, flags=re.I)
    if not links:
        raise RuntimeError("margin statistics の xlsx リンクが見つかりません")
    url = links[0] if links[0].startswith("http") else "https://www.finra.org" + links[0]
    c = get(url, headers={"User-Agent": "Mozilla/5.0"}).content
    save(raw_dir, "margin-statistics.xlsx", c)
    d = pd.read_excel(io.BytesIO(c))
    d.columns = [str(x).strip() for x in d.columns]
    dcol = next(x for x in d.columns if "month" in x.lower() or "date" in x.lower())
    date = pd.to_datetime(d[dcol].astype(str), errors="coerce", format="mixed")
    frames, meta = [], []
    for col in d.columns:
        if col == dcol:
            continue
        v = pd.to_numeric(d[col], errors="coerce")
        if v.notna().sum() == 0:
            continue
        ind = "finra_" + re.sub(r"[^a-z0-9]+", "_", col.lower()).strip("_")[:50]
        frames.append(pd.DataFrame({"indicator": ind, "date": date.dt.strftime("%Y-%m-%d"), "value": v}))
        ja = "信用取引の借入残高(Debit Balances)" if "debit" in col.lower() else col
        meta.append({"indicator": ind, "theme": "信用・バブル", "name": f"FINRA {ja}（百万ドル、月次）"})
    obs = pd.concat(frames, ignore_index=True).dropna(subset=["date"])
    obs["source"], obs["country_code"], obs["country_name"] = SOURCE, "USA", "United States"
    m = pd.DataFrame(meta)
    m["source"], m["url"], m["license"] = SOURCE, PAGE, "FINRA 公開データ（出典明記）"
    return obs, m
