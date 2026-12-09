"""フィラデルフィア連銀「専門家予測調査（SPF）」の中央値（四半期調査、1968年〜）。予測のベース値に使う。

- RECESS: 実質GDPが減少する確率（RECESS1=今期 … RECESS5=4四半期先。RECESS2 が通称「Anxious Index」）
- RGDP（実質GDP成長率）、UNEMP（失業率）、CPI・CORECPI（インフレ）、TBOND（10年金利）、TBILL（3ヶ月金利）
  列の末尾の数字 1=前期の推定、2=今期、3〜6=1〜4四半期先、A/B/C/D=今年/来年/再来年…の年平均
date は調査が行われた四半期の初日。
https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/survey-of-professional-forecasters
ライセンス: 公開データ（出典明記）。必要: openpyxl
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "spf_forecasts"
BASE = ("https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/"
        "survey-of-professional-forecasters/data-files/files/")
FILES = {
    "median_recess_level.xlsx": "実質GDP減少確率(%)",
    "median_rgdp_growth.xlsx": "実質GDP成長率予測(年率%)",
    "median_unemp_level.xlsx": "失業率予測(%)",
    "median_cpi_level.xlsx": "CPIインフレ率予測(%)",
    "median_corecpi_level.xlsx": "コアCPIインフレ率予測(%)",
    "median_tbond_level.xlsx": "10年国債利回り予測(%)",
    "median_tbill_level.xlsx": "3ヶ月TB利回り予測(%)",
}
HORIZON = {"1": "前期推定", "2": "今期", "3": "1四半期先", "4": "2四半期先", "5": "3四半期先", "6": "4四半期先",
           "A": "今年", "B": "来年", "C": "2年後", "D": "3年後"}


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    frames, meta = [], []
    for f, ja in FILES.items():
        try:
            c = get(BASE + f).content
        except Exception as e:  # noqa: BLE001
            print(f"   !! {f}: {e}")
            continue
        save(raw_dir, f, c)
        d = pd.read_excel(io.BytesIO(c))
        d.columns = [str(x).strip().upper() for x in d.columns]
        date = pd.to_datetime(d["YEAR"].astype(int).astype(str) + "-" +
                              ((d["QUARTER"].astype(int) - 1) * 3 + 1).astype(str).str.zfill(2) + "-01")
        for col in d.columns:
            if col in ("YEAR", "QUARTER"):
                continue
            h = col[-1]
            hz = HORIZON.get(h, col)
            if f.startswith("median_recess"):
                hz = {"1": "今期", "2": "1四半期先(Anxious Index)", "3": "2四半期先", "4": "3四半期先", "5": "4四半期先"}.get(h, col)
            ind = f"spf_{col.lower()}"
            frames.append(pd.DataFrame({"indicator": ind, "date": date.dt.strftime("%Y-%m-%d"),
                                        "value": pd.to_numeric(d[col], errors="coerce")}))
            meta.append({"indicator": ind, "theme": "予測値・見通し", "name": f"SPF {ja} {hz}"})
    obs = pd.concat(frames, ignore_index=True)
    obs["source"], obs["country_code"], obs["country_name"] = SOURCE, "USA", "United States"
    m = pd.DataFrame(meta)
    m["source"], m["url"], m["license"] = SOURCE, BASE, "フィラデルフィア連銀 公開データ（出典明記）"
    return obs, m
