"""FRBの超過社債プレミアム（Excess Bond Premium、Gilchrist-Zakrajšek）とGZスプレッド、12ヶ月先の景気後退確率（月次、1973〜）。

https://www.federalreserve.gov/econres/notes/feds-notes/updating-the-recession-risk-and-the-excess-bond-premium-20161006.html
CSV: https://www.federalreserve.gov/econres/notes/feds-notes/ebp_csv.csv （列: date, gz_spread, ebp, est_prob）
ライセンス: FRBの公開資料（出典明記）。
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "fed_ebp"
CSV = "https://www.federalreserve.gov/econres/notes/feds-notes/ebp_csv.csv"
PAGE = "https://www.federalreserve.gov/econres/notes/feds-notes/updating-the-recession-risk-and-the-excess-bond-premium-20161006.html"
COLS = {"gz_spread": "GZ社債スプレッド(%pt)", "ebp": "超過社債プレミアム EBP(%pt)",
        "est_prob": "EBPモデルの12ヶ月先 景気後退確率"}


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    c = get(CSV).content
    save(raw_dir, "ebp_csv.csv", c)
    d = pd.read_csv(io.BytesIO(c))
    d.columns = [x.strip().lower() for x in d.columns]
    date = pd.to_datetime(d["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    frames, meta = [], []
    for col, ja in COLS.items():
        if col not in d:
            continue
        frames.append(pd.DataFrame({"source": SOURCE, "indicator": f"fed_{col}", "country_code": "USA",
                                    "country_name": "United States", "date": date,
                                    "value": pd.to_numeric(d[col], errors="coerce")}))
        meta.append({"indicator": f"fed_{col}", "theme": "リセッション", "name": ja, "source": SOURCE,
                     "url": PAGE, "license": "FRB 公開資料（出典明記）"})
    return pd.concat(frames, ignore_index=True), pd.DataFrame(meta)
